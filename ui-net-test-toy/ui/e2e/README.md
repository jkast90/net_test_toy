# End-to-end tests (Playwright)

```bash
yarn e2e:install   # the Chromium build, first time only
yarn e2e           # starts `yarn dev` on port 3100 and runs the specs in Chromium
```

- **smoke.spec.ts** checks navigation, the NetFlow route, and the 404 page with
  local API/WebSocket fixtures. It needs no lab and fails on browser warnings,
  errors, or unexpected API calls.
- **live-lab.spec.ts** drives the real UI against the running lab and is **skipped** unless `LIVE_LAB=1`. It creates
  topology `uitest`, deploys it, adds two FRR daemons, a GoBGP daemon and two hosts, a network, links and BGP sessions,
  waits for the sessions to show Established on the dashboard, looks at the BMP and NetFlow monitors, pings between
  the hosts on the network-testing page, stops the topology and brings it back, and deletes the running topology
  through the UI (eight steps), with a screenshot of each page
  attached to the test output (`test-results/`). Any console error, page error, failed request or HTTP error fails it,
  except the 502s the manager answers for a node whose daemon is still starting. It needs the container manager on
  `localhost:5010` and the monitoring API on `localhost:5002` (tunnel them from the lab host:
  `ssh -N -L 5010:localhost:5010 -L 5002:localhost:5002 <lab host>`), and a lab with **no other active topology**
  (activating a topology tears the active one down):

  ```bash
  LIVE_LAB=1 yarn e2e e2e/live-lab.spec.ts
  ```

`yarn typecheck` checks the specs with `kast-config/tsconfig/e2e.json`; `yarn lint` lints them with the `e2e()` preset.

- **rdma.spec.ts** uses fixture APIs and WebSockets to check the native RDMA page,
  streamed benchmark results, offline errors, shared light/dark controls,
  persistence across reloads, and restoration of the app palette on other routes.
  `RDMA_SCREENSHOTS=1 yarn e2e e2e/rdma.spec.ts` refreshes the four labeled PNGs in
  `docs/images/` used by the READMEs. Live verbs validation is `rdma-lab-smoke`
  on the Linux host; see [RDMA setup](../../../docs/rdma.md).

- **gallery.spec.ts** exercises the BGP topology, dashboard, BMP, NetFlow, and
  network-testing views with sample API and WebSocket data. It checks for browser
  errors and unexpected API calls; no containers are created and no traffic is
  sent. The fixtures use a fixed browser clock so telemetry stays visible and
  screenshot timestamps remain reproducible.

## README screenshots

From `ui-net-test-toy/ui`, regenerate the complete gallery with:

```bash
DOC_SCREENSHOTS=1 RDMA_SCREENSHOTS=1 yarn e2e e2e/gallery.spec.ts e2e/rdma.spec.ts
```

This writes nine labeled PNGs to the repository's `docs/images/`: five BGP and
tool views, plus RDMA Fabric and Benchmarks in dark and light themes. The root
README embeds the BGP/tool gallery and dark RDMA views; the RDMA guide includes
both themes. Review the images before committing them. These fixture screenshots
do not replace the live lab tests or Linux RDMA validation.

## Fixture ownership

- `fixtures/lab.ts` provides the sample BGP topology and telemetry shared by the
  smoke checks and documentation gallery.
- `fixtures/test.ts` fails offline tests on unexpected browser console warnings/errors and
  uncaught page errors. The unavailable-agent test asserts the exact browser 503
  message from its deliberately failed request. Import its `test` and `expect` when adding an offline spec.
- `rdma.spec.ts` owns the separate RDMA agent fixtures and streamed measurements.
- `live-lab.spec.ts` uses real services and stricter request checks; it stays
  opt-in because it creates and deletes a lab.

Tests for the original fork's links, notes, workspaces, search, and authentication
redirect were removed: those pages and flows are not part of this app.
