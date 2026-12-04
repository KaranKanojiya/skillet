"""SEP-2640 constants and skill-entry validation, shared by the server and the host.

The server runs every entry it builds through `parse_entry` before serving it, and
the host runs every entry it receives through the same function before trusting it,
so both sides enforce one definition of "valid".
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import re
from dataclasses import dataclass
from typing import Any, Literal

EXTENSION_ID = "io.modelcontextprotocol/skills"

MAX_RESOURCES_PER_SKILL = 512
MAX_BYTES_PER_SKILL = 16 * 1024 * 1024

MAX_NAME_LENGTH = 64
MAX_DESCRIPTION_LENGTH = 1024

SKILL_FILE = "SKILL.md"

_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SCHEME_RE = re.compile(r"^([a-z][a-z0-9+.-]*)://(.+)$")
_ENCODED_SEPARATORS = ("%2e", "%2f", "%5c", "%00")


def sha256_digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def jsonable(value: Any) -> Any:
    """Render parsed YAML the way it travels as JSON, so frontmatter compares field by field."""
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [jsonable(v) for v in value]
    if isinstance(value, _dt.datetime | _dt.date):
        return value.isoformat()
    return value


class EntryError(ValueError):
    """A skill entry that breaks SEP-2640. `reason` is a stable code for logs and tests."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class SkillFile:
    uri: str
    digest: str
    size: int


@dataclass(frozen=True)
class SkillEntry:
    uri: str
    frontmatter: dict[str, Any]
    resources: tuple[SkillFile, ...] | Literal["dynamic"]

    @property
    def name(self) -> str:
        return str(self.frontmatter["name"])

    @property
    def description(self) -> str:
        return str(self.frontmatter["description"])

    @property
    def root(self) -> str:
        return self.uri[: -len("/" + SKILL_FILE)]

    @property
    def is_dynamic(self) -> bool:
        return self.resources == "dynamic"

    def file(self, uri: str) -> SkillFile | None:
        if self.resources == "dynamic":
            return None
        return next((f for f in self.resources if f.uri == uri), None)

    def relative_paths(self) -> list[str]:
        if self.resources == "dynamic":
            return []
        prefix = self.root + "/"
        return [f.uri[len(prefix) :] for f in self.resources]

    def manifest(self) -> frozenset[tuple[str, str]]:
        """The (uri, digest) set a content-bound approval binds to."""
        if self.resources == "dynamic":
            return frozenset()
        return frozenset((f.uri, f.digest) for f in self.resources)

    def to_wire(self) -> dict[str, Any]:
        resources: Any = (
            "dynamic"
            if self.resources == "dynamic"
            else [{"uri": f.uri, "digest": f.digest, "size": f.size} for f in self.resources]
        )
        return {"uri": self.uri, "frontmatter": self.frontmatter, "resources": resources}


def _check_segments(path: str, *, what: str) -> list[str]:
    lowered = path.lower()
    if any(token in lowered for token in _ENCODED_SEPARATORS):
        raise EntryError("path_escape", f"{what} contains an encoded dot, slash or null: {path!r}")
    if "\\" in path or "?" in path or "#" in path or any(ord(c) < 0x20 for c in path):
        raise EntryError("path_escape", f"{what} contains a forbidden character: {path!r}")
    segments = path.split("/")
    for segment in segments:
        if segment in ("", ".", ".."):
            raise EntryError("path_escape", f"{what} has an empty, '.' or '..' segment: {path!r}")
    return segments


def split_skill_uri(uri: str) -> tuple[str, str]:
    """Return (scheme, skill_path) for a SKILL.md URI, or raise EntryError."""
    match = _SCHEME_RE.match(uri)
    if not match:
        raise EntryError("bad_uri", f"not an absolute URI: {uri!r}")
    scheme, rest = match.group(1), match.group(2)
    if not rest.endswith("/" + SKILL_FILE):
        raise EntryError("not_skill_md", f"skill URI must end with /{SKILL_FILE}: {uri!r}")
    skill_path = rest[: -len("/" + SKILL_FILE)]
    _check_segments(skill_path, what="skill path")
    return scheme, skill_path


def validate_name(name: Any) -> str:
    if not isinstance(name, str) or not name:
        raise EntryError("bad_name", "frontmatter.name must be a non-empty string")
    if len(name) > MAX_NAME_LENGTH or not _NAME_RE.match(name):
        raise EntryError(
            "bad_name",
            f"{name!r} must be 1-{MAX_NAME_LENGTH} lowercase letters, digits and single hyphens",
        )
    return name


def parse_entry(
    raw: Any,
    *,
    max_resources: int = MAX_RESOURCES_PER_SKILL,
    max_bytes: int = MAX_BYTES_PER_SKILL,
) -> SkillEntry:
    """Validate one wire-format skill entry against SEP-2640 and return it typed.

    Raises EntryError on the first rule broken. Nothing about the entry is trusted
    until this returns.
    """
    if not isinstance(raw, dict):
        raise EntryError("not_an_object", "skill entry must be a JSON object")

    uri = raw.get("uri")
    if not isinstance(uri, str):
        raise EntryError("bad_uri", "entry.uri must be a string")
    _, skill_path = split_skill_uri(uri)

    frontmatter = raw.get("frontmatter")
    if not isinstance(frontmatter, dict):
        raise EntryError("bad_frontmatter", "entry.frontmatter must be an object")
    name = validate_name(frontmatter.get("name"))
    description = frontmatter.get("description")
    if not isinstance(description, str) or not description.strip():
        raise EntryError("bad_description", "frontmatter.description must be a non-empty string")
    if len(description) > MAX_DESCRIPTION_LENGTH:
        raise EntryError("bad_description", f"description is longer than {MAX_DESCRIPTION_LENGTH} characters")

    final_segment = skill_path.rsplit("/", 1)[-1]
    if final_segment != name:
        raise EntryError(
            "name_mismatch",
            f"last path segment {final_segment!r} does not equal frontmatter.name {name!r}",
        )

    if "resources" not in raw:
        raise EntryError("missing_resources", "entry has no resources manifest")
    resources_raw = raw["resources"]
    if resources_raw == "dynamic":
        return SkillEntry(uri=uri, frontmatter=frontmatter, resources="dynamic")
    if not isinstance(resources_raw, list):
        raise EntryError("bad_resources", "resources must be an array or the string 'dynamic'")
    if len(resources_raw) > max_resources:
        raise EntryError("too_many_resources", f"{len(resources_raw)} files exceeds the limit of {max_resources}")

    root = uri[: -len("/" + SKILL_FILE)]
    files: list[SkillFile] = []
    seen: set[str] = set()
    total = 0
    for item in resources_raw:
        if not isinstance(item, dict):
            raise EntryError("bad_resource", "each resource must be an object")
        file_uri, digest, size = item.get("uri"), item.get("digest"), item.get("size")
        if not isinstance(file_uri, str):
            raise EntryError("bad_resource", "resource.uri must be a string")
        if not file_uri.startswith(root + "/"):
            raise EntryError("path_escape", f"{file_uri!r} is outside the skill root {root!r}")
        _check_segments(file_uri[len(root) + 1 :], what="resource path")
        if not isinstance(digest, str) or not _DIGEST_RE.match(digest):
            raise EntryError("bad_digest", f"{file_uri!r} digest must be sha256:<64 lowercase hex>")
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise EntryError("bad_size", f"{file_uri!r} size must be a non-negative integer")
        if file_uri in seen:
            raise EntryError("duplicate_resource", f"{file_uri!r} is listed twice")
        seen.add(file_uri)
        total += size
        files.append(SkillFile(uri=file_uri, digest=digest, size=size))

    if uri not in seen:
        raise EntryError("missing_skill_md_resource", f"manifest does not list {uri!r}")
    if total > max_bytes:
        raise EntryError("too_large", f"{total} bytes exceeds the limit of {max_bytes}")

    return SkillEntry(uri=uri, frontmatter=frontmatter, resources=tuple(files))
