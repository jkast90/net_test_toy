# End-to-end tests (Playwright)

```bash
yarn e2e:install   # the Chromium build, first time only
yarn e2e           # starts `yarn dev` on port 3100 and runs the specs in Chromium
```

- **smoke.spec.ts** runs against the dev server alone (no lab, no API): the navigation renders, pages navigate, an
  unknown route shows the 404 page. The app logs failed requests to the container manager (`localhost:5010`) while no
  lab is running; with the lab up (`make up` at the repo root) the console is clean.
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

- **auth, links, notes, search, workspace** (`*.spec.ts`) are **skipped** (`test.describe.skip`). They were written for
  the app this UI was forked from (links, notes, workspaces, a Cognito redirect) and describe pages that do not exist
  here. They typecheck and are kept for reference; replace them with specs for this app (topology builder, BMP,
  NetFlow, testing) as the features need coverage. Specs that need the live lab (containers, daemons) must say so at
  the top and stay out of the default run.

`yarn typecheck` checks the specs with `kast-config/tsconfig/e2e.json`; `yarn lint` lints them with the `e2e()` preset.

- **rdma.spec.ts** uses fixture APIs and WebSockets to check the native RDMA page,
  streamed benchmark results, offline errors, and local theme switching.
  `RDMA_SCREENSHOTS=1 yarn e2e e2e/rdma.spec.ts` refreshes the two labeled PNGs in
  `docs/images/` used by the READMEs. Live verbs validation is `rdma-lab-smoke`
  on the Linux host; see [RDMA setup](../../../docs/rdma.md).
