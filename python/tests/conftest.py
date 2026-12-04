from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack

import pytest
from helpers import EVIL, good_server

from skillet.evil_server import build_evil_server
from skillet.host.connection import ServerConnection
from skillet.host.loader import SkillHost


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def host() -> AsyncIterator[SkillHost]:
    """A host connected in-process to the sample server ("kafka") and the evil server ("evil")."""
    h = SkillHost()
    async with AsyncExitStack() as stack:
        await h.add_server(await ServerConnection.open("kafka", good_server(), stack))
        await h.add_server(await ServerConnection.open("evil", build_evil_server(EVIL), stack))
        yield h
