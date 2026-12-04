"""Directory-backed skill catalog: the provider the official SDK leaves to you.

Point it at a folder; every directory containing a SKILL.md becomes a skill. The
catalog computes each skill's complete manifest (every file, with SHA-256 digest
and byte size), checks the SEP-2640 rules, and refuses to serve anything that
breaks them.
"""

from __future__ import annotations

import logging
import mimetypes
from dataclasses import dataclass, field
from pathlib import Path

from skillet.frontmatter import FrontmatterError, split_frontmatter
from skillet.spec import (
    MAX_BYTES_PER_SKILL,
    MAX_RESOURCES_PER_SKILL,
    SKILL_FILE,
    EntryError,
    SkillEntry,
    SkillFile,
    parse_entry,
    sha256_digest,
    validate_name,
)

log = logging.getLogger("skillet.catalog")


@dataclass(frozen=True)
class CatalogFile:
    uri: str
    path: Path
    mime_type: str
    data: bytes


@dataclass
class SkillCatalog:
    root: Path
    scheme: str = "skill"
    entries: list[SkillEntry] = field(default_factory=list)
    files: dict[str, CatalogFile] = field(default_factory=dict)
    skipped: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_directory(cls, directory: str | Path, *, scheme: str = "skill") -> SkillCatalog:
        # The directory comes from operator configuration (CLI flag or env var), so it
        # is resolved and checked here, and every served file is confined to it below.
        root = Path(directory).expanduser().resolve(strict=True)
        if not root.is_dir():
            raise NotADirectoryError(f"skills directory is not a directory: {root}")
        catalog = cls(root=root, scheme=scheme)
        catalog._scan()
        return catalog

    def get(self, uri: str) -> SkillEntry | None:
        return next((e for e in self.entries if e.uri == uri), None)

    def _scan(self) -> None:
        # Sort by POSIX path string so the Python and Java servers list skills and files in the same order.
        for skill_md in sorted(self.root.rglob(SKILL_FILE), key=lambda p: p.relative_to(self.root).as_posix()):
            if self._is_hidden(skill_md) or skill_md.is_symlink():
                continue
            skill_dir = skill_md.parent
            skill_path = skill_dir.relative_to(self.root).as_posix()
            if skill_path == ".":
                self.skipped[str(skill_md)] = "SKILL.md at the catalog root has no skill directory"
                continue
            try:
                entry, files = self._build(skill_dir, skill_path)
            except (EntryError, FrontmatterError, UnicodeDecodeError) as exc:
                self.skipped[skill_path] = str(exc)
                log.warning("skipping skill %s: %s", skill_path, exc)
                continue
            self.entries.append(entry)
            for f in files:
                self.files.setdefault(f.uri, f)

    def _build(self, skill_dir: Path, skill_path: str) -> tuple[SkillEntry, list[CatalogFile]]:
        skill_md = skill_dir / SKILL_FILE
        frontmatter, _ = split_frontmatter(skill_md.read_bytes().decode("utf-8"))
        name = validate_name(frontmatter.get("name"))
        if name != skill_dir.name:
            raise EntryError("name_mismatch", f"directory {skill_dir.name!r} != frontmatter.name {name!r}")

        base = f"{self.scheme}://{skill_path}"
        files: list[CatalogFile] = []
        for path in sorted(skill_dir.rglob("*"), key=lambda p: p.relative_to(skill_dir).as_posix()):
            if path.is_dir() or self._is_hidden(path):
                continue
            if path.is_symlink():
                raise EntryError("symlink", f"{path} is a symlink; skills must be regular files")
            resolved = path.resolve(strict=True)
            if not resolved.is_relative_to(self.root):
                raise EntryError("path_escape", f"{path} resolves outside the catalog root")
            relative = path.relative_to(skill_dir).as_posix()
            mime_type = "text/markdown" if path.suffix == ".md" else (mimetypes.guess_type(path.name)[0] or "text/plain")
            files.append(CatalogFile(uri=f"{base}/{relative}", path=resolved, mime_type=mime_type, data=resolved.read_bytes()))

        if len(files) > MAX_RESOURCES_PER_SKILL:
            raise EntryError("too_many_resources", f"{len(files)} files exceeds {MAX_RESOURCES_PER_SKILL}")
        if sum(len(f.data) for f in files) > MAX_BYTES_PER_SKILL:
            raise EntryError("too_large", f"skill exceeds {MAX_BYTES_PER_SKILL} bytes")

        entry = SkillEntry(
            uri=f"{base}/{SKILL_FILE}",
            frontmatter=frontmatter,
            resources=tuple(SkillFile(uri=f.uri, digest=sha256_digest(f.data), size=len(f.data)) for f in files),
        )
        # Serve only what a conforming host would accept.
        parse_entry(entry.to_wire())
        return entry, files

    def _is_hidden(self, path: Path) -> bool:
        return any(part.startswith(".") for part in path.relative_to(self.root).parts)
