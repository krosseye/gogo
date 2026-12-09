import logging
import sys
from dataclasses import replace
from pathlib import Path

from godotkit.engine import GodotVersion
from PySide6.QtCore import QCoreApplication, QIODevice, QProcess

from gogo.core.launcher import (
    TestRun,
    log_path_for,
    prune_logs,
    running_tests,
    test_report_dir,
)
from gogo.core.log_sessions import TestStatus, project_source, write_source
from gogo.core.test_results import IMPORT_MESSAGE, TestResult, test_result
from gogo.core.test_runners import GDUNIT4, TestRunner

logger = logging.getLogger(__name__)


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
    if project_file in running_tests:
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
    log_path = log_path_for(label)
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

    run = TestRun(log_path)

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
            running_tests.pop(project_file)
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
    running_tests[project_file] = run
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
    prune_logs()
    return log_path
