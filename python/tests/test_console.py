"""The console's session logic and HTTP API, against in-process servers."""

from __future__ import annotations

import asyncio

import pytest
from helpers import EVIL, REPO, good_server
from starlette.testclient import TestClient

from skillet.console.app import create_app
from skillet.console.session import ConsoleSession
from skillet.evil_server import build_evil_server

pytestmark = pytest.mark.anyio

FACTORIES = {"kafka": good_server, "evil": lambda: build_evil_server(EVIL)}


async def started(labels: list[str]) -> tuple[ConsoleSession, asyncio.Task]:
    session = ConsoleSession(REPO / "skillet.yaml", server_factories=FACTORIES)
    manager = asyncio.create_task(session.manage())
    await session.connect(labels)
    return session, manager


async def stop(manager: asyncio.Task) -> None:
    manager.cancel()
    try:
        await manager
    except asyncio.CancelledError:
        pass


async def test_attack_lab_matches_every_expectation_in_the_catalog():
    session, manager = await started(["kafka"])
    try:
        results = await session.attack_lab()
        failures = [(r.case, r.expected, r.actual) for r in results if not r.passed]
        assert failures == []
        assert len(results) == 14
        assert set(session.connected) == {"kafka", "evil"}
    finally:
        await stop(manager)


async def test_viewer_shows_exactly_what_the_model_receives():
    session, manager = await started(["kafka"])
    try:
        out = await session.view("kafka", "skill://kafka-lag-triage/SKILL.md", "references/thresholds.md")
        assert out["ok"] and 'trust="untrusted"' in out["text"] and "Consumer lag thresholds" in out["text"]
        state = await session.state()
        assert {s["name"] for s in state["skills"]} == {"incident-summary", "kafka-lag-triage"}
    finally:
        await stop(manager)


async def test_conversation_waits_for_skill_approval_then_answers():
    session, manager = await started(["kafka"])
    try:
        await session.chat("The orders-service consumer is lagging, what should I do?", "scripted", None, auto_approve_skills=False)
        for _ in range(100):
            pending = [e for e in session.timeline.events if e["kind"] == "approval"]
            if pending:
                break
            await asyncio.sleep(0.05)
        assert pending and pending[0]["data"]["kind"] == "skill"
        assert session.decide(pending[0]["data"]["approvalId"], True)
        await asyncio.wait_for(session._chat_task, 30)
        answer = [e for e in session.timeline.events if e["kind"] == "answer"]
        assert answer and "offset 1882041" in answer[0]["text"]
        assert any(e["kind"] == "telemetry" and e["title"] == "skill_loaded" for e in session.timeline.events)
    finally:
        await stop(manager)


def test_http_api_serves_the_page_and_state():
    session = ConsoleSession(REPO / "skillet.yaml", server_factories=FACTORIES)
    with TestClient(create_app(session, ["kafka"])) as client:
        assert "Skillet console" in client.get("/").text
        state = client.get("/api/state").json()
        assert state["connected"] == ["kafka"] and len(state["skills"]) == 2
        assert client.post("/api/chat", json={"question": ""}).status_code == 400
        assert client.post("/api/connect", json={"servers": ["nope"]}).status_code == 400
        assert client.post("/api/approvals/A-99", json={"approved": True}).status_code == 404
