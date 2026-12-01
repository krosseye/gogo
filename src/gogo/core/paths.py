import os
import sys
from pathlib import Path

from gogo import APP_TITLE, DEVELOPER

RESOURCE_DIR = Path(__file__).resolve().parent.parent / "resources"


def construct_path(parts: list[str]) -> str:
    """Return the absolute path of a file inside the bundled resources folder."""
    return str(RESOURCE_DIR.joinpath(*parts))


def data_dir() -> Path:
    """GoGo's per-user data folder."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", ""))
        if not base.is_absolute():
            base = Path.home() / "AppData" / "Local"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", ""))
        if not base.is_absolute():
            base = Path.home() / ".local" / "share"
    return (base / DEVELOPER / APP_TITLE).resolve()


def config_file() -> Path:
    return data_dir() / "config.json"


def cache_dir() -> Path:
    return data_dir() / "cache"


def default_versions_dir() -> Path:
    """The built-in location for installed engines."""
    return data_dir() / "versions"


def versions_dir() -> Path:
    """The active location for installed engines, one folder per version."""
    from gogo.core.config import config

    if config.has_config():
        return Path(config["engine_install_path"])
    return default_versions_dir()


def logs_dir() -> Path:
    """Per-launch engine logs."""
    return data_dir() / "logs"


def projects_file() -> Path:
    return data_dir() / "projects.json"
