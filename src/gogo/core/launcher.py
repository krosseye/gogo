import logging
import shutil
import sys
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from godotkit.engine import GodotVersion, utils
from PySide6.QtCore import QCoreApplication, QIODevice, QProcess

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
from gogo.core.test_results import IMPORT_MESSAGE, TestResult, test_result
from gogo.core.test_runners import GDUNIT4, TestRunner

logger = logging.getLogger(__name__)

MAX_LOGS = 30


@dataclass
class _TestRun:
    log_path: Path
    status: TestStatus = TestStatus.RUNNING


_running_tests: dict[Path, _TestRun] = {}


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
    for run in _running_tests.values():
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
    log_path = _log_path(label)
    write_source(log_path, source)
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
    runner: TestRunner,
    version: GodotVersion,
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

    project_dir = project_file.parent
    label = f"{name} ({runner.activity})"
    source = project_source(project_file, name, runner.activity)
    log_path = _log_path(label)
    report_dir = test_report_dir(log_path)
    arguments = runner.arguments(project_dir, version, report_dir)
    write_source(log_path, source)
    with log_path.open("x", encoding="utf-8") as log:
        log.write(f"Running {label}\n\n")
    report_dir.mkdir()

    process = QProcess(QCoreApplication.instance())
    process.setWorkingDirectory(str(project_dir))
    process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
    process.setStandardOutputFile(str(log_path), QIODevice.OpenModeFlag.Append)

    run = _TestRun(log_path)

    def append_log(message: str) -> None:
        with log_path.open("a", encoding="utf-8") as log:
            log.write(f"\n{message}\n")

    def complete(result: TestResult) -> None:
        try:
            append_log(result.summary)
            write_source(log_path, replace(source, test_status=result.status))
        except OSError:
            logger.exception("Could not write test status to %s", log_path)
        finally:
            _running_tests.pop(project_file)
            process.deleteLater()

    def start_runner() -> None:
        run.status = TestStatus.RUNNING
        process.start(str(binary), arguments)

    def failed(error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            program = (
                "dotnet. Install the .NET SDK"
                if run.status is TestStatus.BUILDING
                else "Godot"
            )
            complete(
                TestResult(
                    TestStatus.INCOMPLETE,
                    f"ERROR: Could not start {program}: {process.errorString()}",
                )
            )

    def finished(code: int, status: QProcess.ExitStatus) -> None:
        if run.status is TestStatus.BUILDING:
            if status == QProcess.ExitStatus.NormalExit and code == 0:
                start_runner()
            else:
                complete(
                    TestResult(
                        TestStatus.INCOMPLETE,
                        f"ERROR: Building C# tests failed (exit code {code}). See the build output above.",
                    )
                )
            return
        if status == QProcess.ExitStatus.CrashExit:
            complete(
                TestResult(
                    TestStatus.INCOMPLETE,
                    f"ERROR: Godot exited unexpectedly (exit code {code}).",
                )
            )
            return
        result = test_result(runner, report_dir, log_path, code)
        complete(
            TestResult(
                result.status, f"{result.summary}\nTest runner exited with code {code}."
            )
        )

    process.errorOccurred.connect(failed)
    process.finished.connect(finished)
    _running_tests[project_file] = run
    cs_projects = sorted(project_dir.glob("*.csproj")) if runner is GDUNIT4 else []
    if version.major >= 4 and not any(
        (project_dir / folder / "global_script_class_cache.cfg").is_file()
        for folder in (".godot", "godot")
    ):
        complete(TestResult(TestStatus.INCOMPLETE, IMPORT_MESSAGE))
    elif cs_projects and not version.csharp_enabled:
        complete(
            TestResult(
                TestStatus.INCOMPLETE,
                "Assign a Godot .NET version to build and run the project's C# tests.",
            )
        )
    elif cs_projects:
        solutions = sorted(project_dir.glob("*.sln")) + sorted(
            project_dir.glob("*.slnx")
        )
        build_targets = cs_projects if len(cs_projects) == 1 else solutions
        if len(build_targets) != 1:
            complete(
                TestResult(
                    TestStatus.INCOMPLETE,
                    "The project has multiple C# projects. Provide a single solution to build them.",
                )
            )
        else:
            run.status = TestStatus.BUILDING
            append_log("Building C# tests…")
            process.start(
                "dotnet", ["build", str(build_targets[0]), "--configuration", "Debug"]
            )
    else:
        start_runner()
    _prune_logs()
    return log_path


def _log_path(label: str) -> Path:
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


def _prune_logs() -> None:
    active = {run.log_path for run in _running_tests.values()}
    for old in list_logs()[MAX_LOGS:]:
        if old in active:
            continue
        try:
            old.unlink()
            old.with_suffix(".json").unlink(missing_ok=True)
        except OSError:
            continue
        shutil.rmtree(test_report_dir(old), ignore_errors=True)
