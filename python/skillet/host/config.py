"""Load the host's server list from skillet.yaml.

    servers:
      kafka:
        command: [python, -m, skillet.server, --skills, skills]
        default: true

Commands run without a shell, from the folder that holds skillet.yaml. A leading
`python` means "the interpreter running Skillet", so the active virtualenv is used.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

from mcp import StdioServerParameters
from mcp.client.stdio import get_default_environment

_LABEL_RE = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
PASSTHROUGH_ENV = ("JAVA_HOME", "OLLAMA_HOST", "SKILLET_SKILLS_DIR", "SKILLET_KAFKA_FIXTURE")


@dataclass(frozen=True)
class ServerConfig:
    label: str
    command: list[str]
    default: bool
    description: str


class ConfigError(ValueError):
    pass


def find_config(start: Path | None = None) -> Path:
    here = (start or Path.cwd()).resolve()
    for folder in (here, *here.parents):
        candidate = folder / "skillet.yaml"
        if candidate.is_file():
            return candidate
    raise ConfigError("skillet.yaml not found in this folder or any parent; run from the repository")


def load_config(path: Path) -> list[ServerConfig]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    servers = data.get("servers")
    if not isinstance(servers, dict) or not servers:
        raise ConfigError(f"{path}: 'servers' must be a non-empty mapping")
    result = []
    for label, spec in servers.items():
        if not isinstance(label, str) or not _LABEL_RE.match(label):
            raise ConfigError(f"server label {label!r} must be lowercase letters, digits or hyphens (max 31)")
        command = (spec or {}).get("command")
        if not isinstance(command, list) or not command or not all(isinstance(c, str) for c in command):
            raise ConfigError(f"server {label!r}: command must be a list of strings")
        result.append(ServerConfig(label, command, bool(spec.get("default", False)), str(spec.get("description", ""))))
    return result


def to_params(server: ServerConfig, base_dir: Path) -> StdioServerParameters:
    command, *args = server.command
    if command == "python":
        command = sys.executable
    elif shutil.which(command) is None:
        raise ConfigError(f"server {server.label!r}: {command!r} is not on PATH")
    env = {k: os.environ[k] for k in PASSTHROUGH_ENV if k in os.environ}
    return StdioServerParameters(command=command, args=args, cwd=str(base_dir), env={**get_default_environment(), **env})
