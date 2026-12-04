"""The console's web app: a single static page plus a small JSON and Server-Sent Events API.

It binds to 127.0.0.1 only: it is an operator tool for your own machine, with no login.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn
from sse_starlette.sse import EventSourceResponse
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from skillet.console.session import ConsoleSession

STATIC = Path(__file__).parent / "static"
MAX_QUESTION = 500


def create_app(session: ConsoleSession, initial_servers: list[str]) -> Starlette:
    async def body(request: Request) -> dict[str, Any]:
        try:
            data = await request.json()
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def error(message: str, status: int = 400) -> JSONResponse:
        return JSONResponse({"error": message}, status_code=status)

    async def state(_: Request) -> JSONResponse:
        return JSONResponse(await session.state())

    async def connect(request: Request) -> JSONResponse:
        servers = (await body(request)).get("servers")
        if not isinstance(servers, list) or not all(isinstance(s, str) for s in servers):
            return error("servers must be a list of labels")
        try:
            await session.connect(servers)
        except Exception as exc:
            return error(str(exc))
        return JSONResponse(await session.state())

    async def view(request: Request) -> JSONResponse:
        data = await body(request)
        server, uri, file = data.get("server"), data.get("uri"), data.get("file")
        if not isinstance(server, str) or not isinstance(uri, str) or len(uri) > 300 or (file is not None and not isinstance(file, str)):
            return error("server and uri are required strings")
        try:
            return JSONResponse(await session.view(server, uri, file))
        except ValueError as exc:
            return error(str(exc))

    async def chat(request: Request) -> JSONResponse:
        data = await body(request)
        question = data.get("question")
        if not isinstance(question, str) or not question.strip() or len(question) > MAX_QUESTION:
            return error(f"question must be 1-{MAX_QUESTION} characters")
        llm = "scripted" if data.get("llm") == "scripted" else "ollama"
        model = data.get("model") if isinstance(data.get("model"), str) and data.get("model") else None
        try:
            await session.chat(question.strip(), llm, model, bool(data.get("autoApproveSkills")))
        except ValueError as exc:
            return error(str(exc), 409)
        return JSONResponse({"started": True}, status_code=202)

    async def decide(request: Request) -> JSONResponse:
        approved = bool((await body(request)).get("approved"))
        if not session.decide(request.path_params["approval_id"], approved):
            return error("no pending approval with that id", 404)
        return JSONResponse({"approved": approved})

    async def clear(_: Request) -> JSONResponse:
        session.clear_conversation()
        return JSONResponse({"cleared": True})

    async def lab(_: Request) -> JSONResponse:
        try:
            results = await session.attack_lab()
        except Exception as exc:
            return error(str(exc))
        return JSONResponse({"results": [r.__dict__ for r in results]})

    async def events(request: Request) -> EventSourceResponse:
        async def stream() -> AsyncIterator[dict[str, str]]:
            async for event in session.timeline.stream():
                if await request.is_disconnected():
                    break
                yield {"event": "message", "data": json.dumps(event, default=str)}

        return EventSourceResponse(stream())

    async def timeline(_: Request) -> JSONResponse:
        return JSONResponse(session.timeline.events)

    @asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        manager = asyncio.create_task(session.manage())
        try:
            await session.connect(initial_servers)
        except Exception as exc:
            session.timeline.emit("warning", "Could not connect", str(exc))
        try:
            yield
        finally:
            manager.cancel()
            try:
                await manager
            except (asyncio.CancelledError, Exception):
                pass

    routes = [
        Route("/api/state", state),
        Route("/api/connect", connect, methods=["POST"]),
        Route("/api/view", view, methods=["POST"]),
        Route("/api/chat", chat, methods=["POST"]),
        Route("/api/approvals/{approval_id}", decide, methods=["POST"]),
        Route("/api/clear", clear, methods=["POST"]),
        Route("/api/lab", lab, methods=["POST"]),
        Route("/api/events", events),
        Route("/api/timeline", timeline),
        Mount("/", StaticFiles(directory=STATIC, html=True)),
    ]
    return Starlette(routes=routes, lifespan=lifespan)


def run(config_path: Path, servers: list[str], port: int) -> None:
    session = ConsoleSession(config_path)
    print(f"Skillet console on http://127.0.0.1:{port}  (Ctrl+C to stop)")
    uvicorn.run(create_app(session, servers), host="127.0.0.1", port=port, log_level="warning")
