# RDMA in net_test_toy

SoftRoCE experiments are part of the main UI at **/rdma**: inspect a fabric,
run SEND/WRITE/READ and latency benchmarks, compare runs, generate incast/load,
apply impairment, and inspect counters, queue pairs, congestion, and tuning.

![RDMA fabric](../docs/images/rdma-fabric-dark.png)

*Documentation fixture, not a live lab measurement.*

[Setup, containerlab behavior, verification, and rollback](../docs/rdma.md).
The [post-review live validation](../docs/rdma.md#post-review-live-validation--2026-12-08)
covers both backends, real cancellation cleanup and a 26-endpoint queued stop.

| Location | Responsibility |
| --- | --- |
| `api/` | Linux Go agent, CLI, collector, benchmark runner, HTTP/SSE API, and tests |
| `templates/` | Host fabric lifecycle, Docker/containerlab endpoints, doctor, and bounded smoke test |
| `files/` | Endpoint image and C verbs examples |
| `tests/` | Template, shell, ownership, and pinned containerlab schema checks |
| `../ansible/rdma-host.yml` | Optional provisioning on the existing lab host |
| `../ui-net-test-toy/ui/src/rdma/` | Native React workspace, built by the main Yarn UI project |

Imported from `rdma_testing` at `b548ba9b327f2061efe269f687101fbb17626dc2`.
The Go module path is retained to avoid changing every internal import; this
checkout contains the implementation and does not fetch the sibling repository.
**net_test_toy is the maintained home for RDMA.** The original
[rdma_testing repository](https://github.com/jkast90/rdma_testing) is retired and
archived as a historical snapshot. All RDMA development, fixes, documentation,
and [issues](https://github.com/jkast90/net_test_toy/issues) belong here.

From the repository root:

```sh
python3 -m pip install -r rdma/tests/requirements.txt
make rdma-check       # Go vet/race tests, generated contract, templates, schema, Dockerfile
make rdma-types       # regenerate the UI wire types after changing Go structs
./check.sh ui         # main UI typecheck, lint, unit tests, production build
```

The CLI and C examples run on Linux. `make rdma-build RDMA_GOARCH=arm64` builds
the API and CLI for the Lima VM; the default architecture is `amd64` for the
existing lab host. The optional cEOS routed experiment remains a separate,
Docker-managed fabric and requires a locally supplied cEOS image.
