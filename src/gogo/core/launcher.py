import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from godotkit.engine import utils

from gogo.core import paths
from gogo.core.log_sessions import (
    LogSource,
    TestStatus,
    engine_source,
    filename_label,
    project_source,
    read_session,
    write_source,
)

MAX_LOGS = 30


@dataclass
class TestRun:
    log_path: Path
    status: TestStatus = TestStatus.RUNNING


running_tests: dict[Path, TestRun] = {}


def list_logs() -> list[Path]:
    """Log files with session metadata, newest first."""
    return sorted(
        (
            path
            for path in paths.logs_dir().glob("*.log")
            if path.with_suffix(".json").is_file()
        ),
        reverse=True,
    )


def test_status(log_path: Path) -> TestStatus | None:
    for run in running_tests.values():
        if run.log_path == log_path:
            return run.status
    session = read_session(log_path)
    return session.source.test_status if session else None


def test_report_dir(log_path: Path) -> Path:
    """Folder holding a test session's reports; pruned together with its log."""
    return log_path.with_suffix("")


def _launch(
    binary: Path, label: str, source: LogSource, project: Path | None = None
) -> Path:
    """Start Godot detached (in the editor for `project`) and return its log file.

    Raises:
        OSError: If the engine cannot be started (`FileNotFoundError` if a file is missing).
    """
    log_path = log_path_for(label)
    write_source(log_path, source)
    try:
        utils.start(binary, project=project, output=log_path)
    except OSError:
        if not log_path.exists():
            log_path.with_suffix(".json").unlink(missing_ok=True)
        raise
    prune_logs()
    return log_path


def log_path_for(label: str) -> Path:
    logs_dir = paths.logs_dir()
    logs_dir.mkdir(parents=True, exist_ok=True)
    safe_label = filename_label(label)
    return logs_dir / f"{datetime.now():%Y%m%d-%H%M%S-%f} {safe_label}.log"


def start_engine(binary: Path, version: str) -> Path:
    """Open the Godot project manager."""
    return _launch(binary, f"Godot {version}", engine_source(version))


def start_project(binary: Path, project_file: Path, name: str) -> Path:
    """Open a project in the Godot editor."""
    return _launch(
        binary, name, project_source(project_file, name, "Editor"), project_file
    )


def prune_logs() -> None:
    active = {run.log_path for run in running_tests.values()}
    for old in list_logs()[MAX_LOGS:]:
        if old in active:
            continue
        try:
            old.unlink()
            old.with_suffix(".json").unlink(missing_ok=True)
        except OSError:
            continue
        shutil.rmtree(test_report_dir(old), ignore_errors=True)
