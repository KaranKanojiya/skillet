"""Parse the YAML frontmatter at the top of a SKILL.md."""

from __future__ import annotations

from typing import Any

import yaml

from skillet.spec import jsonable


class FrontmatterError(ValueError):
    pass


def split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Return (frontmatter, body). The file must start with a `---` line."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n") != "---":
        raise FrontmatterError("SKILL.md must begin with a '---' frontmatter line")
    for index in range(1, len(lines)):
        if lines[index].rstrip("\r\n") == "---":
            header = "".join(lines[1:index])
            body = "".join(lines[index + 1 :])
            break
    else:
        raise FrontmatterError("frontmatter has no closing '---' line")

    try:
        parsed = yaml.safe_load(header)
    except yaml.YAMLError as exc:
        raise FrontmatterError(f"frontmatter is not valid YAML: {exc}") from exc
    if not isinstance(parsed, dict):
        raise FrontmatterError("frontmatter must be a YAML mapping")
    return jsonable(parsed), body
