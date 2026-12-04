from __future__ import annotations

import os
import shutil
import sys
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from pathlib import Path

import pytest

from mcp import StdioServerParameters
from mcp.client.stdio import get_default_environment

from skillet.host.connection import ServerConnection

REPO = Path(__file__).resolve().parents[1]
JAR = REPO / "java" / "target" / "skillet-server.jar"


def server_params(kind: str) -> StdioServerParameters:
    env = {**get_default_environment(), **({"JAVA_HOME": os.environ["JAVA_HOME"]} if "JAVA_HOME" in os.environ else {})}
    if kind == "python":
        args = ["-m", "skillet.server", "--skills", "skills", "--kafka-fixture", "fixtures/kafka-sim.json"]
        return StdioServerParameters(command=sys.executable, args=args, cwd=str(REPO), env=env)
    java = shutil.which("java")
    if not JAR.is_file() or java is None:
        pytest.skip("Java server not built (run `make java`) or java not on PATH")
    args = ["-jar", str(JAR), "--skillet.skills-dir=skills", "--skillet.kafka-fixture=fixtures/kafka-sim.json"]
    return StdioServerParameters(command=java, args=args, cwd=str(REPO), env=env)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(params=["python", "java"])
async def conn(request) -> AsyncIterator[ServerConnection]:
    async with AsyncExitStack() as stack:
        yield await ServerConnection.open(request.param, server_params(request.param), stack)


@pytest.fixture
async def both() -> AsyncIterator[tuple[ServerConnection, ServerConnection]]:
    # Resolve both first: a skip raised after a server subprocess starts would break its teardown.
    py_params, java_params = server_params("python"), server_params("java")
    async with AsyncExitStack() as stack:
        py = await ServerConnection.open("python", py_params, stack)
        java = await ServerConnection.open("java", java_params, stack)
        yield py, java
