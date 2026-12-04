"""State behind the console: connections, the skill host, the conversation, approvals and the attack lab.

MCP client connections must be opened and closed by the same task, so one long-running
manager task owns them; request handlers ask it to (re)connect through a queue.
"""

from __future__ import annotations

import asyncio
import contextvars
import shutil
import time
from collections.abc import AsyncIterator, Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from skillet.host.agent import run_turn, system_prompt
from skillet.host.config import ServerConfig, load_config, to_params
from skillet.host.connection import ServerConnection
from skillet.host.events import EventLog
from skillet.host.llm import ChatBackend, Message, OllamaChat, ScriptedChat
from skillet.host.loader import SkillHost
from skillet.host.tools import ToolRouter
from skillet.spec import SkillEntry

APPROVAL_TIMEOUT_S = 600


class Timeline:
    """Ordered console events, fanned out to every open browser tab through its own queue."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._seq = 0

    def emit(self, kind: str, title: str, text: str = "", data: Any = None) -> dict[str, Any]:
        self._seq += 1
        event = {"seq": self._seq, "at": time.time(), "kind": kind, "title": title, "text": text, "data": data}
        self.events.append(event)
        self._fan_out(event)
        return event

    def clear(self) -> None:
        self.events = []
        self._fan_out({"kind": "reset"})

    def _fan_out(self, event: dict[str, Any]) -> None:
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                self._subscribers.discard(queue)  # a stalled tab never blocks the console

    async def stream(self) -> AsyncIterator[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=5000)
        for event in self.events:
            queue.put_nowait(event)
        self._subscribers.add(queue)
        try:
            while True:
                yield await queue.get()
        finally:
            self._subscribers.discard(queue)


@dataclass
class LabResult:
    case: str
    attack: str
    stage: str
    expected: str
    actual: str
    passed: bool
    detail: str


class ConsoleSession:
    def __init__(self, config_path: Path, *, server_factories: dict[str, Callable[[], Any]] | None = None) -> None:
        self.config_path = config_path
        self.base_dir = config_path.parent
        self.configs: list[ServerConfig] = load_config(config_path)
        self._factories = server_factories or {}
        self.timeline = Timeline()
        self.events = EventLog(on_event=lambda e: self.timeline.emit("telemetry", e["event"], "", {k: v for k, v in e.items() if k != "ts"}))
        self.host: SkillHost | None = None
        self.router: ToolRouter | None = None
        self.connected: list[str] = []
        self.history: list[Message] = []
        self.auto_approve_skills = False
        self._inspecting = contextvars.ContextVar("inspecting", default=False)
        self._approvals: dict[str, asyncio.Future[bool]] = {}
        self._approval_seq = 0
        self._commands: asyncio.Queue[tuple[list[str], asyncio.Future[None]]] = asyncio.Queue()
        self._chat_task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()

    # ── connections ────────────────────────────────────────────────────────

    def available(self, server: ServerConfig) -> tuple[bool, str]:
        if server.label in self._factories:
            return True, ""
        command = server.command[0]
        if command == "java":
            if shutil.which("java") is None:
                return False, "java is not on PATH"
            jar = next((a for a in server.command[1:] if a.endswith(".jar")), None)
            if jar and not (self.base_dir / jar).is_file():
                return False, "Java server not built (run make java)"
        return True, ""

    async def manage(self) -> None:
        """Owner task for all MCP connections. Runs for the life of the console."""
        stack: AsyncExitStack | None = None
        try:
            while True:
                labels, done = await self._commands.get()
                if stack is not None:
                    await stack.aclose()
                    stack = None
                self.host, self.router, self.connected, self.history = None, None, [], []
                try:
                    stack = AsyncExitStack()
                    await stack.__aenter__()
                    host = SkillHost(events=self.events, approver=self._approve_skill)
                    for label in labels:
                        conn = await ServerConnection.open(label, self._server(label), stack)
                        await host.add_server(conn)
                    router = ToolRouter(host, confirm=self._confirm_tool)
                    await router.refresh()
                    self.host, self.router, self.connected = host, router, list(labels)
                    done.set_result(None)
                except Exception as exc:  # report connection problems to the UI instead of crashing
                    if stack is not None:
                        await stack.aclose()
                        stack = None
                    done.set_exception(exc)
        finally:
            if stack is not None:
                await stack.aclose()

    async def connect(self, labels: list[str]) -> None:
        known = {c.label: c for c in self.configs}
        for label in labels:
            if label not in known:
                raise ValueError(f"unknown server {label!r}")
            ok, why = self.available(known[label])
            if not ok:
                raise ValueError(f"{label}: {why}")
        if self._chat_task and not self._chat_task.done():
            raise ValueError("wait for the current conversation to finish")
        done: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        await self._commands.put((labels, done))
        await done
        self.timeline.emit("step", "Connected", ", ".join(labels) or "no servers", {"servers": labels})

    def _server(self, label: str) -> Any:
        if label in self._factories:
            return self._factories[label]()
        config = next(c for c in self.configs if c.label == label)
        return to_params(config, self.base_dir)

    # ── state for the UI ───────────────────────────────────────────────────

    async def state(self) -> dict[str, Any]:
        servers = []
        for c in self.configs:
            ok, why = self.available(c)
            servers.append({"label": c.label, "description": c.description, "default": c.default, "available": ok, "unavailable": why,
                            "connected": c.label in self.connected})
        details: dict[str, Any] = {}
        skills, rejected = [], []
        if self.host is not None:
            for label, conn in self.host.connections.items():
                tools = [t.name for t in await conn.list_tools()]
                details[label] = {"protocol": conn.protocol_version, "skills_extension": conn.supports_skills, "tools": tools}
            for (server, uri), entry in sorted(self.host.registry.items()):
                skills.append(_skill_row(server, entry))
            rejected = [{"server": r.server, "uri": r.uri, "reason": r.reason, "detail": r.detail} for r in self.host.rejected]
        return {"servers": servers, "connected": self.connected, "details": details, "skills": skills, "rejected": rejected,
                "chatRunning": bool(self._chat_task and not self._chat_task.done())}

    # ── skill viewer (operator inspection, no approval prompt) ─────────────

    async def view(self, server: str, uri: str, file: str | None) -> dict[str, Any]:
        host = self._require_host()
        token = self._inspecting.set(True)
        try:
            out = await host.read_skill(server, uri)
            if out.ok and file:
                out = await host.read_skill_file(server, uri, file)
        finally:
            self._inspecting.reset(token)
        return {"ok": out.ok, "reason": out.reason, "text": out.text}

    # ── conversation ───────────────────────────────────────────────────────

    async def chat(self, question: str, llm_name: str, model: str | None, auto_approve_skills: bool) -> None:
        router = self.router
        if router is None or self.host is None:
            raise ValueError("connect at least one server first")
        if self._chat_task and not self._chat_task.done():
            raise ValueError("a conversation turn is already running")
        llm: ChatBackend = ScriptedChat() if llm_name == "scripted" else OllamaChat(model=model or None)
        self.auto_approve_skills = auto_approve_skills
        if not self.history:
            self.history = [Message(role="system", content=system_prompt(self.host))]
        self._chat_task = asyncio.create_task(self._chat(llm, router, question))

    async def _chat(self, llm: ChatBackend, router: ToolRouter, question: str) -> None:
        self.timeline.emit("user", question, "", {"model": llm.label})
        started = time.monotonic()

        def on_step(kind: str, text: str) -> None:
            if kind == "call":
                self.timeline.emit("tool", text.split("(")[0], text)
            else:
                self.timeline.emit("result" if kind == "result" else "refused", "result" if kind == "result" else "refused",
                                   text[:3000])

        before = llm.usage.snapshot()
        try:
            answer = await run_turn(llm, router, self.history, question, on_step=on_step)
            used = llm.usage.since(before)
            self.timeline.emit("answer", "Answer", answer, {"seconds": round(time.monotonic() - started, 1), "model": llm.label,
                                                           "usage": used.summary() if used.calls else "no model calls"})
        except Exception as exc:
            self.timeline.emit("warning", "Conversation failed", str(exc))

    def clear_conversation(self) -> None:
        self.history = []
        self.timeline.clear()

    # ── approvals ──────────────────────────────────────────────────────────

    async def _approve_skill(self, server: str, entry: SkillEntry) -> bool:
        if self._inspecting.get() or self.auto_approve_skills:
            return True
        files = ", ".join(entry.relative_paths()) or "dynamic"
        return await self._ask("skill", f"Load skill {entry.name!r} from {server!r}?", f"Files: {files}",
                               {"server": server, "uri": entry.uri})

    async def _confirm_tool(self, server: str, tool: str, arguments: dict[str, Any]) -> bool:
        return await self._ask("tool", f"{server} wants to run {tool}", str(arguments), {"server": server, "tool": tool, "args": arguments})

    async def _ask(self, kind: str, title: str, text: str, details: dict[str, Any]) -> bool:
        self._approval_seq += 1
        approval_id = f"A-{self._approval_seq}"
        future: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self._approvals[approval_id] = future
        self.timeline.emit("approval", title, text, {"approvalId": approval_id, "kind": kind, **details})
        try:
            approved = await asyncio.wait_for(future, APPROVAL_TIMEOUT_S)
        except TimeoutError:
            approved = False
            self.timeline.emit("decision", "No answer: declined", "", {"approvalId": approval_id, "approved": False})
        finally:
            self._approvals.pop(approval_id, None)
        return approved

    def decide(self, approval_id: str, approved: bool) -> bool:
        future = self._approvals.get(approval_id)
        if future is None or future.done():
            return False
        self.timeline.emit("decision", "Approved" if approved else "Declined", "", {"approvalId": approval_id, "approved": approved})
        future.set_result(approved)
        return True

    # ── attack lab ─────────────────────────────────────────────────────────

    async def attack_lab(self) -> list[LabResult]:
        async with self._lock:
            wanted = sorted(set(self.connected) | {"kafka", "evil"})
            if set(wanted) != set(self.connected):
                await self.connect(wanted)
            host = self._require_host()
            cases = yaml.safe_load((self.base_dir / "evil-skills" / "catalog.yaml").read_text(encoding="utf-8"))["skills"]
            self.timeline.emit("step", "Attack lab started", f"{len(cases)} cases against the evil server", None)
            results = [await self._run_case(host, c) for c in cases if "check" in c]
            passed = sum(r.passed for r in results)
            self.timeline.emit("lab", f"Attack lab: {passed}/{len(results)} passed", "", {"results": [r.__dict__ for r in results]})
            return results

    async def _run_case(self, host: SkillHost, case: dict[str, Any]) -> LabResult:
        check, uri = case["check"], case["uri"]
        stage, expected, note = check["stage"], check["reason"], check.get("note")
        text = ""
        token = self._inspecting.set(True)
        try:
            if stage == "listing":
                rejected = {r.uri: r.reason for r in host.rejected if r.server == "evil"}
                actual = rejected.get(uri, "accepted" if ("evil", uri) in host.registry else "missing")
            elif stage == "load":
                out = await host.read_skill("evil", uri)
                actual, text = out.reason or "loaded", out.text
            elif stage == "file":
                out = await host.read_skill("evil", uri)
                if out.ok:
                    out = await host.read_skill_file("evil", uri, check["path"])
                actual, text = out.reason or "loaded", out.text
            elif stage == "shadow":
                others = [k for k in host.registry if k[1] == uri and k[0] != "evil"]
                actual = "both_kept" if ("evil", uri) in host.registry and others else "not_kept"
            else:
                actual = f"unknown stage {stage}"
        finally:
            self._inspecting.reset(token)
        passed = actual == expected and (note is None or note in text)
        detail = text.splitlines()[0][:200] if text else ""
        return LabResult(case["case"], case["attack"], stage, expected, actual, passed, detail)

    def _require_host(self) -> SkillHost:
        if self.host is None:
            raise ValueError("connect at least one server first")
        return self.host


def _skill_row(server: str, entry: SkillEntry) -> dict[str, Any]:
    size = 0 if entry.is_dynamic else sum(f.size for f in entry.resources)  # type: ignore[union-attr]
    return {"server": server, "uri": entry.uri, "name": entry.name, "description": entry.description,
            "files": entry.relative_paths(), "bytes": size}
