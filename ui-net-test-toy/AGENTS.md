# AGENTS.md: ui-net-test-toy

The web UI of the lab: a topology builder (containers, BGP daemons, GRE tunnels, taps), BGP peering and FlowSpec
rules, BMP and NetFlow monitors, a network-testing page (ping, iperf, curl, hping) a dashboard builder and the native RDMA workspace. React 19,
Redux Toolkit, React Router, Vite, Vitest, Playwright. Everything is in `ui/`; the APIs it talks to are the
`api-*` directories at the repo root.

## Run it

```sh
cd ui
corepack enable                # Yarn 4 comes from package.json's packageManager
yarn install
cp .env.example .env.local     # the settings; the lab runs without sign-in (DISABLE_AUTH=true)
yarn dev                       # http://localhost:3000 (the container manager is auto-detected at :5010)
```

Node 26 (`ui/.nvmrc`). The lockfile is `yarn.lock` (Yarn 4, `nodeLinker: node-modules`); never commit an npm lockfile.

| Command                             | What it does                                                                    |
| ----------------------------------- | ------------------------------------------------------------------------------- |
| `yarn check`                        | typecheck, lint, test, build, in that order. The root `check.sh` calls this one |
| `yarn typecheck`                    | `tsc --noEmit` for the app, `vite.config.ts` and `e2e/` (strict)                |
| `yarn lint`                         | eslint with `--max-warnings 0`                                                  |
| `yarn test` / `yarn test:watch`     | Vitest (jsdom)                                                                  |
| `yarn build`                        | `vite build`                                                                    |
| `yarn format` / `yarn format:check` | Prettier at width 120                                                           |
| `yarn e2e`                          | Playwright against `yarn dev` ([e2e/README.md](ui/e2e/README.md))               |

## Standing rules

- **Zero warnings of any kind:** typecheck, lint, tests, the build and the live browser console (with the lab up).
- **No suppressions:** `eslint-disable` only with `-- reason`, no rules turned off, no `@ts-ignore`, no `any` to dodge a
  type (API responses and Redux state have real types; `unknown` plus narrowing at a boundary). Dead code is deleted,
  not commented out or exported "for later".
- A rule that is impossible to meet for a real reason gets a **named, temporary override** in `ui/eslint.config.js` or
  `ui/tsconfig.json`, with a comment saying why and what removes it. There are none today.
- Hooks follow the React Compiler rules of `eslint-plugin-react-hooks` (no setState in an effect, no ref reads during
  render): derive during render, key to reset, `useReducer`.
- A change at a type boundary (a reducer, an API client's parse) comes with a Vitest test next to it.
- **Commit by explicit path** (`git add <path>`, check `git diff --cached`); never `--no-verify`, `git stash`, or
  force-push; **no AI attribution** and no person's name in a commit or doc. Rebase on `origin/main` before a push.
- Nothing is deployed from here.

## It contains its dependencies

This repo is public, so it cannot install the family's private packages (`@jkast90/kast-config`,
`@jkast90/kast-common`) or call their private workflows. The family's conventions come in as **copies** in
`ui/kast-config/`: the eslint presets (`eslint.js`: `reactApp()`, `e2e()`, `ignores()`), the tsconfig presets
(`tsconfig/base.json`, `react.json`, `e2e.json`), the prettier config (`prettier.js`) and the Vitest defaults helper
(`vitest.js`). Each file starts with a two-line header naming the kast-config version and path it was copied from,
and `ui/kast-config/VERSION` holds the version.

- **Never edit them by hand.** To move to a newer release, check the tag out in a kast-config clone and run
  `ui/scripts/sync-kast-config.sh /path/to/kast-config` (it re-copies the files and writes `VERSION`), then align the
  devDependencies the presets import (eslint, typescript-eslint, `@eslint/js`, the react-hooks and react-refresh
  plugins, `globals`, vitest) with kast-config's `package.json`, `yarn install` and `yarn check`.
- The app's own `ui/eslint.config.js`, `tsconfig.json` and `vite.config.ts` use the copies the way the family's apps use
  the package. `prettier` is wired in `package.json`.
- Not copied: deploy-lib, the port registry, check-routes, the Python harness. This app has no AWS deploy.

## Layout and notes

- `src/_common`: shared pieces of the app (components, hooks, store, services, utils). `src/bgp`: the lab pages and
  their components and hooks. `src/auth`: the Cognito sign-in path; `src/about`: the About page.
- Pages load lazily from `src/App.tsx`, one chunk each; the libraries are a `vendor` chunk (`vite.config.ts`).
- **Sign-in** is behind `DISABLE_AUTH` (`getAuthEnabled` in `src/_common/settings.ts`, from the container's
  `window.RUNTIME_CONFIG` when supplied by the host); the Cognito values come from `.env.local` or that optional runtime config
  (`src/_common/deploymentConfig.ts`). `ProtectedRoute` gates a route when auth is on; no route uses it today.
- Dev server on 3000; Playwright's own server on 3100.

## RDMA workspace

`ui/src/rdma/` is the imported React workspace at `/rdma`. It uses the dedicated
Linux Go agent, independently of the selected BGP topology. The browser calls
`/api/rdma/*`; Vite forwards that prefix to the private `RDMA_API_URL` upstream as `/api/*`.
Static nginx uses the upstream in its selected configuration; see [hosting](README.md#static-nginx-hosting).
Both preserve Origin. Configure the agent's exact trusted UI
origins; see [RDMA setup](../docs/rdma.md).

`types.gen.ts` is generated from Go wire structs by `make rdma-types`; do not edit
it. `./check.sh rdma` checks the generated contract. Experiment history and Cancel
controls survive RDMA tab switches, and Fabric/Benchmarks/Tuning all pause fabric
polling during runs. Failed measurements and unavailable counters must remain
visibly unavailable, never successful zero measurements.

`e2e/rdma.spec.ts` uses labeled fixtures and can regenerate the README PNGs with
`RDMA_SCREENSHOTS=1`. Live verbs and cleanup evidence belongs in
[docs/rdma.md](../docs/rdma.md); browser fixtures are not live measurements.
