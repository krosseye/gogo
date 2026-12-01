import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QDeadlineTimer, QEventLoop

from gogo.core import launcher
from gogo.core.log_sessions import (
    engine_source,
    group_sessions,
    project_source,
    read_session,
    write_source,
)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    QCoreApplication.instance() or QCoreApplication([])
    monkeypatch.setattr(launcher.paths, "logs_dir", lambda: tmp_path / "logs")
    file = tmp_path / "project.godot"
    file.touch()
    return file


def _wait_until_done(project: Path) -> None:
    deadline = QDeadlineTimer(10_000)
    while project.resolve() in launcher._running_tests:
        assert not deadline.hasExpired(), "test run never completed"
        QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)


def test_start_tests_logs_exit_code_and_allows_rerun(project: Path) -> None:
    args = ["-c", "import sys; print('ran'); sys.exit(3)"]
    log = launcher.start_tests(
        Path(sys.executable), project, "game", args, runner_name="GUT"
    )
    with pytest.raises(OSError, match="already running"):
        launcher.start_tests(
            Path(sys.executable), project, "game", args, runner_name="GUT"
        )
    _wait_until_done(project)

    text = log.read_text(encoding="utf-8")
    assert "ran" in text
    assert text.rstrip().endswith("Test runner exited with code 3.")
    session = read_session(log)
    assert session is not None
    assert session.source == project_source(project, "game", "GUT tests")
    launcher.start_tests(Path(sys.executable), project, "game", args, runner_name="GUT")
    _wait_until_done(project)


def test_start_tests_rejects_missing_binary(project: Path, tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        launcher.start_tests(
            tmp_path / "missing.exe", project, "game", [], runner_name="GUT"
        )
    assert launcher._running_tests == {}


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


def test_pruning_removes_grouping_metadata(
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
    monkeypatch.setattr(launcher, "MAX_LOGS", 1)

    launcher._prune_logs()

    assert launcher.list_logs() == [new]
    assert not old.with_suffix(".json").exists()
    assert new.with_suffix(".json").is_file()
    assert unmanaged.is_file()
