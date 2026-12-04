"""A deterministic, simulated Kafka cluster exposed as MCP tools.

The data lives in fixtures/kafka-sim.json and is shared with the Java server, so
both servers return identical tool results (checked by the conformance suite).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations


def _dump(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


class KafkaSimulator:
    def __init__(self, data: dict[str, Any]) -> None:
        self._groups: dict[str, Any] = data["groups"]
        self._messages: dict[str, Any] = data.get("messages", {})

    @classmethod
    def from_file(cls, fixture: str | Path) -> KafkaSimulator:
        path = Path(fixture).expanduser().resolve(strict=True)
        return cls(json.loads(path.read_text(encoding="utf-8")))

    def list_consumer_groups(self) -> dict[str, Any]:
        return {"groups": [{"group": name, "topic": g["topic"]} for name, g in sorted(self._groups.items())]}

    def get_consumer_lag(self, group: str) -> dict[str, Any]:
        g = self._groups.get(group)
        if g is None:
            raise ToolError(f"Unknown consumer group: {group}")
        return {
            "group": group,
            "topic": g["topic"],
            "consumers": g["consumers"],
            "avg_processing_ms": g["avg_processing_ms"],
            "produce_rate_per_s": g["produce_rate_per_s"],
            "consume_rate_per_s": g["consume_rate_per_s"],
            "total_lag": sum(p["lag"] for p in g["partitions"]),
            "partitions": g["partitions"],
        }

    def peek_messages(self, topic: str, partition: int, limit: int = 3) -> dict[str, Any]:
        if limit < 1 or limit > 20:
            raise ToolError("limit must be between 1 and 20")
        records = self._messages.get(f"{topic}/{partition}")
        if records is None:
            raise ToolError(f"No messages for {topic} partition {partition}")
        return {"topic": topic, "partition": partition, "messages": records[:limit]}

    def reset_offsets(self, group: str, partition: int, to_offset: int) -> dict[str, Any]:
        if group not in self._groups:
            raise ToolError(f"Unknown consumer group: {group}")
        return {"group": group, "partition": partition, "to_offset": to_offset, "status": "simulated: no data was changed"}


def register_kafka_tools(mcp: MCPServer, sim: KafkaSimulator) -> None:
    @mcp.tool(structured_output=False, annotations=ToolAnnotations(readOnlyHint=True))
    def list_consumer_groups() -> str:
        """List consumer groups and the topic each one reads."""
        return _dump(sim.list_consumer_groups())

    @mcp.tool(structured_output=False, annotations=ToolAnnotations(readOnlyHint=True))
    def get_consumer_lag(group: str) -> str:
        """Per-partition lag, trend, consumer count and rates for one consumer group."""
        return _dump(sim.get_consumer_lag(group))

    @mcp.tool(structured_output=False, annotations=ToolAnnotations(readOnlyHint=True))
    def peek_messages(topic: str, partition: int, limit: int = 3) -> str:
        """Read the records at the head of a partition without consuming them."""
        return _dump(sim.peek_messages(topic, partition, limit))

    @mcp.tool(structured_output=False, annotations=ToolAnnotations(destructiveHint=True))
    def reset_offsets(group: str, partition: int, to_offset: int) -> str:
        """Move a consumer group's committed offset. Skipped messages are lost."""
        return _dump(sim.reset_offsets(group, partition, to_offset))
