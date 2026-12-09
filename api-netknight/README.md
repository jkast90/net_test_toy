# NetKnight host tools API

NetKnight runs network tools inside lab hosts and streams their output over
WebSockets. The UI's **Testing** page reaches it through the container manager's
host proxy. `netknight/main.py` defines the FastAPI routes; `/docs` exposes the
running service's API contract.

| Module | Responsibility |
| --- | --- |
| `main.py` | REST/WebSocket routes and active-session controls |
| `test_manager.py` | Test sessions, output history, and listener lifecycle |
| `tool_runner.py` | Tool argument construction and process execution |
| `models.py` | Requests and tool parameters |
| `common.py` | Shared parameter handling |

The host image is defined by `docker_base/host-netknight/dockerfile`, using the
host API on port 8000. The manager assigns each host's published port.

From the repository root:

```bash
./check.sh netknight
```

The check creates an isolated `.venv`, installs this package, and runs Ruff,
strict mypy, and pytest. Tests fake processes and network services; they do not
send lab traffic. For a running disposable lab, see the
[live UI workflow](../ui-net-test-toy/ui/e2e/README.md).

The former unused `traffic_tester` integration was removed. Host tests use the
maintained session manager and runner above; RDMA experiments use the separate
[RDMA agent](../rdma/README.md).
