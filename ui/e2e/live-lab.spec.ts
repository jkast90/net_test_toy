// Drives the real UI against the live lab: topology builder, BGP sessions, the BMP and NetFlow monitor pages and the
// network-testing page. Skipped unless LIVE_LAB=1; see e2e/README.md for how to run it.
//
// The lab (container manager on :5010, monitoring on :5002) has to be reachable at localhost, for instance through
//   ssh -N -L 5010:localhost:5010 -L 5002:localhost:5002 <lab host>
// It builds topology "uitest" and removes it at the end; it needs a lab with no other active topology, because
// activating a topology tears the active one down.
//
// The hermetic rule adapted: any console error, page error, failed request or HTTP error fails the test, except the
// 502 or 500 the manager answers on /proxy/<node>/... for a node whose daemon is starting, restarting or just gone,
// which is counted and reported, not failed.
import { expect, test, type Locator, type Page, type TestInfo } from "@playwright/test";

const TOPOLOGY = "uitest";
const NETWORK = "uinet";
const SUBNET = "10.79.1.0/24";
const GATEWAY = "10.79.1.1";
const MANAGER = "http://localhost:5010";

// Where a run of this spec finds a defect that is the manager's, not the UI's, the step is `test.fixme` with the
// docs/validation/backend-parity.md reference. None today.

test.skip(!process.env.LIVE_LAB, "needs the live lab: LIVE_LAB=1 (see e2e/README.md)");
test.describe.configure({ mode: "serial", timeout: 420_000 });
test.use({ actionTimeout: 30_000 });

interface Problem {
  kind: string;
  text: string;
}

let page: Page;
const problems: Problem[] = [];
const dialogs: string[] = [];
let tolerated = 0;

// What the manager answers for a node that does not answer: a daemon that is starting or restarting (502), or one
// the manager no longer has because the topology was just stopped (500). The UI polls every node it knows until its
// next discovery round (10 s); the browser logs the failed resource and the UI the failed fetch. Only /proxy/<node>/
// requests qualify; the same status from any other URL fails the test.
const isNodeNotAnswering = (text: string): boolean =>
  /^50[02] \w+ \S*\/proxy\/[\w-]+\//.test(text) ||
  /status of 50[02] \((Bad Gateway|Internal Server Error)\)|\/proxy\/[\w-]+\/.*50[02]|Error fetching neighbors from/.test(
    text,
  );

const record = (kind: string, text: string): void => {
  if (isNodeNotAnswering(text)) {
    tolerated++;
    return;
  }
  problems.push({ kind, text });
};

const shot = async (testInfo: TestInfo, name: string): Promise<void> => {
  const path = testInfo.outputPath(`${name}.png`);
  await page.screenshot({ path, fullPage: true });
  await testInfo.attach(name, { path, contentType: "image/png" });
};

const menu = async (name: string, item: string): Promise<void> => {
  // the popup buttons carry an arrow: "+ Node ▲"
  await page.getByRole("button", { name }).hover();
  await page.getByRole("button", { name: item, exact: true }).click();
};

// A node on the canvas (the map-items panel lists them too; the canvas copy is the last match)
const canvasNode = (name: string): Locator =>
  page
    .locator("div")
    .filter({ hasText: new RegExp(`^${name} \\(`) })
    .last();

const deploy = async (): Promise<void> => {
  const before = dialogs.filter((d) => d.includes("deployed successfully")).length;
  await page.getByRole("button", { name: "Deploy", exact: true }).click();
  await expect
    .poll(() => dialogs.filter((d) => d.includes("deployed successfully")).length, { timeout: 180_000 })
    .toBe(before + 1);
};

const addDaemon = async (type: "frr" | "gobgp", name: string, asn: string): Promise<void> => {
  await menu("+ Node", "+ Daemon");
  const dialog = page.getByTestId("create-daemon-dialog");
  await dialog.locator("select").selectOption(type);
  // the dialog fills in the manager's suggested ASN and address
  await expect(dialog.getByPlaceholder("192.168.70.1")).toHaveValue(/^192\.168\.70\.\d+$/);
  await dialog.getByPlaceholder("my-gobgp-1").fill(name);
  await dialog.getByPlaceholder("65001").fill(asn);
  await dialog.getByRole("button", { name: "Create", exact: true }).click();
  await expect(dialog).toBeHidden({ timeout: 120_000 });
};

// The page finds the container manager on its own; its first answer is the sign that the page is ready to use
const open = async (path: string): Promise<void> => {
  await Promise.all([page.waitForResponse((r) => r.url() === `${MANAGER}/config` && r.ok()), page.goto(path)]);
};

const link = async (a: string, b: string): Promise<void> => {
  await menu("+ Connection", "+ Link");
  await canvasNode(a).click();
  await canvasNode(b).click();
  await page
    .getByRole("button", { name: new RegExp(NETWORK) })
    .first()
    .click();
  await expect(page.getByRole("heading", { name: "Select Network for Link" })).toBeHidden();
};

const peer = async (a: string, b: string): Promise<void> => {
  await menu("+ Connection", "+ BGP Peer");
  await canvasNode(a).click();
  await canvasNode(b).click();
  // peer over the data network, not the management one
  for (const select of ["#interfaceA", "#interfaceB"]) {
    const value = await page.locator(`${select} option`, { hasText: `${NETWORK}: ` }).getAttribute("value");
    await page.locator(select).selectOption(value);
  }
  await page.getByRole("button", { name: "Configure Peering" }).click();
  await expect(page.getByRole("button", { name: "Configure Peering" })).toBeHidden();
};

test.beforeAll(async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
  await context.addInitScript(() => localStorage.setItem("hasSeenInstructions", "true"));
  page = await context.newPage();
  page.on("console", (m) => {
    if (m.type() === "error" || m.type() === "warning") record(`console.${m.type()}`, m.text());
  });
  page.on("pageerror", (e) => record("pageerror", e.message));
  page.on("requestfailed", (r) => {
    // a request the page itself cancelled (a navigation) is not a failure
    if (r.failure()?.errorText !== "net::ERR_ABORTED") record("requestfailed", `${r.url()} ${r.failure()?.errorText}`);
  });
  page.on("response", (r) => {
    if (r.status() >= 400) record("http", `${r.status()} ${r.request().method()} ${r.url()}`);
  });
  page.on("dialog", (d) => {
    dialogs.push(d.message());
    void d.accept();
  });

  // The lab must be free of a topology of ours, and nothing else may be active
  const topologies = await page.request.get(`${MANAGER}/topologies`);
  expect(topologies.ok(), `the container manager answers at ${MANAGER}`).toBe(true);
  const body = (await topologies.json()) as { topologies: Array<{ name: string; active: number }> };
  expect(
    body.topologies.filter((t) => t.active).map((t) => t.name),
    "no other topology is active",
  ).toEqual([]);
  expect(body.topologies.map((t) => t.name)).not.toContain(TOPOLOGY);
});

test.afterAll(async () => {
  // Safety net when a step failed before the UI deleted the topology
  const topologies = await page.request.get(`${MANAGER}/topologies`);
  const body = (await topologies.json()) as { topologies: Array<{ name: string }> };
  if (body.topologies.some((t) => t.name === TOPOLOGY)) {
    await page.request.post(`${MANAGER}/topologies/${TOPOLOGY}/stop`);
    await page.request.delete(`${MANAGER}/topologies/${TOPOLOGY}`);
  }
  await page.request.delete(`${MANAGER}/networks/${NETWORK}`);
  await page.context().close();
  console.log(`requests a node did not answer (502 or 500 on /proxy/<node>/, tolerated): ${tolerated}`);
});

test.afterEach(() => {
  expect(problems, "console errors, page errors and failed requests").toEqual([]);
});

test("topology builder: create the topology and deploy it", async ({}, testInfo) => {
  await open("/topology");
  await page.locator("select:has(option[value=__add_new__])").selectOption("__add_new__");
  await page.getByPlaceholder("e.g., lab1").fill(TOPOLOGY);
  await page.getByRole("button", { name: "Create Topology", exact: true }).click();
  await expect(page.getByText(`Topology "${TOPOLOGY}" created successfully`)).toBeVisible();
  await expect(page.locator("select:has(option[value=__add_new__])")).toHaveValue(TOPOLOGY);
  await deploy();
  await shot(testInfo, "01-topology-created");
});

test("topology builder: two FRR daemons, a GoBGP daemon, a network, links and BGP sessions", async ({}, testInfo) => {
  await addDaemon("frr", "frr1", "65102");
  await addDaemon("frr", "frr2", "65103");
  await addDaemon("gobgp", "gobgp1", "65101");

  await menu("+ Node", "+ Network");
  await page.getByPlaceholder("e.g., my_network").fill(NETWORK);
  await page.getByPlaceholder("e.g., 10.10.10.0/24").fill(SUBNET);
  await page.getByPlaceholder("e.g., 10.10.10.1").fill(GATEWAY);
  await page.getByRole("button", { name: /Create Network/ }).click();
  await expect(page.getByPlaceholder("e.g., my_network")).toBeHidden();

  // the map-items panel covers the first node: fold it away
  await page.getByText("Map Items (", { exact: false }).click();
  await expect(canvasNode("frr1")).toBeVisible();
  await expect(canvasNode("gobgp1")).toBeVisible();

  await link("frr1", "frr2");
  await link("frr1", "gobgp1");
  await peer("frr1", "frr2");
  await peer("frr1", "gobgp1");
  await shot(testInfo, "02-topology-built");

  // the sessions and addresses are what the manager now holds
  const details = (await (await page.request.get(`${MANAGER}/topologies/${TOPOLOGY}/details`)).json()) as {
    daemons: Array<{ name: string; interfaces: Array<{ network: string; ipv4: string }> }>;
  };
  const addresses = details.daemons.flatMap((d) =>
    d.interfaces.filter((i) => i.network === NETWORK).map((i) => i.ipv4),
  );
  expect(addresses, "each daemon has its own address on the network").toHaveLength(3);
  expect(new Set(addresses).size).toBe(3);

  await deploy();
});

test("the BGP sessions show Established", async ({}, testInfo) => {
  await open("/dashboard");
  await page.getByText("0 / 4 selected").first().click();
  await page.getByText("BGP Neighbors Summary", { exact: true }).click();
  // frr1 to frr2 and frr1 to gobgp1, seen from both ends
  await expect(page.getByText("Established", { exact: true })).toHaveCount(4, { timeout: 150_000 });
  await shot(testInfo, "03-bgp-established");
});

test("BMP monitor shows the peers", async ({}, testInfo) => {
  await open("/bmp");
  await expect(page.getByText("BMP Configuration").first()).toBeVisible();
  await page.getByRole("button", { name: "Configure BMP", exact: true }).click();
  await expect(page.getByText(/^BMP Peers \([1-9]\d*\)$/)).toBeVisible({ timeout: 120_000 });
  await shot(testInfo, "04-bmp");
});

test("NetFlow monitor shows flows", async ({}, testInfo) => {
  await open("/netflow");
  await expect(page.getByText(/^Top Talkers \([1-9]\d*\)$/)).toBeVisible({ timeout: 120_000 });
  await expect(page.getByText("NetFlow Statistics").first()).toBeVisible();
  await shot(testInfo, "05-netflow");
});

test("network testing: a ping between two hosts", async ({}, testInfo) => {
  await open("/topology");
  for (const [host, gateway] of [
    ["host-1", "frr1"],
    ["host-2", "frr2"],
  ] as const) {
    await menu("+ Node", "+ Host");
    await page.getByPlaceholder("host-1").fill(host);
    await expect(page.getByPlaceholder("192.168.70.11/32")).toHaveValue(/^192\.168\.70\.\d+\/32$/);
    await page.locator("select").filter({ hasText: "Select a daemon..." }).selectOption(gateway);
    await page.locator("select").filter({ hasText: "Select a gateway interface..." }).selectOption({ index: 2 });
    const ifaceIp = page.getByPlaceholder("192.168.70.", { exact: true });
    await ifaceIp.fill(`${(await ifaceIp.inputValue()).replace(/\.$/, "")}.${host === "host-1" ? 30 : 31}`);
    await page.getByRole("button", { name: "Create", exact: true }).click();
    await expect(page.getByPlaceholder("host-1")).toBeHidden();
  }
  await deploy();

  await open("/testing");
  await expect(page.getByText("Hosts (2)")).toBeVisible();
  const pick = async (select: Locator, text: string): Promise<void> => {
    const value = await select.locator("option", { hasText: text }).first().getAttribute("value");
    await select.selectOption(value);
  };
  const withOption = (text: string): Locator =>
    page.locator("select").filter({ has: page.locator("option", { hasText: text }) });
  // the ping goes over the management network, where both hosts have an address
  await pick(withOption("host-1 - ").first(), "host-1 - netstream_lab_builder_network");
  await pick(
    withOption("host-2 - ").filter({ hasNot: page.locator("option", { hasText: "host-1 - " }) }),
    "host-2 - netstream_lab_builder_network",
  );
  // the first "Run Test" is the tab, the last the button
  await page.getByRole("button", { name: "Run Test", exact: true }).last().click();
  await expect(page.getByText(/packets transmitted/)).toBeVisible({ timeout: 90_000 });
  await expect(page.getByText(/0% packet loss/)).toBeVisible();
  await shot(testInfo, "06-testing-ping");
});

test("stop the topology, then bring it back", async ({}, testInfo) => {
  await open("/topology");
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await expect.poll(() => dialogs.some((d) => d.includes("stopped successfully")), { timeout: 120_000 }).toBe(true);
  // a stopped topology has no containers
  await expect.poll(async () => (await (await page.request.get(`${MANAGER}/daemons`)).json()) as unknown[]).toEqual([]);
  // The UI gives a request 30 s and bringing the lab back from a stop takes longer, so this one goes to the API
  const activated = await page.request.post(`${MANAGER}/topologies/${TOPOLOGY}/activate`, { timeout: 240_000 });
  expect(activated.ok()).toBe(true);
  expect(((await (await page.request.get(`${MANAGER}/daemons`)).json()) as unknown[]).length).toBe(3);
  await shot(testInfo, "07-stopped-and-back");
});

// docs/validation/backend-parity.md F-9: the manager answered 200 to DELETE of the active topology and left its daemons and hosts running
test("delete the running topology through the UI removes its nodes", async ({}, testInfo) => {
  await open("/topology");
  await page.getByRole("button", { name: "Topologies", exact: true }).click();
  await page.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(page.locator("select:has(option[value=__add_new__]) option", { hasText: TOPOLOGY })).toHaveCount(0);
  await shot(testInfo, "08-topology-deleted");
  const topologies = (await (await page.request.get(`${MANAGER}/topologies`)).json()) as {
    topologies: unknown[];
  };
  expect(topologies.topologies).toEqual([]);
  // nothing of the lab is left: no node, no host
  await expect.poll(async () => (await (await page.request.get(`${MANAGER}/daemons`)).json()) as unknown[]).toEqual([]);
  expect(await (await page.request.get(`${MANAGER}/hosts`)).json()).toEqual([]);
});
