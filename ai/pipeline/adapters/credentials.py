"""Explicit credential loading and startup validation. Values are never logged or echoed."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from ..errors import ConfigurationError

_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


def read_env_file(path: Path = _ENV_FILE) -> dict[str, str]:
    """Parse simple KEY=VALUE lines from an ignored local .env file without exporting them."""
    if not path.is_file():
        return {}
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def require_secret(name: str, env: Mapping[str, str] | None = None) -> str:
    """Return a required secret from the process environment or local .env, failing with a clear message."""
    source = dict(read_env_file()) if env is None else {}
    source.update(os.environ if env is None else env)
    value = source.get(name, "").strip()
    if not value or value.lower() == "set-me":
        raise ConfigurationError(f"{name} is not set. Add it to the process environment or the ignored .env file.")
    return value
