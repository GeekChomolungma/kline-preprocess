import os
from pathlib import Path


def env_path(name: str, default: str | Path) -> Path:
    return Path(os.environ.get(name, default))


def env_optional_date(name: str, default: str | None) -> str | None:
    value = os.environ.get(name)
    if value is None:
        return default

    value = value.strip()
    return value or None
