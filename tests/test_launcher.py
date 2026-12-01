import sys
from pathlib import Path

import pytest
from godotkit.engine import GodotVersion
from PySide6.QtCore import QCoreApplication, QDeadlineTimer, QEventLoop, QProcess

from gogo.core import launcher
from gogo.core.log_sessions import TestStatus as Status
from gogo.core.log_sessions import (
    engine_source,
    group_sessions,
    project_source,
    read_session,
    write_source,
)
from gogo.core.test_runners import GDUNIT4, GUT, html_report
from gogo.core.test_runners import TestRunner as Runner

VERSION = GodotVersion(4, 6)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    QCoreApplication.instance() or QCoreApplication([])
    monkeypatch.setattr(launcher.paths, "logs_dir", lambda: tmp_path / "logs")
    file = tmp_path / "project.godot"
    file.touch()
    cache = tmp_path / ".godot" / "global_script_class_cache.cfg"
    cache.parent.mkdir()
    cache.touch()
    return file


def _wait_until_done(project: Path) -> None:
    deadline = QDeadlineTimer(10_000)
    while project.resolve() in launcher._running_tests:
        assert not deadline.hasExpired(), "test run never completed"
        QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)


def _simulate_runner(monkeypatch: pytest.MonkeyPatch, script: str) -> None:
    """Replace Godot with a Python script that gets the report path as argv[1]."""

    def arguments(
        runner: Runner, project_dir: Path, version: GodotVersion, reports: Path
    ):
        report = (
            reports / "report_1" / "results.xml"
            if runner is GDUNIT4
            else reports / "results.xml"
        )
        setup = "import sys; from pathlib import Path; report = Path(sys.argv[1]); "
        return ["-c", setup + script, str(report)]

    monkeypatch.setattr(Runner, "arguments", arguments)


def test_start_tests_logs_exit_code_and_allows_rerun(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _simulate_runner(monkeypatch, "print('ran'); sys.exit(3)")
    log = launcher.start_tests(Path(sys.executable), project, "game", GUT, VERSION)
    assert launcher.test_status(log) is Status.RUNNING
    with pytest.raises(OSError, match="already running"):
        launcher.start_tests(Path(sys.executable), project, "game", GUT, VERSION)
    _wait_until_done(project)

    text = log.read_text(encoding="utf-8")
    assert "ran" in text
    assert text.rstrip().endswith("Test runner exited with code 3.")
    session = read_session(log)
    assert session is not None
    assert session.source.key == project_source(project, "game", "GUT tests").key
    assert session.source.activity == "GUT tests"
    assert launcher.test_status(log) is Status.INCOMPLETE
    launcher.start_tests(Path(sys.executable), project, "game", GUT, VERSION)
    _wait_until_done(project)


def test_start_tests_rejects_missing_binary(project: Path, tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        launcher.start_tests(tmp_path / "missing.exe", project, "game", GUT, VERSION)
    assert launcher._running_tests == {}


@pytest.mark.parametrize(
    ("runner", "code", "xml", "message", "status"),
    [
        (
            GDUNIT4,
            0,
            '<testsuites tests="1"><testsuite><testcase/></testsuite></testsuites>',
            "",
            Status.PASSED,
        ),
        (
            GUT,
            0,
            None,
            "Some GUT class_names have not been imported.",
            Status.INCOMPLETE,
        ),
    ],
)
def test_test_run_status_persists(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    runner: Runner,
    code: int,
    xml: str | None,
    message: str,
    status: Status,
) -> None:
    write = (
        f"report.parent.mkdir(exist_ok=True); report.write_text({xml!r}); "
        if xml
        else ""
    )
    _simulate_runner(
        monkeypatch, f"{write}print({message!r}); raise SystemExit({code})"
    )
    log = launcher.start_tests(Path(sys.executable), project, "game", runner, VERSION)
    _wait_until_done(project)
    session = read_session(log)
    assert session is not None
    assert session.source.test_status is status
    if xml:
        assert runner.report_files(launcher.test_report_dir(log)), "report was kept"


@pytest.mark.parametrize("runner", [GUT, GDUNIT4])
def test_unimported_project_explains_how_to_continue(
    project: Path, monkeypatch: pytest.MonkeyPatch, runner: Runner
) -> None:
    (project.parent / ".godot" / "global_script_class_cache.cfg").unlink()
    _simulate_runner(monkeypatch, "raise AssertionError('Do not start the runner')")
    log = launcher.start_tests(Path(sys.executable), project, "game", runner, VERSION)
    assert launcher.test_status(log) is Status.INCOMPLETE
    assert "Open in Godot to import project files" in log.read_text(encoding="utf-8")


@pytest.mark.parametrize("build_code", [0, 1])
def test_gdunit_csharp_build_precedes_runner(
    project: Path, monkeypatch: pytest.MonkeyPatch, build_code: int
) -> None:
    (project.parent / "Game.csproj").touch()
    xml = '<testsuites tests="1"><testcase/></testsuites>'
    _simulate_runner(
        monkeypatch, f"report.parent.mkdir(exist_ok=True); report.write_text({xml!r})"
    )
    start = QProcess.start
    programs = []

    def start_fixture(process, program, arguments):
        programs.append(program)
        if program == "dotnet":
            assert Path(arguments[1]).name == "Game.csproj"
            return start(
                process,
                sys.executable,
                ["-c", f"print('build output'); raise SystemExit({build_code})"],
            )
        return start(process, program, arguments)

    monkeypatch.setattr(QProcess, "start", start_fixture)
    log = launcher.start_tests(
        Path(sys.executable),
        project,
        "game",
        GDUNIT4,
        GodotVersion(4, 6, csharp_enabled=True),
    )
    assert launcher.test_status(log) is Status.BUILDING
    _wait_until_done(project)
    assert "build output" in log.read_text(encoding="utf-8")
    if build_code == 0:
        assert programs == ["dotnet", sys.executable]
        assert launcher.test_status(log) is Status.PASSED
    else:
        assert programs == ["dotnet"]
        assert launcher.test_status(log) is Status.INCOMPLETE


def test_log_groups_use_project_path_and_keep_timestamp_order(project: Path) -> None:
    logs = launcher.paths.logs_dir()
    logs.mkdir()
    earlier_test = logs / "20261021-140000-000005 Game (GUT tests).log"
    editor = logs / "20261021-140000-000010 Game.log"
    tests = logs / "20261022-140000-000020 Game (GdUnit4 tests).log"
    engine = logs / "20261020-140000-000010 Godot 4.6.stable.log"
    for path in (earlier_test, editor, tests, engine):
        path.touch()
    write_source(earlier_test, project_source(project, "Game", "GUT tests"))
    write_source(editor, project_source(project, "Game", "Editor"))
    write_source(tests, project_source(project, "Game", "GdUnit4 tests"))
    write_source(engine, engine_source("4.6.stable"))

    groups = group_sessions(launcher.list_logs())
    project_logs = groups["project", str(project.resolve())]
    assert [log.path for log in project_logs] == [tests, editor, earlier_test]
    assert [log.source.activity for log in project_logs] == [
        "GdUnit4 tests",
        "Editor",
        "GUT tests",
    ]
    assert groups["engine", "4.6.stable"][0].path == engine

    other_project = project.parent / "other" / "project.godot"
    write_source(editor, project_source(other_project, "Game", "Editor"))
    groups = group_sessions(launcher.list_logs())
    assert len(groups) == 3
    assert [log.path for log in groups["project", str(other_project.resolve())]] == [
        editor
    ]


def test_pruning_removes_metadata_and_reports(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    logs = launcher.paths.logs_dir()
    logs.mkdir()
    old = logs / "20261021-140000-000001 Game.log"
    new = logs / "20261022-140000-000001 Game.log"
    unmanaged = logs / "unmanaged.log"
    unmanaged.touch()
    for path in (old, new):
        path.touch()
        write_source(path, project_source(project, "Game", "Editor"))
        page = launcher.test_report_dir(path) / "report_1" / "index.html"
        page.parent.mkdir(parents=True)
        page.touch()
    monkeypatch.setattr(launcher, "MAX_LOGS", 1)

    launcher._prune_logs()

    assert launcher.list_logs() == [new]
    assert not old.with_suffix(".json").exists()
    assert not launcher.test_report_dir(old).exists()
    assert new.with_suffix(".json").is_file()
    assert html_report(launcher.test_report_dir(new)) == page
    assert unmanaged.is_file()
