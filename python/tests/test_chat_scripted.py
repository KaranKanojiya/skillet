"""The full chat loop with the scripted model: host, router and server are all real."""

from __future__ import annotations

from contextlib import AsyncExitStack

import pytest
from helpers import good_server

from skillet.host.agent import run_turn, system_prompt
from skillet.host.connection import ServerConnection
from skillet.host.llm import Message, ScriptedChat
from skillet.host.loader import SkillHost
from skillet.host.tools import ToolRouter

pytestmark = pytest.mark.anyio


async def test_kafka_walkthrough_end_to_end():
    async def deny(*_):
        return False

    host = SkillHost()
    steps: list[str] = []
    async with AsyncExitStack() as stack:
        await host.add_server(await ServerConnection.open("kafka", good_server(), stack))
        router = ToolRouter(host, confirm=deny)
        await router.refresh()
        history = [Message(role="system", content=system_prompt(host))]
        answer = await run_turn(
            ScriptedChat(),
            router,
            history,
            "The orders-service consumer is lagging, what should I do?",
            on_step=lambda kind, text: steps.append(f"{kind}:{text.split('(')[0]}") if kind == "call" else None,
        )

    assert steps == ["call:read_skill", "call:kafka__get_consumer_lag", "call:kafka__peek_messages"]
    assert "partition 1 at 48,210" in answer
    assert "offset 1882041" in answer
    assert "approval" in answer
    assert 'server="kafka"' in system_prompt(host)
