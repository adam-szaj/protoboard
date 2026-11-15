# SPDX-License-Identifier: MIT
"""Render labels using mapping keys only, without attribute evaluation."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any


def render_label(template: object, values: Mapping[str, Any]) -> str | None:
    """Substitute scalar dotted fields; reject all other brace syntax."""
    if template is None:
        return None
    if not isinstance(template, str):
        raise ValueError("label_template must be a string or null")
    parts = re.split(r"(\{[^{}]*\})", template)
    for i, part in enumerate(parts):
        if i % 2 == 0:
            if "{" in part or "}" in part:
                raise ValueError("label_template has unmatched braces")
            continue
        path = part[1:-1]
        if (
            re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)*", path)
            is None
        ):
            raise ValueError(f"label_template has invalid placeholder {part!r}")
        value: Any = values
        for key in path.split("."):
            if not isinstance(value, Mapping) or key not in value:
                raise ValueError(f"label_template has unknown placeholder {part!r}")
            value = value[key]
        if not isinstance(value, (str, int, float, bool)) or value == "auto":
            raise ValueError(
                f"label_template placeholder {part!r} is not concrete scalar data"
            )
        parts[i] = str(value)
    return "".join(parts)


def concrete_label_values(values: Mapping[str, Any]) -> dict[str, Any]:
    """Remove declaration holes before merging generated label inputs."""
    return {
        key: concrete_label_values(value) if isinstance(value, Mapping) else value
        for key, value in values.items()
        if value is not None and value != "auto"
    }
