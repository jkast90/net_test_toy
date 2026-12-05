import asyncio
import logging
import shlex
import signal
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ValidationError, ValidationInfo, field_validator
from starlette.websockets import WebSocket, WebSocketState

from netknight.models import CurlArgs, HpingArgs, HttpServerArgs, IperfArgs, PingArgs, TracerouteArgs
from netknight.tool_runner import build_command

logger = logging.getLogger("default")


class ToolRequest(BaseModel):
    tool: Literal["ping", "traceroute", "hping", "iperf", "curl", "http_server"]
    params: dict[str, Any]
    cmd: list[str] | None = None
    init_time: datetime | None = None

    @field_validator("params")
    @classmethod
    def _validate_params(cls, v: dict[str, Any], info: ValidationInfo) -> dict[str, Any]:
        schema_map = {
            "ping": PingArgs,
            "traceroute": TracerouteArgs,
            "hping": HpingArgs,
            "iperf": IperfArgs,
            "curl": CurlArgs,
            "http_server": HttpServerArgs,
        }
        logger.warning(info)
        try:
            schema_map[info.data["tool"]](**v)
        except ValidationError as e:
            raise ValueError(str(e)) from e
        return v


@dataclass
class TestSession:
    tool_request: ToolRequest
    proc: asyncio.subprocess.Process
    test_id: str
    listeners: list[WebSocket] = field(default_factory=list)
    output_history: list[str] = field(default_factory=list)
    init_time: str = field(default_factory=lambda: datetime.now(UTC).replace(tzinfo=None).isoformat())

    @classmethod
    async def create(cls, tool_request: ToolRequest) -> "TestSession":
        test_id = str(uuid.uuid4())
        tool_request.cmd = build_command(tool_request.tool, tool_request.params)
        proc = await asyncio.create_subprocess_exec(
            *tool_request.cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_IGN),
        )
        return cls(tool_request=tool_request, proc=proc, test_id=test_id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "test_id": self.test_id,
            "tool": self.tool_request.tool,
            "start": self.tool_request.init_time,
            "status": "running" if self.proc.returncode is None else "finished",
            "viewers": len(self.listeners),
            "params": self.tool_request.params,
        }

    async def register_listener(self, ws: WebSocket) -> None:
        if ws not in self.listeners:
            self.listeners.append(ws)
            await self._record_and_broadcast(f"### {len(self.listeners)} viewer(s) connected ###")
            await test_manager.notify_active_tests_update()

    async def _forward_test_output(self) -> None:
        if not self.proc.stdout:
            return

        await self._record_and_broadcast(f"## Output from test_id: {self.test_id} ##")
        await self._record_and_broadcast(
            "# Results from command: " + " ".join(shlex.quote(c) for c in self.tool_request.cmd or [])
        )

        logger.warning(dir(self.proc))
        self.listeners = [ws for ws in self.listeners if ws.application_state == WebSocketState.CONNECTED]
        if hasattr(self.proc, "stderr") and self.proc.stderr is not None:
            async for raw in self.proc.stderr:
                line = raw.decode().rstrip()
                await self._record_and_broadcast(line)
        async for raw in self.proc.stdout:
            line = raw.decode().rstrip()
            await self._record_and_broadcast(line)

            self.listeners = [ws for ws in self.listeners if ws.application_state == WebSocketState.CONNECTED]

        rc = await self.proc.wait()
        await self._record_and_broadcast(f"--- process exited with code {rc} ---")
        await test_manager.notify_active_tests_update()

    async def _record_and_broadcast(self, text: str) -> None:
        timestamp = datetime.now(UTC).isoformat()
        stamped_text = f"[{timestamp}] {text}"

        self.output_history.append(stamped_text)

        still_connected = []
        for ws in list(self.listeners):
            try:
                await ws.send_text(stamped_text)
                if ws.application_state == WebSocketState.CONNECTED:
                    still_connected.append(ws)
            except Exception:
                pass
        self.listeners = still_connected

    async def replay_history(self, ws: WebSocket) -> None:
        for line in self.output_history:
            try:
                await ws.send_text(line)
            except Exception:
                break


class TestManager:
    def __init__(self) -> None:
        self.running_tests: dict[str, TestSession] = {}
        self.finished_tests: dict[str, TestSession] = {}
        self.active_ws_connections: list[WebSocket] = []  # NEW

    async def register(self, session: TestSession) -> None:
        self.running_tests[session.test_id] = session

    async def list_active_tests(self) -> list[dict[str, Any]]:
        await self.clean_completed_tests()
        return [
            *[session.to_dict() for session in self.running_tests.values()],
            *[session.to_dict() for session in self.finished_tests.values()],
        ]

    async def clean_completed_tests(self) -> None:
        completed = []
        for test_id in list(self.running_tests.keys()):
            session = self.running_tests[test_id]
            if session.proc.returncode is not None:  # <-- do NOT await wait()
                self.finished_tests[test_id] = session
                completed.append(test_id)
        for test_id in completed:
            self.running_tests.pop(test_id, None)

    def get_session(self, test_id: str) -> TestSession | None:
        return self.running_tests.get(test_id) or self.finished_tests.get(test_id)

    async def stop(self, test_id: str) -> bool:
        session = self.running_tests.pop(test_id, None)
        if self.finished_tests.get(test_id):
            self.finished_tests.pop(test_id)
            return True
        if session:
            self.finished_tests[test_id] = session
            if session.proc and session.proc.returncode is None:
                session.proc.kill()
                return True
        return False

    async def register_ws_connection(self, ws: WebSocket) -> None:
        self.active_ws_connections.append(ws)

    async def unregister_ws_connection(self, ws: WebSocket) -> None:
        if ws in self.active_ws_connections:
            self.active_ws_connections.remove(ws)

    async def notify_active_tests_update(self) -> None:
        active_tests = await self.list_active_tests()
        disconnected = []
        for ws in list(self.active_ws_connections):
            try:
                if ws.application_state == WebSocketState.CONNECTED:
                    await ws.send_json({"tests": active_tests})
                else:
                    disconnected.append(ws)
            except Exception:
                disconnected.append(ws)
        for ws in disconnected:
            await self.unregister_ws_connection(ws)


test_manager = TestManager()
