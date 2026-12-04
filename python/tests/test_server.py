"""Server-side protocol behaviour, checked in-process with the official client."""

from __future__ import annotations

import pytest
from helpers import SKILLS, good_server

from mcp import Client
from mcp.shared.exceptions import MCPError
from mcp.types import INVALID_PARAMS

from skillet.catalog import SkillCatalog
from skillet.host.connection import ServerConnection, _AnyResult, _ListSkillsParams, _ListSkillsRequest
from skillet.server import build_server
from skillet.spec import parse_entry, sha256_digest

pytestmark = pytest.mark.anyio


async def test_discovery_declares_extension_and_resources():
    async with Client(good_server()) as client:
        caps = client.server_capabilities
        assert "io.modelcontextprotocol/skills" in (caps.extensions or {})
        assert caps.resources is not None


async def test_list_results_carry_cache_fields_and_paginate():
    async with Client(build_server(SkillCatalog.from_directory(SKILLS))) as client:
        result = (await client.session.send_request(_ListSkillsRequest(params=_ListSkillsParams()), _AnyResult)).model_dump()
        assert result["resultType"] == "complete"
        assert result["cacheScope"] == "private" and result["ttlMs"] > 0
        assert len(result["skills"]) == 2 and "nextCursor" not in result


async def test_pagination_with_small_pages(monkeypatch):
    monkeypatch.setattr("skillet.server.DEFAULT_PAGE_SIZE", 1)
    async with Client(build_server(SkillCatalog.from_directory(SKILLS))) as client:
        conn = ServerConnection("t", client)
        entries = await conn.list_skills()
        assert [e["frontmatter"]["name"] for e in entries] == ["incident-summary", "kafka-lag-triage"]


async def test_every_listed_file_is_readable_and_matches_its_digest():
    async with Client(good_server()) as client:
        conn = ServerConnection("t", client)
        for raw in await conn.list_skills():
            entry = parse_entry(raw)
            for f in entry.resources:
                data = await conn.read_bytes(f.uri)
                assert len(data) == f.size and sha256_digest(data) == f.digest
            assert await conn.get_skill(entry.uri) == raw


@pytest.mark.parametrize("uri", ["skill://nope/SKILL.md", "skill://kafka-lag-triage/references/thresholds.md"])
async def test_skills_get_rejects_unknown_or_non_skill_uris(uri):
    async with Client(good_server()) as client:
        with pytest.raises(MCPError) as exc:
            await ServerConnection("t", client).get_skill(uri)
        assert exc.value.code == INVALID_PARAMS
