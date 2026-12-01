import logging
import sys
from datetime import datetime
from pathlib import Path

from godotkit.engine import utils
from PySide6.QtCore import QCoreApplication, QIODevice, QProcess

from gogo.core import paths
from gogo.core.log_sessions import (
    LogSource,
    engine_source,
    filename_label,
    project_source,
    write_source,
)

logger = logging.getLogger(__name__)

MAX_LOGS = 30
_running_tests: dict[Path, QProcess] = {}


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


def _launch(
    binary: Path, label: str, source: LogSource, project: Path | None = None
) -> Path:
    """Start Godot detached (in the editor for `project`) and return its log file.

    Raises:
        OSError: If the engine cannot be started (`FileNotFoundError` if a file is missing).
    """
    log_path = _log_path(label, source)
    try:
        utils.start(binary, project=project, output=log_path)
    except OSError:
        if not log_path.exists():
            log_path.with_suffix(".json").unlink(missing_ok=True)
        raise
    _prune_logs()
    return log_path


def start_tests(
    binary: Path,
    project_file: Path,
    name: str,
    arguments: list[str],
    *,
    runner_name: str,
) -> Path:
    """Run a project's test runner and log its output and exit status."""
    project_file = project_file.resolve()
    if not project_file.is_file():
        raise FileNotFoundError(f"Project file not found: {project_file}")
    if project_file in _running_tests:
        raise OSError("Tests are already running for this project.")
    if not binary.is_file():
        raise FileNotFoundError(f"Godot binary not found: {binary}")
    if sys.platform == "win32":
        console = binary.with_name(f"{binary.stem}_console.exe")
        if console.is_file():
            binary = console

    activity = f"{runner_name} tests"
    label = f"{name} ({activity})"
    log_path = _log_path(label, project_source(project_file, name, activity))
    with log_path.open("x", encoding="utf-8") as log:
        log.write(f"Running {label}\n\n")

    process = QProcess(QCoreApplication.instance())
    process.setWorkingDirectory(str(project_file.parent))
    process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
    process.setStandardOutputFile(str(log_path), QIODevice.OpenModeFlag.Append)

    def complete(summary: str) -> None:
        try:
            with log_path.open("a", encoding="utf-8") as log:
                log.write(f"\n{summary}\n")
        except OSError:
            logger.exception("Could not write test status to %s", log_path)
        finally:
            _running_tests.pop(project_file)
            process.deleteLater()

    def failed(error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            complete(f"ERROR: Could not start Godot: {process.errorString()}")

    def finished(code: int, status: QProcess.ExitStatus) -> None:
        if status == QProcess.ExitStatus.CrashExit:
            complete("ERROR: Godot exited unexpectedly.")
        else:
            complete(f"Test runner exited with code {code}.")

    process.errorOccurred.connect(failed)
    process.finished.connect(finished)
    _running_tests[project_file] = process
    process.start(str(binary), arguments)
    _prune_logs()
    return log_path


def _log_path(label: str, source: LogSource) -> Path:
    logs_dir = paths.logs_dir()
    logs_dir.mkdir(parents=True, exist_ok=True)
    safe_label = filename_label(label)
    path = logs_dir / f"{datetime.now():%Y%m%d-%H%M%S-%f} {safe_label}.log"
    write_source(path, source)
    return path


def start_engine(binary: Path, version: str) -> Path:
    """Open the Godot project manager."""
    return _launch(binary, f"Godot {version}", engine_source(version))


def start_project(binary: Path, project_file: Path, name: str) -> Path:
    """Open a project in the Godot editor."""
    return _launch(
        binary, name, project_source(project_file, name, "Editor"), project_file
    )


def _prune_logs() -> None:
    for old in list_logs()[MAX_LOGS:]:
        try:
            old.unlink()
            old.with_suffix(".json").unlink(missing_ok=True)
        except OSError:
            pass
