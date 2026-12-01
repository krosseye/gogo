import logging
import re
import sys
from datetime import datetime
from pathlib import Path

from godotkit.engine import utils
from PySide6.QtCore import QCoreApplication, QIODevice, QProcess

from gogo.core import paths

logger = logging.getLogger(__name__)

MAX_LOGS = 30
_running_tests: dict[Path, QProcess] = {}


def list_logs() -> list[Path]:
    """Engine log files, newest first."""
    return sorted(paths.logs_dir().glob("*.log"), reverse=True)


def launch(binary: Path, label: str, project: Path | None = None) -> Path:
    """Start Godot detached (in the editor for `project`) and return its log file.

    Raises:
        OSError: If the engine cannot be started (`FileNotFoundError` if a file is missing).
    """
    log_path = _log_path(label)
    utils.start(binary, project=project, output=log_path)
    _prune_logs()
    return log_path


def start_tests(
    binary: Path, project_file: Path, label: str, arguments: list[str]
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

    log_path = _log_path(label)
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


def _log_path(label: str) -> Path:
    logs_dir = paths.logs_dir()
    logs_dir.mkdir(parents=True, exist_ok=True)
    safe_label = re.sub(r"[^\w.() -]+", "_", label).strip() or "godot"
    return logs_dir / f"{datetime.now():%Y%m%d-%H%M%S-%f} {safe_label}.log"


def start_engine(binary: Path, version: str) -> Path:
    """Open the Godot project manager."""
    return launch(binary, f"Godot {version}")


def start_project(binary: Path, project_file: Path, name: str) -> Path:
    """Open a project in the Godot editor."""
    return launch(binary, name, project=project_file)


def _prune_logs() -> None:
    for old in list_logs()[MAX_LOGS:]:
        try:
            old.unlink()
        except OSError:
            pass
