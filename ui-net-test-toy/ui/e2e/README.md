# End-to-end tests (Playwright)

```bash
yarn e2e:install   # the Chromium build, first time only
yarn e2e           # starts `yarn dev` on port 3100 and runs the specs in Chromium
```

- **smoke.spec.ts** runs against the dev server alone (no lab, no API): the navigation renders, pages navigate, an
  unknown route shows the 404 page. The app logs failed requests to the container manager (`localhost:5010`) while no
  lab is running; with the lab up (`make up` at the repo root) the console is clean.
- **auth, links, notes, search, workspace** (`*.spec.ts`) are **skipped** (`test.describe.skip`). They were written for
  the app this UI was forked from (links, notes, workspaces, a Cognito redirect) and describe pages that do not exist
  here. They typecheck and are kept for reference; replace them with specs for this app (topology builder, BMP,
  NetFlow, testing) as the features need coverage. Specs that need the live lab (containers, daemons) must say so at
  the top and stay out of the default run.

`yarn typecheck` checks the specs with `kast-config/tsconfig/e2e.json`; `yarn lint` lints them with the `e2e()` preset.
