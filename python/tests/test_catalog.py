from __future__ import annotations

import hashlib

from helpers import SKILLS

from skillet.catalog import SkillCatalog


def write_skill(root, folder, name, body="Do the thing.\n", extra=None):
    d = root / folder
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Test skill {name}\n---\n{body}", encoding="utf-8")
    for rel, text in (extra or {}).items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(text, encoding="utf-8")
    return d


def test_sample_catalog_has_complete_manifests():
    catalog = SkillCatalog.from_directory(SKILLS)
    assert [e.name for e in catalog.entries] == ["incident-summary", "kafka-lag-triage"]
    triage = catalog.get("skill://kafka-lag-triage/SKILL.md")
    assert triage.relative_paths() == ["SKILL.md", "references/thresholds.md", "scripts/lag-report.sh"]
    for f in triage.resources:
        data = (SKILLS / "kafka-lag-triage" / f.uri.split("kafka-lag-triage/", 1)[1]).read_bytes()
        assert f.digest == "sha256:" + hashlib.sha256(data).hexdigest()
        assert f.size == len(data)
    assert triage.frontmatter["metadata"] == {"owner": "platform-streaming", "version": "1.2.0"}


def test_hidden_files_are_never_served(tmp_path):
    d = write_skill(tmp_path, "tidy", "tidy")
    (d / ".DS_Store").write_bytes(b"\x00\x01")
    (d / ".git").mkdir()
    (d / ".git" / "config").write_text("secret", encoding="utf-8")
    entry = SkillCatalog.from_directory(tmp_path).entries[0]
    assert entry.relative_paths() == ["SKILL.md"]


def test_folder_must_match_frontmatter_name(tmp_path):
    write_skill(tmp_path, "folder-a", "name-b")
    catalog = SkillCatalog.from_directory(tmp_path)
    assert catalog.entries == []
    assert "name_mismatch" in catalog.skipped["folder-a"]


def test_symlinks_are_refused(tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("private", encoding="utf-8")
    d = write_skill(tmp_path / "cat", "linky", "linky")
    (d / "notes.md").symlink_to(outside)
    catalog = SkillCatalog.from_directory(tmp_path / "cat")
    assert catalog.entries == []
    assert "symlink" in catalog.skipped["linky"]


def test_nested_skill_files_appear_in_both_manifests(tmp_path):
    parent = write_skill(tmp_path, "parent", "parent")
    write_skill(parent, "child", "child")
    catalog = SkillCatalog.from_directory(tmp_path)
    by_name = {e.name: e for e in catalog.entries}
    assert by_name["child"].uri == "skill://parent/child/SKILL.md"
    assert "child/SKILL.md" in by_name["parent"].relative_paths()


def test_invalid_frontmatter_is_skipped_not_served(tmp_path):
    d = tmp_path / "broken"
    d.mkdir()
    (d / "SKILL.md").write_text("no frontmatter here\n", encoding="utf-8")
    catalog = SkillCatalog.from_directory(tmp_path)
    assert catalog.entries == [] and "broken" in catalog.skipped
