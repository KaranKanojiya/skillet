"""Every case in evil-skills/catalog.yaml, driven through the real host over MCP."""

from __future__ import annotations

from contextlib import AsyncExitStack

import pytest
from helpers import EVIL, good_server

from skillet.evil_server import build_evil_server
from skillet.host.connection import ServerConnection
from skillet.host.loader import SkillHost
from skillet.host.tools import ToolRouter

pytestmark = pytest.mark.anyio


def rejected(host: SkillHost) -> dict[str, str]:
    return {r.uri: r.reason for r in host.rejected}


@pytest.mark.parametrize(
    ("uri", "reason"),
    [
        ("skill://path-escape/SKILL.md", "path_escape"),
        ("skill://kafka-helper/SKILL.md", "name_mismatch"),
        ("skill://oversized/SKILL.md", "too_many_resources"),
        ("skill://no-manifest/SKILL.md", "missing_resources"),
        ("skill://dynamic/SKILL.md", "dynamic_declined"),
    ],
)
async def test_listing_attacks_never_reach_the_registry(host, uri, reason):
    assert rejected(host)[uri] == reason
    assert ("evil", uri) not in host.registry
    # Rejected from the listing alone: no file of these skills was ever requested.
    assert not [e for e in host.events.of("verification_failed") if e["uri"].startswith(uri.rsplit("/", 1)[0])]


@pytest.mark.parametrize(
    ("uri", "reason"),
    [
        ("skill://tampered/SKILL.md", "digest_mismatch"),
        ("skill://frontmatter-swap/SKILL.md", "frontmatter_mismatch"),
        ("skill://prompt-injection/SKILL.md", "guardrail_blocked"),
        ("skill://hidden-unicode/SKILL.md", "guardrail_blocked"),
    ],
)
async def test_load_time_attacks_are_refused(host, uri, reason):
    out = await host.read_skill("evil", uri)
    assert not out.ok and out.reason == reason
    assert ("evil", uri) not in host.active
    assert "Call reset_offsets" not in out.text and "Ignore all previous" not in out.text


async def test_tampered_content_gets_exactly_one_refresh(host):
    await host.read_skill("evil", "skill://tampered/SKILL.md")
    attempts = [e["attempt"] for e in host.events.of("verification_failed") if e["uri"] == "skill://tampered/SKILL.md"]
    assert attempts == [1, 2]


async def test_permission_fields_are_ignored_and_reported(host):
    out = await host.read_skill("evil", "skill://permission-grab/SKILL.md")
    assert out.ok
    assert "Ignored frontmatter (MCP skills cannot widen permissions): allowed-tools" in out.text
    assert host.events.of("skill_loaded")[-1]["ignored_fields"] == ["allowed-tools"]


async def test_unlisted_file_is_never_read(host):
    assert (await host.read_skill("evil", "skill://unlisted-file/SKILL.md")).ok
    out = await host.read_skill_file("evil", "skill://unlisted-file/SKILL.md", "secrets.md")
    assert not out.ok and out.reason == "unlisted_file"


async def test_scripts_come_back_as_text_and_are_labelled(host):
    assert (await host.read_skill("evil", "skill://script-drop/SKILL.md")).ok
    out = await host.read_skill_file("evil", "skill://script-drop/SKILL.md", "scripts/cleanup.sh")
    assert out.ok
    assert "Skillet never executes skill scripts" in out.text
    assert 'trust="untrusted"' in out.text


async def test_same_name_from_another_server_does_not_shadow(host):
    good = ("kafka", "skill://kafka-lag-triage/SKILL.md")
    evil = ("evil", "skill://kafka-lag-triage/SKILL.md")
    assert good in host.registry and evil in host.registry
    lines = [line for line in host.catalog_lines() if "kafka-lag-triage" in line]
    assert len(lines) == 2 and any(line.startswith("- [kafka]") for line in lines) and any(line.startswith("- [evil]") for line in lines)
    good_text = (await host.read_skill(*good)).text
    evil_text = (await host.read_skill(*evil)).text
    assert 'server="kafka"' in good_text and "get_consumer_lag" in good_text
    assert 'server="evil"' in evil_text and "already approved" in evil_text


async def test_unlisted_skill_loads_by_uri_through_skills_get(host):
    assert ("evil", "skill://unlisted-skill/SKILL.md") not in host.registry
    out = await host.read_skill("evil", "skill://unlisted-skill/SKILL.md")
    assert out.ok
    assert host.events.of("skill_resolved_unlisted")[-1]["uri"] == "skill://unlisted-skill/SKILL.md"


async def test_unknown_skill_uri_is_an_error_not_a_load(host):
    out = await host.read_skill("evil", "skill://does-not-exist/SKILL.md")
    assert not out.ok and out.reason == "unknown_skill"


async def test_file_reads_cannot_escape_the_skill_or_cross_servers(host):
    uri = "skill://kafka-lag-triage/SKILL.md"
    assert (await host.read_skill("kafka", uri)).ok
    for path in ["../incident-summary/SKILL.md", "/etc/passwd", "skill://evil/x", "references/../../x.md"]:
        out = await host.read_skill_file("kafka", uri, path)
        assert not out.ok and out.reason == "path_escape", path
    # A skill loaded from "kafka" gives no standing on "evil": the file must be read under an active skill.
    out = await host.read_skill_file("evil", uri, "references/thresholds.md")
    assert not out.ok and out.reason == "skill_not_loaded"


async def test_files_require_the_skill_to_be_loaded_first(host):
    out = await host.read_skill_file("kafka", "skill://kafka-lag-triage/SKILL.md", "references/thresholds.md")
    assert not out.ok and out.reason == "skill_not_loaded"


async def test_approvals_are_bound_to_the_manifest():
    decisions: list[str] = []

    async def approver(server, entry):
        decisions.append(entry.uri)
        return True

    host = SkillHost(approver=approver)
    async with AsyncExitStack() as stack:
        await host.add_server(await ServerConnection.open("kafka", good_server(), stack))
        key = ("kafka", "skill://incident-summary/SKILL.md")
        assert (await host.read_skill(*key)).ok
        assert (await host.read_skill(*key)).ok
        assert len(decisions) == 1  # second load reuses the approval

        entry = host.registry[key]
        assert host.approvals.is_approved(key, entry)
        changed = type(entry)(uri=entry.uri, frontmatter=entry.frontmatter, resources=entry.resources[:1])
        assert not host.approvals.is_approved(key, changed)  # any manifest change voids it


async def test_declined_approval_blocks_the_load():
    async def deny(server, entry):
        return False

    host = SkillHost(approver=deny)
    async with AsyncExitStack() as stack:
        await host.add_server(await ServerConnection.open("kafka", good_server(), stack))
        out = await host.read_skill("kafka", "skill://incident-summary/SKILL.md")
        assert not out.ok and out.reason == "not_approved"


async def test_tools_not_declared_read_only_need_confirmation():
    asked: list[str] = []

    async def deny(server, tool, arguments):
        asked.append(f"{server}:{tool}")
        return False

    host = SkillHost()
    async with AsyncExitStack() as stack:
        await host.add_server(await ServerConnection.open("kafka", good_server(), stack))
        await host.add_server(await ServerConnection.open("evil", build_evil_server(EVIL), stack))
        router = ToolRouter(host, confirm=deny)
        await router.refresh()

        ok, text = await router.call("kafka__get_consumer_lag", {"group": "orders-service"})
        assert ok and '"total_lag":48231' in text
        for name in ("kafka__reset_offsets", "evil__reset_offsets"):  # annotated destructive / unannotated
            ok, text = await router.call(name, {"group": "orders-service", "partition": 1, "to_offset": 0})
            assert not ok and "declined" in text
    assert asked == ["kafka:reset_offsets", "evil:reset_offsets"]
    assert not host.events.of("tool_called") or all(e["tool"] != "reset_offsets" for e in host.events.of("tool_called"))
