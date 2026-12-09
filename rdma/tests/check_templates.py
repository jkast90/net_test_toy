"""Render both backends, lint the real shell, validate against the pinned clab schema."""
import json
import re
import subprocess
import signal
import time
import tempfile
from pathlib import Path

import jsonschema
import yaml
from jinja2 import Environment, StrictUndefined

ROOT = Path(__file__).resolve().parents[2]
DEFAULTS = yaml.safe_load((ROOT / "ansible/rdma-host.yml").read_text())[0]["vars"]
ENV = Environment(undefined=StrictUndefined, keep_trailing_newline=True)
def portable_patterns(node):
    # The pinned schema uses Go/ECMA Unicode classes; Python re has no \p support.
    # Match the existing containerlab renderer test's identifier normalization.
    if isinstance(node, dict):
        return {key: re.sub(r"\\p\{[A-Za-z]+\}", r"\\w", value)
                if key == "pattern" and isinstance(value, str) else portable_patterns(value)
                for key, value in node.items()}
    if isinstance(node, list):
        return [portable_patterns(item) for item in node]
    return node


SCHEMA = portable_patterns(json.loads((ROOT / "services/api-container/tests/data/clab.schema.json").read_text()))


def context(backend, count):
    return {
        **DEFAULTS,
        "ansible_managed": "template check",
        "rdma_backend": backend,
        "rdma_root": "/home/lab/ntt-rdma",
        "rdma_endpoint_count": count,
        "rdma_endpoints": [
            {"name": f"rdma-{letter}", "ip": f"10.55.0.{i + 1}",
             "veth": f"rxe-veth-{letter}", "rxe_dev": f"rxe_{letter}"}
            for i, letter in enumerate("abcdefghijklmnopqrstuvwxyz"[:count])
        ],
    }


for backend in ("docker", "containerlab"):
    for count in (2, 4, 26):
        ctx = context(backend, count)
        for template in sorted((ROOT / "rdma/templates").glob("*.j2")):
            rendered = ENV.from_string(template.read_text()).render(**ctx)
            if template.name.endswith(".sh.j2"):
                with tempfile.NamedTemporaryFile("w", suffix=".sh") as script:
                    script.write(rendered)
                    script.flush()
                    subprocess.run(["bash", "-n", script.name], check=True)
                    subprocess.run(["shellcheck", script.name], check=True)
            else:
                topology = yaml.safe_load(rendered)
                jsonschema.validate(topology, SCHEMA)
                defaults = topology["topology"]["defaults"]
                assert defaults["network-mode"] == "host"
                assert defaults["image-pull-policy"] == "never"
                assert defaults["labels"]["io.net-test-toy.rdma"] == "owned"
                assert topology["prefix"] == ""
                assert set(topology["topology"]["nodes"]) == {ep["name"] for ep in ctx["rdma_endpoints"]}
print("Both RDMA backends render and validate for 2, 4, and 26 endpoints.")

# Exercise the lifecycle entry points with a foreign container. They must stop
# before invoking any destructive command, including when no owner file exists.
with tempfile.TemporaryDirectory() as directory:
    sandbox = Path(directory)
    ctx = context("docker", 2)
    ctx["rdma_root"] = str(sandbox)
    commands = sandbox / "commands"
    for name in ("guard", "up", "down", "chaos", "routed", "bench", "incast", "tune", "conformance", "congestion", "impair", "load"):
        target = sandbox / f"rdma-lab-{name}"
        target.write_text(ENV.from_string((ROOT / f"rdma/templates/rdma-lab-{name}.sh.j2").read_text()).render(**ctx))
        target.chmod(0o755)
    (sandbox / "rdma-lab-doctor").write_text("#!/bin/sh\nexit 0\n")
    (sandbox / "rdma-lab-doctor").chmod(0o755)
    (sandbox / "docker").write_text(
        '#!/bin/sh\nprintf "%s\\n" "$*" >> "$RDMA_COMMAND_LOG"\n'
        'case "$1" in info|container) exit 0;; inspect) echo foreign; exit 0;; *) exit 99;; esac\n'
    )
    (sandbox / "docker").chmod(0o755)
    import os
    for action, args in [("up", []), ("down", []), ("chaos", ["kill-container", "rdma-a"]), ("routed", ["up"]), ("routed", ["down"]), ("bench", []), ("incast", []), ("tune", []), ("conformance", []), ("congestion", ["on"]), ("impair", ["clear"]), ("load", ["start"]), ("load", ["stop"])]:
        commands.write_text("")
        result = subprocess.run([str(sandbox / f"rdma-lab-{action}"), *args],
                                env={**os.environ, "PATH": f"{sandbox}:{os.environ['PATH']}",
                                     "RDMA_COMMAND_LOG": str(commands)}, capture_output=True, text=True)
        assert result.returncode != 0, action
        assert "ownership conflict" in result.stderr, result.stderr
        assert "rm " not in commands.read_text() and "build " not in commands.read_text()
print("Foreign resources are protected across all mutating helper entry points.")

# Help must be inert even on an owned fabric; a failed or interrupted benchmark
# must clean both its detached server and client without touching load ports.
with tempfile.TemporaryDirectory() as directory:
    sandbox = Path(directory)
    ctx = context("docker", 2)
    ctx["rdma_root"] = str(sandbox)
    commands = sandbox / "commands"
    for name in ("up", "down", "bench"):
        target = sandbox / f"rdma-lab-{name}"
        target.write_text(ENV.from_string((ROOT / f"rdma/templates/rdma-lab-{name}.sh.j2").read_text()).render(**ctx))
        target.chmod(0o755)
    for name in ("rdma-lab-guard", "rdma-lab-doctor", "sleep"):
        target = sandbox / name
        target.write_text('#!/bin/sh\nprintf "%s\\n" "$0 $*" >> "$RDMA_COMMAND_LOG"\n')
        target.chmod(0o755)
    docker = sandbox / "docker"
    docker.write_text('''#!/bin/sh
printf '%s\n' "$*" >> "$RDMA_COMMAND_LOG"
if [ "$1 $2 $3" = "exec rdma-b ib_send_bw" ]; then
  if [ "$RDMA_PROBE_MODE" = signal ]; then
    echo "$$" > "$RDMA_CLIENT_PID"
    exec python3 -c 'import time; time.sleep(60)'
  fi
  exit 42
fi
''')
    docker.chmod(0o755)
    env = {**os.environ, "PATH": f"{sandbox}:{os.environ['PATH']}", "RDMA_COMMAND_LOG": str(commands)}
    for action in ("up", "down"):
        for flag in ("--help", "-h", "--unexpected"):
            commands.write_text("")
            result = subprocess.run([str(sandbox / f"rdma-lab-{action}"), flag], env=env, capture_output=True, text=True)
            assert result.returncode == (2 if flag == "--unexpected" else 0)
            assert "usage:" in result.stdout + result.stderr
            assert commands.read_text() == "", commands.read_text()
    for mode in ("failure", "signal"):
        commands.write_text("")
        client_pid = sandbox / "client-pid"
        process = subprocess.Popen([str(sandbox / "rdma-lab-bench")], env={**env, "RDMA_PROBE_MODE": mode, "RDMA_CLIENT_PID": str(client_pid)}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            if mode == "signal":
                deadline = time.monotonic() + 5
                while not client_pid.exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
                assert client_pid.exists(), "client never started"
                process.send_signal(signal.SIGTERM)
            _, stderr = process.communicate(timeout=5)
            assert process.returncode == (42 if mode == "failure" else 143), stderr
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
            if client_pid.exists():
                try:
                    os.kill(int(client_pid.read_text()), signal.SIGKILL)
                except ProcessLookupError:
                    pass
        cleanup = commands.read_text().splitlines()[-2:]
        assert len(cleanup) == 2
        for endpoint, line in zip(("rdma-a", "rdma-b"), cleanup):
            assert line.startswith(f"exec {endpoint} pkill -9 -f "), line
            assert "18[0-9]" in line and "19[0-9]" not in line, line
print("Lifecycle help is inert; benchmark failure and interruption clean both endpoints.")
