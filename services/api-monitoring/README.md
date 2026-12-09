# Monitoring API

One FastAPI service runs the BMP server and NetFlow collector as asynchronous
background tasks. `unified_monitoring_api.py` owns startup/shutdown and mounts the
collector applications under `/bmp` and `/netflow`. `main.py` also starts this
unified application; it is not a multiprocessing coordinator.

## Run and configure

From the repository root, `make up` starts the stack and creates the shared
management network. For only the monitoring service after that network exists:

```sh
docker compose up -d monitoring
docker compose logs -f monitoring
```

For local development, from `services/api-monitoring/` after installing
`requirements.txt` into a virtual environment, run `python main.py`.

| Environment variable | Default | Purpose |
| --- | --- | --- |
| `MONITORING_API_PORT` | `5002` | HTTP API |
| `BMP_LISTEN_HOST` | `0.0.0.0` | BMP listener address |
| `BMP_LISTEN_PORT` | `11019` | BMP TCP port |
| `NETFLOW_PORT` | `2055` | NetFlow UDP port |

Compose publishes those ports and names the container `netstream-monitoring`.
The host's Python checks use 3.13; deployed images currently use Python 3.15.

## Read the collected state

| Endpoint | What it returns |
| --- | --- |
| `/` | Service availability and collector counts |
| `/bmp/peers` | Current BMP peers; disconnected sessions are removed |
| `/bmp/routes` | Routes received through BMP |
| `/bmp/stats` | Peer, route and unique-prefix counts, recent message rate and update time |
| `/netflow/flows` | Collected flow records |

The statistics route derives its values from the BMP server's state. The UI's
monitor pages discover nodes through Container Manager proxies. Host reboot and
short-timeout NetFlow export fixes are recorded in [backend parity record](../../docs/validation/backend-parity.md);
this README does not claim a new live BGP validation run.

The mounted applications expose their own OpenAPI documentation at `/bmp/docs`
and `/netflow/docs`. Source: `bmp_server.py`, `netflow_collector.py` and
`unified_monitoring_api.py`. Run `./check.sh api-monitoring` from the repository
root for lint, types and unit tests. Logs go to stdout/stderr.
