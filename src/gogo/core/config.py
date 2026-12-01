import json
import logging
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import mkstemp
from threading import Lock
from typing import Any

from gogo.core import paths

logger = logging.getLogger(__name__)


def _read_settings(path: Path) -> dict[str, Any]:
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (UnicodeDecodeError, json.JSONDecodeError):
        values = None
    if isinstance(values, dict):
        return values
    logger.warning("Corrupted config file at %s; using defaults.", path)
    return {}


@contextmanager
def _settings_lock(path: Path) -> Iterator[None]:
    with path.with_suffix(path.suffix + ".lock").open("a+b") as lock:
        try:
            if sys.platform == "win32":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise OSError("Could not lock the settings file.") from error
        try:
            yield
        finally:
            if sys.platform == "win32":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def _write_settings(path: Path, values: dict[str, Any]) -> None:
    descriptor, temporary_name = mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as output:
            json.dump(values, output, indent=4)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


class Config:
    def __init__(self) -> None:
        self.config_path: Path | None = None
        self.user_config: dict[str, Any] | None = None
        self.default_font_family = "Arial"
        self._lock = Lock()

    @property
    def default_config(self) -> dict[str, Any]:
        return {
            "theme": "default",
            "font_family": self.default_font_family,
            "font_size": 9,
            "reduced_motion": False,
            "project_open_action": "minimize",
            "remember_window_geometry": True,
            "engine_install_path": str(paths.default_versions_dir()),
            "default_engine_version": None,
            "default_project_path": str((paths.data_dir() / "projects").resolve()),
        }

    def set_config_file(self, config_file_path: str | Path) -> None:
        with self._lock:
            self._load(Path(config_file_path))

    def _load(self, path: Path) -> dict[str, Any]:
        values = _read_settings(path)
        self.config_path = path
        self.user_config = values
        return values

    def _settings(self) -> dict[str, Any]:
        if self.user_config is None:
            return self._load(self.config_path or paths.config_file())
        return self.user_config

    def get(self, key: str) -> Any:
        """Get a config value, falling back to its default."""
        with self._lock:
            return self._settings().get(key, self.default_config.get(key))

    def set(self, key: str, value: Any) -> None:
        """Set a user config value in memory."""
        with self._lock:
            self._settings()[key] = value

    def save(self, changes: dict[str, Any] | None = None) -> None:
        """Save settings atomically and publish new values after the write succeeds."""
        with self._lock:
            path = self.config_path or paths.config_file()
            path.parent.mkdir(parents=True, exist_ok=True)
            with _settings_lock(path):
                values = (
                    self._settings()
                    if changes is None
                    else {**_read_settings(path), **changes}
                )
                _write_settings(path, values)
                self.config_path = path
                self.user_config = values

    def reload(self) -> None:
        """Refresh settings from disk when another process may have changed them."""
        with self._lock:
            self._load(self.config_path or paths.config_file())

    def __getitem__(self, key: str) -> Any:
        return self.get(key)

    def __setitem__(self, key: str, value: Any) -> None:
        self.set(key, value)

    def copy(self) -> dict[str, Any]:
        """Return a full config dict combining defaults with user overrides."""
        with self._lock:
            return {**self.default_config, **self._settings()}


config = Config()
