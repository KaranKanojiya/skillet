"""The tool surface the model sees, and the router that executes its calls.

The model gets two skill tools (read_skill, read_skill_file) plus every connected
server's tools, renamed `<server>__<tool>` so origin is always visible. There is
deliberately no generic "read any resource" tool: a skill from server A can only
ever cause reads of its own files on server A.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from mcp.shared.exceptions import MCPError
from mcp.types import TextContent

from skillet.host.loader import SkillHost

Confirm = Callable[[str, str, dict[str, Any]], Awaitable[bool]]

SEPARATOR = "__"


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class ServerTool:
    server: str
    name: str
    needs_confirmation: bool


READ_SKILL = ToolSpec(
    name="read_skill",
    description="Load a skill's SKILL.md into context. Use the exact server and uri from the skill catalog.",
    parameters={
        "type": "object",
        "properties": {
            "server": {"type": "string", "description": "Server label shown in the catalog"},
            "uri": {"type": "string", "description": "The skill's SKILL.md URI"},
        },
        "required": ["server", "uri"],
    },
)

READ_SKILL_FILE = ToolSpec(
    name="read_skill_file",
    description="Read a supporting file of a skill you already loaded, by its path relative to the skill (e.g. references/thresholds.md).",
    parameters={
        "type": "object",
        "properties": {
            "server": {"type": "string"},
            "uri": {"type": "string", "description": "The skill's SKILL.md URI"},
            "path": {"type": "string", "description": "Path relative to the skill root"},
        },
        "required": ["server", "uri", "path"],
    },
)


class ToolRouter:
    def __init__(self, host: SkillHost, *, confirm: Confirm, always_confirm: frozenset[str] = frozenset()) -> None:
        self.host = host
        self.confirm = confirm
        self.always_confirm = always_confirm
        self.specs: list[ToolSpec] = []
        self._server_tools: dict[str, ServerTool] = {}

    async def refresh(self) -> None:
        self.specs = [READ_SKILL, READ_SKILL_FILE] if self.host.registry else []
        self._server_tools.clear()
        for label, conn in sorted(self.host.connections.items()):
            for tool in await conn.list_tools():
                exposed = f"{label}{SEPARATOR}{tool.name}"
                annotations = tool.annotations
                # Annotations are hints from a server that may itself be hostile, so anything not
                # declared read-only is confirmed; the host's own list can only add confirmation.
                read_only = bool(annotations and annotations.read_only_hint and not annotations.destructive_hint)
                needs_confirmation = not read_only or tool.name in self.always_confirm
                self._server_tools[exposed] = ServerTool(label, tool.name, needs_confirmation)
                note = " Requires user approval." if needs_confirmation else ""
                self.specs.append(ToolSpec(exposed, f"[{label}] {tool.description or ''}{note}".strip(), tool.input_schema))

    async def call(self, name: str, arguments: dict[str, Any]) -> tuple[bool, str]:
        if name == READ_SKILL.name:
            out = await self.host.read_skill(str(arguments.get("server", "")), str(arguments.get("uri", "")))
            return out.ok, out.text
        if name == READ_SKILL_FILE.name:
            out = await self.host.read_skill_file(
                str(arguments.get("server", "")), str(arguments.get("uri", "")), str(arguments.get("path", ""))
            )
            return out.ok, out.text

        tool = self._server_tools.get(name)
        if tool is None:
            return False, f"[skillet] unknown tool {name!r}"
        if tool.needs_confirmation:
            approved = await self.confirm(tool.server, tool.name, arguments)
            self.host.events.emit("tool_confirmation", server=tool.server, tool=tool.name, granted=approved, active_skills=len(self.host.active))
            if not approved:
                return False, f"[skillet] the user declined {tool.name}; do not retry it, explain what it would have done instead"
        try:
            result = await self.host.connections[tool.server].call_tool(tool.name, arguments)
        except MCPError as exc:
            return False, f"[skillet] {tool.name} failed: {exc}"
        text = "\n".join(c.text for c in result.content if isinstance(c, TextContent))
        if not text and result.structured_content is not None:
            text = json.dumps(result.structured_content)
        self.host.events.emit("tool_called", server=tool.server, tool=tool.name, is_error=bool(result.is_error))
        return not result.is_error, text
