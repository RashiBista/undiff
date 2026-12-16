"""Settings from .undiff.toml or [tool.undiff] in pyproject.toml, overridden by flags."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any


class ConfigError(Exception):
    """A problem with the user's settings, worded for the user."""


@dataclass
class Settings:
    test: str | None = None
    build: str | None = None
    jobs: int = 1
    max_runs: int = 100
    timeout: float | None = None   # None means "auto"
    exclude: list[str] = field(default_factory=list)
    tests: list[str] = field(default_factory=list)
    link: list[str] = field(default_factory=list)
    strict: bool = False


LIST_KEYS = {"exclude", "tests", "link"}
KNOWN = [f.name for f in fields(Settings)]


def _read(root: Path) -> tuple[dict[str, Any], str]:
    own = root / ".undiff.toml"
    try:
        if own.is_file():
            return tomllib.loads(own.read_text(encoding="utf-8")), ".undiff.toml"
        pyproject = root / "pyproject.toml"
        if pyproject.is_file():
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
            return data.get("tool", {}).get("undiff", {}), "pyproject.toml [tool.undiff]"
    except tomllib.TOMLDecodeError as exc:
        name = ".undiff.toml" if own.is_file() else "pyproject.toml"
        raise ConfigError(f"{name} could not be read: {exc}") from None
    return {}, ""


def _check(key: str, value: Any, source: str) -> Any:
    def bad(kind: str) -> ConfigError:
        return ConfigError(f"Setting '{key}' in {source} should be {kind}, not {value!r}.")

    if key in ("test", "build"):
        if not isinstance(value, str) or not value.strip():
            raise bad("a command as text")
    elif key in ("jobs", "max_runs"):
        if isinstance(value, bool) or not isinstance(value, int) or value < (1 if key == "jobs" else 0):
            raise bad("a whole number of at least 1" if key == "jobs" else "a whole number (0 means no limit)")
    elif key == "timeout":
        if value == "auto" or value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            raise bad('"auto" or a number of seconds')
    elif key in LIST_KEYS:
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise bad("a list of text patterns")
    elif key == "strict":
        if not isinstance(value, bool):
            raise bad("true or false")
    return value


def load(root: Path, flags: dict[str, Any]) -> Settings:
    """Merge file settings with command-line flags. Flags win; list settings are combined."""
    data, source = _read(root)
    settings = Settings()
    for key, value in data.items():
        if key not in KNOWN:
            raise ConfigError(f"Unknown setting '{key}' in {source}. Known settings: {', '.join(KNOWN)}.")
        setattr(settings, key, _check(key, value, source))
    for key, value in flags.items():
        if value is None:
            continue
        value = _check(key, value, "the command line")
        if key in LIST_KEYS:
            setattr(settings, key, getattr(settings, key) + list(value))
        else:
            setattr(settings, key, value)
    return settings
