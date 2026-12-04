from __future__ import annotations

import copy

import pytest

from skillet.spec import EntryError, parse_entry, sha256_digest

D = sha256_digest(b"x")

VALID = {
    "uri": "skill://acme/billing/refunds/SKILL.md",
    "frontmatter": {"name": "refunds", "description": "Process refunds"},
    "resources": [
        {"uri": "skill://acme/billing/refunds/SKILL.md", "digest": D, "size": 1},
        {"uri": "skill://acme/billing/refunds/examples/email.md", "digest": D, "size": 1},
    ],
}


def mutate(**changes):
    entry = copy.deepcopy(VALID)
    for path, value in changes.items():
        target = entry
        *parents, leaf = path.split(".")
        for p in parents:
            target = target[int(p)] if p.isdigit() else target[p]
        if value is ...:
            del target[leaf]
        else:
            target[leaf] = value
    return entry


def test_valid_entry_with_prefix_parses():
    entry = parse_entry(VALID)
    assert entry.name == "refunds"
    assert entry.root == "skill://acme/billing/refunds"
    assert entry.relative_paths() == ["SKILL.md", "examples/email.md"]


def test_dynamic_entry_parses():
    entry = parse_entry(mutate(resources="dynamic"))
    assert entry.is_dynamic and entry.manifest() == frozenset()


@pytest.mark.parametrize(
    ("entry", "reason"),
    [
        (mutate(uri="skill://acme/billing/refunds/README.md"), "not_skill_md"),
        (mutate(uri="refunds/SKILL.md"), "bad_uri"),
        (mutate(**{"frontmatter.name": "Refunds"}), "bad_name"),
        (mutate(**{"frontmatter.name": "re--funds"}), "bad_name"),
        (mutate(**{"frontmatter.name": "x" * 65}), "bad_name"),
        (mutate(**{"frontmatter.description": ""}), "bad_description"),
        (mutate(**{"frontmatter.name": "returns"}), "name_mismatch"),
        (mutate(resources=...), "missing_resources"),
        (mutate(resources={"files": []}), "bad_resources"),
        (mutate(**{"resources.1.uri": "skill://acme/billing/refunds/../../secrets.md"}), "path_escape"),
        (mutate(**{"resources.1.uri": "skill://acme/billing/refunds/%2e%2e/secrets.md"}), "path_escape"),
        (mutate(**{"resources.1.uri": "skill://acme/billing/refunds/a\\..\\b.md"}), "path_escape"),
        (mutate(**{"resources.1.uri": "skill://acme/billing/other/x.md"}), "path_escape"),
        (mutate(**{"resources.1.digest": "sha256:ABC"}), "bad_digest"),
        (mutate(**{"resources.1.digest": "md5:" + "0" * 32}), "bad_digest"),
        (mutate(**{"resources.1.size": True}), "bad_size"),
        (mutate(**{"resources.1.size": -1}), "bad_size"),
        (mutate(**{"resources.1.uri": "skill://acme/billing/refunds/SKILL.md"}), "duplicate_resource"),
        (mutate(**{"resources.0.uri": "skill://acme/billing/refunds/other.md"}), "missing_skill_md_resource"),
    ],
)
def test_invalid_entries_are_rejected_with_a_reason(entry, reason):
    with pytest.raises(EntryError) as exc:
        parse_entry(entry)
    assert exc.value.reason == reason


def test_limits_are_counted_from_the_manifest_alone():
    many = [{"uri": "skill://acme/billing/refunds/SKILL.md", "digest": D, "size": 1}]
    many += [{"uri": f"skill://acme/billing/refunds/f{i}.md", "digest": D, "size": 1} for i in range(512)]
    with pytest.raises(EntryError, match="too_many_resources"):
        parse_entry(mutate(resources=many))
    with pytest.raises(EntryError, match="too_large"):
        parse_entry(mutate(**{"resources.1.size": 16 * 1024 * 1024}))
