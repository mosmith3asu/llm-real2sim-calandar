"""Edit the ``.env`` settings file in place (``wbcal init``, ``wbcal calendars create/use``).

Only the named keys change. Comments, blank lines, the order of lines and every other value are
kept, so the file stays as readable as ``.env.example``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path

_SAFE = re.compile(r"^[A-Za-z0-9_@./:+,-]*$")


def _line_key(line: str) -> str | None:
    text = line.strip()
    if not text or text.startswith("#") or "=" not in text:
        return None
    key = text.split("=", 1)[0].strip()
    return key.removeprefix("export ").strip() or None


def quote(value: str) -> str:
    """``value`` as it should appear after ``KEY=`` (quoted when it has spaces or symbols)."""
    if _SAFE.match(value):
        return value
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def read_value(path: Path, key: str) -> str | None:
    """The raw value of ``key`` in ``path`` (unquoted), or ``None`` if it is absent or blank."""
    if not path.is_file():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        if _line_key(line) == key:
            value = line.split("=", 1)[1].strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            return value or None
    return None


def set_values(path: Path, values: Mapping[str, str], *, template: Path | None = None) -> None:
    """Set ``values`` in ``path``, creating it from ``template`` (or empty) if it is missing."""
    if path.is_file():
        text = path.read_text(encoding="utf-8")
    elif template is not None and template.is_file():
        text = template.read_text(encoding="utf-8")
    else:
        text = ""
    lines = text.splitlines()
    pending = dict(values)
    for index, line in enumerate(lines):
        key = _line_key(line)
        if key in pending:
            lines[index] = f"{key}={quote(pending.pop(key))}"
    if pending:
        if lines and lines[-1].strip():
            lines.append("")
        lines += [f"{key}={quote(value)}" for key, value in pending.items()]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
