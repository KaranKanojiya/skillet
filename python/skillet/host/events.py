"""Structured telemetry for skill decisions. Records what happened and why, never content."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO


@dataclass
class EventLog:
    events: list[dict[str, Any]] = field(default_factory=list)
    sink: TextIO | None = None
    on_event: Callable[[dict[str, Any]], None] | None = None

    @classmethod
    def to_file(cls, path: str | Path) -> EventLog:
        return cls(sink=Path(path).expanduser().open("a", encoding="utf-8"))

    def emit(self, event: str, **fields: Any) -> None:
        record = {"ts": round(time.time(), 3), "event": event, **fields}
        self.events.append(record)
        if self.sink is not None:
            self.sink.write(json.dumps(record, sort_keys=True) + "\n")
            self.sink.flush()
        if self.on_event is not None:
            self.on_event(record)

    def of(self, event: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e["event"] == event]
