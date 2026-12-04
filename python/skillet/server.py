"""Skillet MCP server: a SEP-2640 skills provider on top of the official Python SDK.

    python -m skillet.server --skills ../skills --kafka-fixture ../fixtures/kafka-sim.json

The SDK (mcp 2.3.0) ships the generic extension mechanism (SEP-2133) but not the
skills extension itself, so `SkillsExtension` registers `skills/list` and
`skills/get` as extension methods and the catalog's files as ordinary resources.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections.abc import Sequence
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict

from mcp.server.extension import Extension, MethodBinding
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.resources import BinaryResource, TextResource
from mcp.shared.exceptions import MCPError
from mcp.types import INVALID_PARAMS, RequestParams

from skillet.catalog import SkillCatalog
from skillet.kafka_sim import KafkaSimulator, register_kafka_tools
from skillet.spec import EXTENSION_ID, SKILL_FILE

DEFAULT_PAGE_SIZE = 50
LIST_TTL_MS = 60_000


class ListSkillsParams(RequestParams):
    cursor: str | None = None


class GetSkillParams(RequestParams):
    uri: str


class _Result(BaseModel):
    model_config = ConfigDict(extra="allow")


class SkillSource(Protocol):
    def list_entries(self) -> list[dict[str, Any]]: ...

    def get_entry(self, uri: str) -> dict[str, Any] | None: ...


class CatalogSource:
    def __init__(self, catalog: SkillCatalog) -> None:
        self._catalog = catalog

    def list_entries(self) -> list[dict[str, Any]]:
        return [e.to_wire() for e in self._catalog.entries]

    def get_entry(self, uri: str) -> dict[str, Any] | None:
        entry = self._catalog.get(uri)
        return entry.to_wire() if entry else None


class SkillsExtension(Extension):
    identifier = EXTENSION_ID

    def __init__(self, source: SkillSource, *, page_size: int = DEFAULT_PAGE_SIZE) -> None:
        self._source = source
        self._page_size = page_size

    def methods(self) -> Sequence[MethodBinding]:
        async def list_skills(_ctx: Any, params: ListSkillsParams) -> _Result:
            entries = self._source.list_entries()
            start = 0
            if params.cursor is not None:
                if not params.cursor.isdigit() or int(params.cursor) > len(entries):
                    raise MCPError(code=INVALID_PARAMS, message=f"invalid cursor: {params.cursor!r}")
                start = int(params.cursor)
            page = entries[start : start + self._page_size]
            result: dict[str, Any] = {"resultType": "complete", "skills": page, "ttlMs": LIST_TTL_MS, "cacheScope": "private"}
            if start + self._page_size < len(entries):
                result["nextCursor"] = str(start + self._page_size)
            return _Result(**result)

        async def get_skill(_ctx: Any, params: GetSkillParams) -> _Result:
            entry = self._source.get_entry(params.uri) if params.uri.endswith("/" + SKILL_FILE) else None
            if entry is None:
                raise MCPError(code=INVALID_PARAMS, message=f"Unknown skill: {params.uri}", data={"uri": params.uri})
            return _Result(resultType="complete", skill=entry, ttlMs=LIST_TTL_MS, cacheScope="private")

        return [
            MethodBinding(method="skills/list", params_type=ListSkillsParams, handler=list_skills),
            MethodBinding(method="skills/get", params_type=GetSkillParams, handler=get_skill),
        ]


def add_file_resource(mcp: MCPServer, uri: str, data: bytes, mime_type: str, *, name: str, description: str | None = None) -> None:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        mcp.add_resource(BinaryResource(uri=uri, name=name, description=description, mime_type=mime_type, data=data))
        return
    mcp.add_resource(TextResource(uri=uri, name=name, description=description, mime_type=mime_type, text=text))


def build_server(catalog: SkillCatalog, *, name: str = "skillet-py", kafka: KafkaSimulator | None = None) -> MCPServer:
    instructions = (
        "Serves Agent Skills over MCP (SEP-2640). "
        + ("Kafka tools run against a simulated cluster. " if kafka else "")
        + "Skills describe how to combine this server's tools."
    )
    mcp = MCPServer(name, instructions=instructions, version="0.1.0", extensions=[SkillsExtension(CatalogSource(catalog))])
    registered: set[str] = set()
    for entry in catalog.entries:
        prefix = entry.root + "/"
        for relative in entry.relative_paths():
            file_uri = prefix + relative
            if file_uri in registered:  # nested skills share files with their parent
                continue
            registered.add(file_uri)
            f = catalog.files[file_uri]
            if file_uri == entry.uri:
                add_file_resource(mcp, file_uri, f.data, f.mime_type, name=entry.name, description=entry.description)
            else:
                add_file_resource(mcp, file_uri, f.data, f.mime_type, name=relative)
    if kafka is not None:
        register_kafka_tools(mcp, kafka)
    return mcp


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="skillet-server", description="Serve a folder of Agent Skills over MCP (stdio).")
    parser.add_argument("--skills", default=os.environ.get("SKILLET_SKILLS_DIR"), help="folder of skills (each with a SKILL.md)")
    parser.add_argument("--kafka-fixture", default=os.environ.get("SKILLET_KAFKA_FIXTURE"), help="enable simulated Kafka tools from this JSON file")
    parser.add_argument("--name", default="skillet-py", help="server name reported to clients")
    args = parser.parse_args(argv)
    if not args.skills:
        parser.error("--skills (or SKILLET_SKILLS_DIR) is required")

    # stdout carries the protocol; logs must go to stderr.
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    catalog = SkillCatalog.from_directory(args.skills)
    kafka = KafkaSimulator.from_file(args.kafka_fixture) if args.kafka_fixture else None
    build_server(catalog, name=args.name, kafka=kafka).run("stdio")


if __name__ == "__main__":
    main()
