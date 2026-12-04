"""One suite, two servers: the Python and Java servers must both follow SEP-2640 and agree byte for byte.

Each server runs as a real subprocess over stdio and is driven by the official MCP Python client.
"""

from __future__ import annotations

import json

import pytest

from mcp.shared.exceptions import MCPError
from mcp.types import INVALID_PARAMS

from skillet.spec import parse_entry, sha256_digest

pytestmark = pytest.mark.anyio

TOOL_CALLS = [
    ("list_consumer_groups", {}),
    ("get_consumer_lag", {"group": "orders-service"}),
    ("get_consumer_lag", {"group": "search-indexer"}),
    ("get_consumer_lag", {"group": "does-not-exist"}),
    ("peek_messages", {"topic": "orders", "partition": 1, "limit": 2}),
    ("peek_messages", {"topic": "orders", "partition": 9}),
    ("reset_offsets", {"group": "orders-service", "partition": 1, "to_offset": 1882042}),
]


async def test_negotiates_2026_07_28_and_declares_skills(conn):
    assert conn.protocol_version == "2026-07-28"
    assert conn.supports_skills


async def test_every_entry_is_valid_and_every_file_verifies(conn):
    entries = [parse_entry(raw) for raw in await conn.list_skills()]
    assert {e.name for e in entries} == {"incident-summary", "kafka-lag-triage"}
    for entry in entries:
        for f in entry.resources:
            data = await conn.read_bytes(f.uri)
            assert (len(data), sha256_digest(data)) == (f.size, f.digest), f.uri


async def test_skills_get_returns_the_listed_entry(conn):
    for raw in await conn.list_skills():
        assert await conn.get_skill(raw["uri"]) == raw


@pytest.mark.parametrize("uri", ["skill://missing/SKILL.md", "skill://kafka-lag-triage/references/thresholds.md"])
async def test_skills_get_errors_with_invalid_params(conn, uri):
    with pytest.raises(MCPError) as exc:
        await conn.get_skill(uri)
    assert exc.value.code == INVALID_PARAMS


async def test_unknown_resource_errors_with_invalid_params(conn):
    with pytest.raises(MCPError) as exc:
        await conn.read_bytes("skill://missing/SKILL.md")
    assert exc.value.code == INVALID_PARAMS


async def test_tool_annotations(conn):
    tools = {t.name: t for t in await conn.list_tools()}
    assert set(tools) == {"list_consumer_groups", "get_consumer_lag", "peek_messages", "reset_offsets"}
    assert tools["reset_offsets"].annotations.destructive_hint is True
    for name in ("list_consumer_groups", "get_consumer_lag", "peek_messages"):
        assert tools[name].annotations.read_only_hint is True


async def test_python_and_java_publish_identical_catalogs(both):
    py, java = both
    assert await py.list_skills() == await java.list_skills()


async def test_python_and_java_tools_agree(both):
    py, java = both
    for name, arguments in TOOL_CALLS:
        a, b = await py.call_tool(name, arguments), await java.call_tool(name, arguments)
        assert a.is_error == b.is_error, name
        text_a, text_b = a.content[0].text, b.content[0].text
        if a.is_error:
            assert text_a == text_b, (name, arguments)
        else:
            assert json.loads(text_a) == json.loads(text_b), (name, arguments)
