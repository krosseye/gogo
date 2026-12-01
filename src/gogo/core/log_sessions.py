import json
import re
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path

from godotkit.engine import GodotVersion
from PySide6.QtCore import QIODevice, QSaveFile


class TestStatus(StrEnum):
    BUILDING = "Building C# tests"
    RUNNING = "Running"
    PASSED = "Passed"
    FAILED = "Failed"
    WARNINGS = "Finished with warnings"
    NO_TESTS = "No tests found"
    INCOMPLETE = "Could not complete the run"
    SKIPPED = "All tests skipped"


@dataclass(frozen=True)
class LogSource:
    kind: str
    identity: str
    name: str
    activity: str
    test_status: TestStatus | None = None

    @property
    def key(self) -> tuple[str, str]:
        return self.kind, self.identity


@dataclass(frozen=True)
class LogSession:
    path: Path
    timestamp: datetime
    source: LogSource


def project_source(project_file: Path, name: str, activity: str) -> LogSource:
    return LogSource("project", str(project_file.resolve()), name, activity)


def engine_source(version: str) -> LogSource:
    try:
        parsed = GodotVersion.parse(version)
    except ValueError:
        return LogSource("engine", version, f"Godot {version}", "Project Manager")
    return LogSource(
        "engine", str(parsed), f"Godot {parsed.display_name}", "Project Manager"
    )


def write_source(path: Path, source: LogSource) -> None:
    """Write grouping details alongside the session's text log."""
    data = json.dumps(asdict(source)).encode("utf-8")
    output = QSaveFile(str(path.with_suffix(".json")))
    if not output.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(output.errorString())
    if output.write(data) != len(data) or not output.commit():
        raise OSError(output.errorString())


def filename_label(label: str) -> str:
    return re.sub(r"[^\w.() -]+", "_", label).strip() or "godot"


def group_sessions(paths: list[Path]) -> dict[tuple[str, str], list[LogSession]]:
    """Group newest-first logs by their recorded project or engine."""
    groups: dict[tuple[str, str], list[LogSession]] = defaultdict(list)
    for path in paths:
        if session := read_session(path):
            groups[session.source.key].append(session)
    return dict(groups)


def _read_source(path: Path) -> LogSource | None:
    try:
        data = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    kind, identity, name, activity = (
        data.get(key) for key in ("kind", "identity", "name", "activity")
    )
    if (
        kind in ("project", "engine")
        and isinstance(identity, str)
        and isinstance(name, str)
        and isinstance(activity, str)
    ):
        raw_status = data.get("test_status")
        try:
            status = TestStatus(raw_status) if isinstance(raw_status, str) else None
        except ValueError:
            status = None
        return LogSource(kind, identity, name, activity, status)
    return None


def read_session(path: Path) -> LogSession | None:
    source = _read_source(path)
    if source is None:
        return None
    try:
        timestamp = datetime.strptime(path.name.partition(" ")[0], "%Y%m%d-%H%M%S-%f")
    except ValueError:
        return None
    return LogSession(path, timestamp, source)
