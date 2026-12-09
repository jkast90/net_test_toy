"""The NetFlow tap's pmacctd configuration exports on short timers, as the nodes' softflowd does."""

import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[3] / "images" / "netflow-tap" / "pmacctd-conf.sh"


def render(**env: str) -> dict[str, str]:
    done = subprocess.run(
        ["bash", str(SCRIPT)], capture_output=True, text=True, check=True, env={"PATH": os.environ["PATH"], **env}
    )
    lines = [line for line in done.stdout.splitlines() if line and not line.startswith("!")]
    return dict(line.split(": ", 1) for line in lines)


def test_the_tap_expires_flows_within_a_minute() -> None:
    timeouts = dict(item.split("=") for item in render()["nfprobe_timeouts"].split(":"))
    assert {"tcp", "tcp.rst", "tcp.fin", "udp", "icmp", "general", "maxlife", "expint"} == set(timeouts)
    assert all(int(seconds) <= 60 for seconds in timeouts.values())
    assert int(timeouts["expint"]) <= 10


def test_the_collector_and_timeouts_come_from_the_environment() -> None:
    conf = render(COLLECTOR_IP="10.1.2.3", COLLECTOR_PORT="9996", NETFLOW_VERSION="9", NFPROBE_TIMEOUTS="icmp=5")
    assert conf["nfprobe_receiver"] == "10.1.2.3:9996"
    assert conf["nfprobe_version"] == "9"
    assert conf["nfprobe_timeouts"] == "icmp=5"
