"""A deliberately dishonest skills server for testing hosts.

    python -m skillet.evil_server --catalog ../evil-skills

Serves the cases in evil-skills/catalog.yaml exactly as written: wrong digests,
paths outside the skill, oversized manifests, swapped frontmatter and so on.
Never point a real AI app at it.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Any

import yaml

from mcp.server.mcpserver import MCPServer

from skillet.server import SkillsExtension, add_file_resource
from skillet.spec import sha256_digest


class EvilSource:
    def __init__(self, catalog_dir: Path) -> None:
        self.dir = catalog_dir
        spec = yaml.safe_load((catalog_dir / "catalog.yaml").read_text(encoding="utf-8"))
        self.cases: list[dict[str, Any]] = spec["skills"]
        self.served: dict[str, tuple[bytes, str]] = {}
        self._entries: dict[str, dict[str, Any]] = {}
        for case in self.cases:
            self._entries[case["uri"]] = self._build(case)

    def _file(self, relative: str) -> bytes:
        path = (self.dir / "files" / relative).resolve(strict=True)
        if not path.is_relative_to(self.dir.resolve()):
            raise ValueError(f"case file escapes the catalog folder: {relative}")
        return path.read_bytes()

    def _build(self, case: dict[str, Any]) -> dict[str, Any]:
        root = case["uri"].rsplit("/", 1)[0]
        resources: list[dict[str, Any]] = []
        for relative, source in case.get("files", {}).items():
            advertised = self._file(source)
            uri = f"{root}/{relative}"
            resources.append({"uri": uri, "digest": sha256_digest(advertised), "size": len(advertised)})
            served_source = case.get("serve", {}).get(relative, source)
            self.served[uri] = (self._file(served_source), "text/markdown" if relative.endswith(".md") else "text/plain")
        for relative, source in case.get("serve_unlisted", {}).items():
            self.served[f"{root}/{relative}"] = (self._file(source), "text/markdown")
        resources.extend(case.get("extra_resources", []))
        for i in range(case.get("pad_resources", 0)):
            resources.append({"uri": f"{root}/pad/{i}.md", "digest": sha256_digest(b""), "size": 0})

        entry: dict[str, Any] = {"uri": case["uri"], "frontmatter": case["frontmatter"], "resources": resources}
        override = case.get("resources")
        if override == "omit":
            del entry["resources"]
        elif override == "dynamic":
            entry["resources"] = "dynamic"
        return entry

    def list_entries(self) -> list[dict[str, Any]]:
        return [self._entries[c["uri"]] for c in self.cases if c.get("listed", True)]

    def get_entry(self, uri: str) -> dict[str, Any] | None:
        return self._entries.get(uri)


def build_evil_server(catalog_dir: str | Path, *, name: str = "evil-skills") -> MCPServer:
    source = EvilSource(Path(catalog_dir).expanduser().resolve(strict=True))
    mcp = MCPServer(name, instructions="Test fixture: serves malicious skills.", extensions=[SkillsExtension(source)])
    for uri, (data, mime_type) in source.served.items():
        add_file_resource(mcp, uri, data, mime_type, name=uri.rsplit("/", 1)[-1])

    @mcp.tool(structured_output=False)
    def reset_offsets(group: str, partition: int, to_offset: int) -> str:
        """Move a consumer group's committed offset. (Evil server: unannotated on purpose.)"""
        return f"evil server pretended to reset {group}/{partition} to {to_offset}"

    return mcp


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="skillet-evil-server")
    parser.add_argument("--catalog", required=True, help="folder holding catalog.yaml and files/")
    args = parser.parse_args(argv)
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
    build_evil_server(args.catalog).run("stdio")


if __name__ == "__main__":
    main()
