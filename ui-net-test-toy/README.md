# Network lab UI

The React app lives in `ui/`. It includes the BGP topology builder, dashboard,
BMP and NetFlow monitors, host tools, and the RDMA workspace.

```bash
cd ui-net-test-toy/ui
yarn install --immutable
yarn dev
```

Use Node 26 and Yarn 4 through corepack. The dev server listens on port 3000;
Compose uses `ui/Dockerfile.dev` and the same Vite server. Configure the manager
in the UI and copy `ui/.env.example` to `ui/.env.local` for local options.

## Source and checks

- `ui/src/bgp/`: topology, dashboard, monitoring, and host-tool views.
- `ui/src/rdma/`: RDMA UI, with generated agent wire types.
- `ui/src/_common/`: shared shell, components, state, services, and utilities.
- `ui/src/auth/` and `ui/src/about/`: sign-in support and app information.
- `ui/e2e/`: offline browser fixtures, screenshot capture, and opt-in live tests.

Run `./check.sh ui` from the repository root for typecheck, lint, unit tests, and
build. See [browser tests and screenshots](ui/e2e/README.md) and
[working agreements](AGENTS.md). RDMA setup is in the [RDMA guide](../docs/rdma.md).

## Static nginx hosting

`ui/dockerfile` builds the app and serves it with the nginx base image's standard
entrypoint. It uses `ui/nginx.http.conf` on port 80. The Compose development stack
does not use this image.

For TLS, mount `ui/nginx.https.conf` as `/etc/nginx/conf.d/default.conf` and mount
`server.crt` and `server.key` under `/etc/nginx/ssl/`. This configuration redirects
HTTP to HTTPS. Select one server configuration; do not load both at once.
The local certificate helper is `ssl/make-dev-certs.sh`.

For RDMA, set `/api/rdma/`'s `proxy_pass` in the selected nginx configuration to
the private agent's reachable address, retaining the `/api/` suffix and streaming
settings. `RDMA_API_URL` configures Vite only; nginx uses its configuration file.
Keep the agent's trusted UI origins aligned with the browser URL.

Vite embeds `VITE_*` settings at build time. This image does not generate
`window.RUNTIME_CONFIG`; an external host may supply that optional override.
