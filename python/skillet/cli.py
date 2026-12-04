"""`skillet` command line: inspect servers, load a skill by hand, or chat with a model.

    skillet inspect                      what each server offers, and what was rejected
    skillet load kafka skill://kafka-lag-triage/SKILL.md
    skillet chat --ask "The orders-service consumer is lagging, what should I do?"
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

from skillet.console import app as console_app
from skillet.host.agent import run_turn, system_prompt
from skillet.host.config import ConfigError, ServerConfig, find_config, load_config, to_params
from skillet.host.connection import ServerConnection
from skillet.host.events import EventLog
from skillet.host.llm import BackendError, ChatBackend, Message, OllamaChat, OpenAICompatChat, ScriptedChat
from skillet.host.loader import HostPolicy, SkillHost
from skillet.host.tools import ToolRouter
from skillet.spec import SkillEntry

_TTY = sys.stdout.isatty()


def _c(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _TTY else text


def dim(t: str) -> str:
    return _c("2", t)


def green(t: str) -> str:
    return _c("32", t)


def red(t: str) -> str:
    return _c("31", t)


def bold(t: str) -> str:
    return _c("1", t)


async def _ask(prompt: str) -> bool:
    if not sys.stdin.isatty():
        print(dim(f"{prompt} [no terminal: declined]"))
        return False
    answer = await asyncio.to_thread(input, f"{prompt} [y/N] ")
    return answer.strip().lower() in ("y", "yes")


async def confirm_tool(server: str, tool: str, arguments: dict[str, Any]) -> bool:
    return await _ask(bold(f"\n⚠  {server} wants to run {tool}({json.dumps(arguments)})."))


def make_approver(auto: bool):
    async def approve(server: str, entry: SkillEntry) -> bool:
        if auto:
            return True
        files = ", ".join(entry.relative_paths()) or "dynamic"
        return await _ask(bold(f"\nLoad skill {entry.name!r} from {server!r}? files: {files}."))

    return approve


def select_servers(configs: list[ServerConfig], wanted: str | None) -> list[ServerConfig]:
    if not wanted:
        return [c for c in configs if c.default] or configs[:1]
    labels = [w.strip() for w in wanted.split(",") if w.strip()]
    unknown = sorted(set(labels) - {c.label for c in configs})
    if unknown:
        raise ConfigError(f"unknown server(s) {unknown}; configured: {[c.label for c in configs]}")
    return [c for c in configs if c.label in labels]


async def connect(args: argparse.Namespace, stack: AsyncExitStack, host: SkillHost) -> None:
    config_path = Path(args.config).resolve() if args.config else find_config()
    for server in select_servers(load_config(config_path), args.servers):
        params = to_params(server, config_path.parent)
        conn = await ServerConnection.open(server.label, params, stack)
        await host.add_server(conn)


def build_host(args: argparse.Namespace, *, approver=None) -> SkillHost:
    events = EventLog.to_file(args.events) if getattr(args, "events", None) else EventLog()
    if getattr(args, "verbose", False):
        events.on_event = lambda e: print(dim("  · " + json.dumps({k: v for k, v in e.items() if k != "ts"})), file=sys.stderr)
    return SkillHost(policy=HostPolicy(allow_dynamic=getattr(args, "allow_dynamic", False)), events=events, approver=approver)


async def cmd_inspect(args: argparse.Namespace) -> int:
    host = build_host(args)
    async with AsyncExitStack() as stack:
        await connect(args, stack, host)
        for label, conn in host.connections.items():
            print(bold(f"\n[{label}]") + dim(f"  protocol {conn.protocol_version}, skills extension: {'yes' if conn.supports_skills else 'no'}"))
            for (server, uri), entry in sorted(host.registry.items()):
                if server == label:
                    size = sum(f.size for f in entry.resources) if not entry.is_dynamic else 0
                    print(f"  {green('✓')} {entry.name:<22} {uri}  {dim(f'{len(entry.relative_paths())} files, {size} bytes')}")
            for r in host.rejected:
                if r.server == label:
                    print(f"  {red('✗')} {r.uri or '(no uri)'}  {red(r.reason)}: {dim(r.detail)}")
            tools = await conn.list_tools()
            if tools:
                print(dim("  tools: " + ", ".join(t.name for t in tools)))
    return 0


async def cmd_load(args: argparse.Namespace) -> int:
    host = build_host(args, approver=make_approver(True))
    async with AsyncExitStack() as stack:
        await connect(args, stack, host)
        out = await host.read_skill(args.server, args.uri)
        print(out.text)
        if out.ok and args.file:
            out = await host.read_skill_file(args.server, args.uri, args.file)
            print("\n" + out.text)
    return 0 if out.ok else 1


def make_backend(args: argparse.Namespace) -> ChatBackend:
    if args.llm == "scripted":
        return ScriptedChat()
    if args.llm == "openai":
        return OpenAICompatChat(model=args.model)
    return OllamaChat(model=args.model)


async def cmd_chat(args: argparse.Namespace) -> int:
    llm = make_backend(args)
    host = build_host(args, approver=make_approver(args.yes_skills))
    async with AsyncExitStack() as stack:
        await connect(args, stack, host)
        router = ToolRouter(host, confirm=confirm_tool)
        await router.refresh()
        print(dim(f"model: {llm.label} | servers: {', '.join(host.connections)} | skills: {len(host.registry)}"))
        history = [Message(role="system", content=system_prompt(host))]

        def on_step(kind: str, text: str) -> None:
            if kind == "call":
                print(dim("  → ") + text)
            else:
                first = text.splitlines()[0] if text else ""
                marker = green("  ✓ ") if kind == "result" else red("  ✗ ")
                print(marker + dim(first[:150] + (" …" if len(text) > len(first) or len(first) > 150 else "")))

        questions = [args.ask] if args.ask else None
        while True:
            if questions is not None:
                if not questions:
                    break
                question = questions.pop(0)
                print(bold("you: ") + question)
            else:
                try:
                    question = await asyncio.to_thread(input, bold("\nyou: "))
                except EOFError:
                    break
                if question.strip() in ("", "exit", "quit"):
                    break
            before = llm.usage.snapshot()
            answer = await run_turn(llm, router, history, question, on_step=on_step)
            print(bold("assistant: ") + answer)
            used = llm.usage.since(before)
            if used.calls:
                print(dim(used.summary()))
    return 0


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="skillet", description="Load Agent Skills from MCP servers, safely.")
    parser.add_argument("--config", help="path to skillet.yaml (default: search upwards from the current folder)")
    parser.add_argument("--servers", help="comma-separated server labels (default: servers marked default)")
    parser.add_argument("--events", help="append JSON telemetry events to this file")
    parser.add_argument("-v", "--verbose", action="store_true", help="print telemetry events to stderr")
    parser.add_argument("--allow-dynamic", action="store_true", help="load skills with no manifest (unverifiable)")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("inspect", help="list skills, rejections and tools per server")

    load = sub.add_parser("load", help="load one skill and print exactly what the model would receive")
    load.add_argument("server")
    load.add_argument("uri")
    load.add_argument("--file", help="also read this supporting file (relative path)")

    console = sub.add_parser("console", help="open the web console (catalog, conversation, attack lab, telemetry)")
    console.add_argument("--port", type=int, default=8765, help="port on 127.0.0.1 (default 8765)")

    chat = sub.add_parser("chat", help="chat with a model that can use the skills and tools")
    chat.add_argument("--llm", choices=["ollama", "openai", "scripted"], default="ollama")
    chat.add_argument("--model", help="model name (default: $SKILLET_MODEL or qwen3:4b-instruct)")
    chat.add_argument("--ask", help="ask one question and exit")
    chat.add_argument("--yes-skills", action="store_true", help="approve skill loads without prompting")

    args = parser.parse_args(argv)
    if args.command == "console":
        try:
            config_path = Path(args.config).resolve() if args.config else find_config()
            servers = [c.label for c in select_servers(load_config(config_path), args.servers)]
        except ConfigError as exc:
            print(red(f"error: {exc}"), file=sys.stderr)
            sys.exit(2)
        console_app.run(config_path, servers, args.port)
        return
    handlers = {"inspect": cmd_inspect, "load": cmd_load, "chat": cmd_chat}
    try:
        sys.exit(asyncio.run(handlers[args.command](args)))
    except (ConfigError, BackendError) as exc:
        print(red(f"error: {exc}"), file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
