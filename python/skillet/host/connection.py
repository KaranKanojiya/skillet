"""One MCP connection, named by a host-assigned label.

SEP-2640 requires hosts to identify servers by their own label, never by the
server's self-reported `serverInfo.name`, so every skill, approval and read is
keyed on this label.
"""

from __future__ import annotations

import base64
from contextlib import AsyncExitStack
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from mcp import Client, StdioServerParameters
from mcp.types import BlobResourceContents, CallToolResult, Request, RequestParams, TextResourceContents, Tool

from skillet.spec import EXTENSION_ID

MAX_LIST_PAGES = 100


class _ListSkillsParams(RequestParams):
    cursor: str | None = None


class _GetSkillParams(RequestParams):
    uri: str


class _ListSkillsRequest(Request[_ListSkillsParams, Literal["skills/list"]]):
    method: Literal["skills/list"] = "skills/list"
    params: _ListSkillsParams


class _GetSkillRequest(Request[_GetSkillParams, Literal["skills/get"]]):
    method: Literal["skills/get"] = "skills/get"
    params: _GetSkillParams


class _AnyResult(BaseModel):
    model_config = ConfigDict(extra="allow")


class ReadError(Exception):
    pass


class ServerConnection:
    def __init__(self, label: str, client: Client) -> None:
        self.label = label
        self._client = client

    @classmethod
    async def open(cls, label: str, server: StdioServerParameters | Any, stack: AsyncExitStack) -> ServerConnection:
        client = await stack.enter_async_context(Client(server))
        return cls(label, client)

    @property
    def supports_skills(self) -> bool:
        extensions = self._client.server_capabilities.extensions or {}
        return EXTENSION_ID in extensions and self._client.server_capabilities.resources is not None

    @property
    def protocol_version(self) -> str:
        return self._client.protocol_version

    async def list_skills(self) -> list[Any]:
        """All pages of skills/list, raw. Entries are validated by the caller."""
        entries: list[Any] = []
        cursor: str | None = None
        for _ in range(MAX_LIST_PAGES):
            result = await self._client.session.send_request(_ListSkillsRequest(params=_ListSkillsParams(cursor=cursor)), _AnyResult)
            data = result.model_dump()
            page = data.get("skills")
            entries.extend(page if isinstance(page, list) else [page])
            cursor = data.get("nextCursor")
            if not cursor:
                return entries
        raise ReadError(f"{self.label}: skills/list returned more than {MAX_LIST_PAGES} pages")

    async def get_skill(self, uri: str) -> Any:
        result = await self._client.session.send_request(_GetSkillRequest(params=_GetSkillParams(uri=uri)), _AnyResult)
        return result.model_dump().get("skill")

    async def read_bytes(self, uri: str) -> bytes:
        """resources/read, returning the raw bytes the digest covers."""
        result = await self._client.read_resource(uri, cache_mode="refresh")
        if len(result.contents) != 1:
            raise ReadError(f"expected exactly one content item for {uri}, got {len(result.contents)}")
        content = result.contents[0]
        if content.uri != uri:
            raise ReadError(f"server answered {content.uri!r} for a read of {uri!r}")
        if isinstance(content, TextResourceContents):
            return content.text.encode("utf-8")
        if isinstance(content, BlobResourceContents):
            return base64.b64decode(content.blob, validate=True)
        raise ReadError(f"unsupported content type for {uri}")

    async def list_tools(self) -> list[Tool]:
        tools: list[Tool] = []
        cursor: str | None = None
        for _ in range(MAX_LIST_PAGES):
            page = await self._client.list_tools(cursor=cursor)
            tools.extend(page.tools)
            cursor = page.next_cursor
            if not cursor:
                break
        return tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> CallToolResult:
        return await self._client.call_tool(name, arguments)
