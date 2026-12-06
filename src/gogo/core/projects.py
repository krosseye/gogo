import json
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from gogo.core import paths
from gogo.core.file_io import file_lock, replace_file, write_json_atomic

logger = logging.getLogger(__name__)

PROJECT_FILE = "project.godot"
UNNAMED_PROJECT = "Unnamed Project"


@dataclass
class ProjectEntry:
    path: Path
    favourite: bool = False
    last_opened: float | None = None

    @property
    def project_file(self) -> Path:
        return self.path / PROJECT_FILE


def _folder(path: Path) -> Path:
    """Accept a project folder or its project.godot; return the resolved folder."""
    path = Path(path).resolve()
    return path.parent if path.name == PROJECT_FILE else path


def _read(file_path: Path) -> list[ProjectEntry]:
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    if not isinstance(data, list):
        raise TypeError("Expected a list of projects.")
    return [
        ProjectEntry(Path(d["path"]), bool(d.get("favourite")), d.get("last_opened"))
        for d in data
    ]


def _read_or_recover(file_path: Path) -> list[ProjectEntry]:
    """Read the project list, setting aside malformed data under the writer lock."""
    try:
        return _read(file_path)
    except (ValueError, TypeError, KeyError) as e:
        backup = file_path.with_name(f"{file_path.name}.corrupt-{time.time_ns()}")
        replace_file(file_path, backup)
        logger.error(
            "Project list %s is unreadable (%s); moved it to %s", file_path, e, backup
        )
        return []


def load() -> list[ProjectEntry]:
    file_path = paths.projects_file()
    try:
        return _read(file_path)
    except (ValueError, TypeError, KeyError):
        with file_lock(file_path):
            return _read_or_recover(file_path)


@contextmanager
def _edit() -> Iterator[list[ProjectEntry]]:
    file_path = paths.projects_file()
    with file_lock(file_path):
        entries = _read_or_recover(file_path)
        previous = [replace(entry) for entry in entries]
        yield entries
        if entries != previous:
            data = [{**asdict(entry), "path": str(entry.path)} for entry in entries]
            write_json_atomic(file_path, data, sync=True)


def _find(entries: list[ProjectEntry], path: Path) -> ProjectEntry | None:
    folder = _folder(path)
    return next((e for e in entries if e.path == folder), None)


def find(path: Path) -> ProjectEntry | None:
    """Find a registered project by its folder or project.godot file."""
    return _find(load(), path)


def add(path: Path) -> None:
    with _edit() as entries:
        if not _find(entries, path):
            entries.append(ProjectEntry(_folder(path)))


def remove(path: Path) -> None:
    with _edit() as entries:
        if entry := _find(entries, path):
            entries.remove(entry)


def is_favourite(path: Path) -> bool:
    entry = find(path)
    return bool(entry and entry.favourite)


def set_favourite(path: Path, favourite: bool) -> None:
    with _edit() as entries:
        if entry := _find(entries, path):
            entry.favourite = favourite


def mark_opened(path: Path) -> None:
    with _edit() as entries:
        if entry := _find(entries, path):
            entry.last_opened = time.time()
