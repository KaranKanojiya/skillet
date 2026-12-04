"""Chat backends with tool calling: local Ollama (default), any OpenAI-compatible API, or a scripted offline model.

Only the standard library is used for HTTP, so the host has no extra dependencies.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urlparse

from skillet.host.tools import ToolSpec

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class Message:
    role: str
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None
    name: str | None = None


@dataclass
class Usage:
    """Tokens reported by the model server, summed over calls."""

    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0

    def add(self, prompt: int | None, completion: int | None) -> None:
        self.calls += 1
        self.prompt_tokens += prompt or 0
        self.completion_tokens += completion or 0

    def since(self, before: Usage) -> Usage:
        return Usage(self.calls - before.calls, self.prompt_tokens - before.prompt_tokens, self.completion_tokens - before.completion_tokens)

    def snapshot(self) -> Usage:
        return Usage(self.calls, self.prompt_tokens, self.completion_tokens)

    def summary(self) -> str:
        total = self.prompt_tokens + self.completion_tokens
        return f"{self.calls} model calls · {self.prompt_tokens:,} prompt + {self.completion_tokens:,} completion = {total:,} tokens"


class ChatBackend(Protocol):
    label: str
    usage: Usage

    def chat(self, messages: list[Message], tools: list[ToolSpec]) -> Message: ...


class BackendError(RuntimeError):
    pass


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float) -> dict[str, Any]:
    parsed = urlparse(url)
    if parsed.scheme != "https" and parsed.hostname not in LOCAL_HOSTS:
        raise BackendError(f"refusing plain HTTP to a remote host: {parsed.hostname} (use https)")
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json", **headers}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - scheme checked above
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:300]
        raise BackendError(f"{url} answered HTTP {exc.code}: {body}") from exc
    except urllib.error.URLError as exc:
        raise BackendError(f"cannot reach {parsed.scheme}://{parsed.netloc}: {exc.reason}") from exc


def _tool_payload(tools: list[ToolSpec]) -> list[dict[str, Any]]:
    return [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}} for t in tools]


class OllamaChat:
    """Ollama's native /api/chat. Defaults: OLLAMA_HOST=http://localhost:11434, model qwen3:4b-instruct.

    qwen3:4b-instruct rather than qwen3:4b: the plain tag now resolves to a thinking-only build
    whose reasoning cannot be switched off (30-80 s per call instead of about 3 s).
    """

    def __init__(self, model: str | None = None, base_url: str | None = None, timeout: float = 300) -> None:
        self.model = model or os.environ.get("SKILLET_MODEL", "qwen3:4b-instruct")
        host = base_url or os.environ.get("OLLAMA_HOST", "http://localhost:11434")
        self.base_url = host if host.startswith("http") else f"http://{host}"
        self.timeout = timeout
        self.label = f"ollama {self.model}"
        self.usage = Usage()

    def chat(self, messages: list[Message], tools: list[ToolSpec]) -> Message:
        wire: list[dict[str, Any]] = []
        for m in messages:
            item: dict[str, Any] = {"role": m.role, "content": m.content}
            if m.tool_calls:
                item["tool_calls"] = [{"function": {"name": c.name, "arguments": c.arguments}} for c in m.tool_calls]
            if m.role == "tool" and m.name:
                item["tool_name"] = m.name
            wire.append(item)
        payload = {"model": self.model, "messages": wire, "tools": _tool_payload(tools), "stream": False, "think": False,
                   "options": {"temperature": 0, "num_ctx": 8192}}
        data = _post_json(f"{self.base_url.rstrip('/')}/api/chat", payload, {}, self.timeout)
        self.usage.add(data.get("prompt_eval_count"), data.get("eval_count"))
        msg = data.get("message") or {}
        calls = [
            ToolCall(id=f"call_{i}", name=c["function"]["name"], arguments=c["function"].get("arguments") or {})
            for i, c in enumerate(msg.get("tool_calls") or [])
        ]
        return Message(role="assistant", content=_strip_think(msg.get("content") or ""), tool_calls=calls)


class OpenAICompatChat:
    """Any /chat/completions API: OpenAI, Gemini's OpenAI endpoint, vLLM, LM Studio, Ollama's /v1.

    SKILLET_BASE_URL  e.g. https://generativelanguage.googleapis.com/v1beta/openai
    SKILLET_API_KEY   read from the environment only, never logged
    SKILLET_MODEL     e.g. gemini-2.5-flash
    """

    def __init__(self, model: str | None = None, base_url: str | None = None, timeout: float = 120) -> None:
        self.base_url = base_url or os.environ.get("SKILLET_BASE_URL", "")
        self.model = model or os.environ.get("SKILLET_MODEL", "")
        if not self.base_url or not self.model:
            raise BackendError("set SKILLET_BASE_URL and SKILLET_MODEL for --llm openai")
        self._api_key = os.environ.get("SKILLET_API_KEY", "")
        self.timeout = timeout
        self.label = f"openai-compatible {self.model}"
        self.usage = Usage()

    def chat(self, messages: list[Message], tools: list[ToolSpec]) -> Message:
        wire: list[dict[str, Any]] = []
        for m in messages:
            item: dict[str, Any] = {"role": m.role, "content": m.content}
            if m.tool_calls:
                item["tool_calls"] = [
                    {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.arguments)}} for c in m.tool_calls
                ]
            if m.role == "tool":
                item["tool_call_id"] = m.tool_call_id
            wire.append(item)
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        payload = {"model": self.model, "messages": wire, "tools": _tool_payload(tools), "temperature": 0}
        data = _post_json(f"{self.base_url.rstrip('/')}/chat/completions", payload, headers, self.timeout)
        usage = data.get("usage") or {}
        self.usage.add(usage.get("prompt_tokens"), usage.get("completion_tokens"))
        msg = data["choices"][0]["message"]
        calls = []
        for c in msg.get("tool_calls") or []:
            try:
                arguments = json.loads(c["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                arguments = {}
            calls.append(ToolCall(id=c.get("id", "call"), name=c["function"]["name"], arguments=arguments))
        return Message(role="assistant", content=_strip_think(msg.get("content") or ""), tool_calls=calls)


def _strip_think(text: str) -> str:
    """Drop reasoning-model scratchpad; some models emit only the closing tag."""
    if "</think>" in text:
        text = text.rsplit("</think>", 1)[1]
    return text.replace("<think>", "").strip()


class ScriptedChat:
    """A deterministic stand-in for an LLM so the demo and CI run with no model at all.

    It only knows the Kafka walkthrough: pick a matching skill from the catalog,
    load it, call get_consumer_lag, peek at a partition that is growing alone, and
    summarise. Everything it does still goes through the real host and servers.
    """

    label = "scripted (no LLM)"

    def __init__(self) -> None:
        self.usage = Usage()

    _GROUP_RE = re.compile(r"\b([a-z0-9]+(?:-[a-z0-9]+)*-(?:service|indexer|worker|consumer))\b")

    def chat(self, messages: list[Message], tools: list[ToolSpec]) -> Message:
        last_user = max(i for i, m in enumerate(messages) if m.role == "user")
        user = messages[last_user].content
        system = messages[0].content if messages[0].role == "system" else ""
        names = {t.name for t in tools}
        done = [m for m in messages[last_user + 1 :] if m.role == "tool"]
        last = done[-1] if done else None

        if not done:
            skill = self._pick_skill(system, user)
            if skill:
                return self._call("read_skill", {"server": skill[0], "uri": skill[1]})
            return Message(role="assistant", content="Scripted mode only knows the Kafka lag walkthrough. Try: the orders-service consumer is lagging, what should I do?")

        lag_tool = next((n for n in names if n.endswith("__get_consumer_lag")), None)
        peek_tool = next((n for n in names if n.endswith("__peek_messages")), None)
        if last and last.name == "read_skill":
            group = self._GROUP_RE.search(user)
            if last.content.startswith("[skillet] refused"):
                return Message(role="assistant", content=f"I could not use the skill: {last.content}")
            if lag_tool and group:
                return self._call(lag_tool, {"group": group.group(1)})
        if last and last.name == lag_tool and not last.content.startswith("[skillet]"):
            lag = json.loads(last.content)
            growing = [p for p in lag["partitions"] if p["trend"] == "growing"]
            if peek_tool and len(growing) == 1 and len(lag["partitions"]) > 1:
                return self._call(peek_tool, {"topic": lag["topic"], "partition": growing[0]["id"], "limit": 3})
            return Message(role="assistant", content=self._summarise(lag, None))
        if last and last.name == peek_tool:
            lag_msg = next(m for m in reversed(done) if m.name == lag_tool)
            return Message(role="assistant", content=self._summarise(json.loads(lag_msg.content), json.loads(last.content)))
        return Message(role="assistant", content=last.content if last else "")

    def _pick_skill(self, system: str, user: str) -> tuple[str, str] | None:
        words = {w for w in re.findall(r"[a-z]+", user.lower()) if len(w) >= 3} - {"the", "and", "what", "should", "this", "that"}
        best: tuple[int, tuple[str, str]] | None = None
        for line in system.splitlines():
            m = re.search(r'server="([^"]+)", uri="([^"]+)"', line)
            if not m:
                continue
            tokens = {t for t in re.findall(r"[a-z]+", line.lower()) if len(t) >= 3}
            score = sum(1 for w in words if any(w.startswith(t) or t.startswith(w) for t in tokens))
            if score >= 2 and (best is None or score > best[0]):
                best = (score, (m.group(1), m.group(2)))
        return best[1] if best else None

    @staticmethod
    def _call(name: str, arguments: dict[str, Any]) -> Message:
        return Message(role="assistant", tool_calls=[ToolCall(id=f"call_{name}", name=name, arguments=arguments)])

    @staticmethod
    def _summarise(lag: dict[str, Any], peek: dict[str, Any] | None) -> str:
        growing = [p for p in lag["partitions"] if p["trend"] == "growing"]
        parts = ", ".join(f"partition {p['id']} at {p['lag']:,}" for p in growing) or "no partition"
        if peek and growing:
            bad = next((r for r in peek["messages"] if r.get("parse_error")), None)
            if bad:
                return (
                    f"Lag on {lag['group']} is growing on {parts} only; the other partitions are healthy. "
                    f"The record at offset {bad['offset']} (key {bad['key']}) cannot be parsed: {bad['parse_error']}. "
                    "That is a poison message blocking the partition. Recommended action: fix or dead-letter that record. "
                    f"Skipping it would need reset_offsets to {bad['offset'] + 1}, which loses that one message, so I will only do that with your approval."
                )
        return f"Lag on {lag['group']} is growing on {parts}. Consumers: {lag['consumers']}, average processing {lag['avg_processing_ms']} ms. Recommended action: scale consumers first."
