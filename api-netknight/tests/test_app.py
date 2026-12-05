import sys
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from netknight import app
from netknight import test_manager as tm
from netknight.test_manager import ToolRequest
from starlette.websockets import WebSocketDisconnect


@pytest.fixture
def client() -> Iterator[TestClient]:
    tm.test_manager.running_tests.clear()
    tm.test_manager.finished_tests.clear()
    with TestClient(app) as c:
        yield c
    tm.test_manager.running_tests.clear()
    tm.test_manager.finished_tests.clear()


def test_unknown_route_is_404(client: TestClient) -> None:
    assert client.get("/nope").status_code == 404


def test_openapi_title(client: TestClient) -> None:
    body = client.get("/openapi.json").json()
    assert body["info"]["title"] == "NetKnight API"


def test_cors_allows_any_origin(client: TestClient) -> None:
    resp = client.get("/openapi.json", headers={"Origin": "http://example.test"})
    assert resp.headers["access-control-allow-origin"] == "http://example.test"


def test_stop_unknown_test_reports_not_stopped(client: TestClient) -> None:
    with client.websocket_connect("/tools/ws/stop/abc") as ws:
        assert ws.receive_json() == {"test_id": "abc", "stopped": False}


def test_subscribe_unknown_test(client: TestClient) -> None:
    with client.websocket_connect("/tools/ws/subscribe/abc") as ws:
        assert ws.receive_text() == "no test found"


def test_active_tests_empty(client: TestClient) -> None:
    with client.websocket_connect("/tools/ws/active") as ws:
        assert ws.receive_json() == {"tests": []}


def test_start_rejects_params_that_do_not_match_tool(client: TestClient) -> None:
    payload = '{"tool": "ping", "params": {"count": 3}}'
    with client.websocket_connect("/tools/ws/start") as ws:
        ws.send_text(payload)
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_text()
    assert exc.value.code == 4000


def test_start_runs_the_built_command_and_streams_output(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_build(tool: str, params: dict[str, Any]) -> list[str]:
        assert tool == "ping"
        assert params == {"host": "10.0.0.1"}
        return [sys.executable, "-c", "print('pong')"]

    monkeypatch.setattr(tm, "build_command", fake_build)
    lines: list[str] = []
    with client.websocket_connect("/tools/ws/start") as ws:
        ws.send_text('{"tool": "ping", "params": {"host": "10.0.0.1", "size": ""}}')
        while True:
            line = ws.receive_text()
            lines.append(line)
            if "process exited" in line:
                break
    assert any(line.endswith("pong") for line in lines)
    assert lines[-1].endswith("--- process exited with code 0 ---")
    assert lines[0].endswith("### 1 viewer(s) connected ###")


def test_tool_request_rejects_bad_params() -> None:
    with pytest.raises(ValueError, match="host"):
        ToolRequest(tool="ping", params={})


def test_tool_request_accepts_valid_params() -> None:
    req = ToolRequest(tool="iperf", params={"server": "s"})
    assert req.tool == "iperf"
    assert req.cmd is None
