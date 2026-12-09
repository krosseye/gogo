from pathlib import Path

import pytest

from gogo.core import launcher, paths
from gogo.core.log_sessions import (
    engine_source,
    group_sessions,
    project_source,
    write_source,
)
from gogo.core.test_runners import html_report


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(paths, "logs_dir", lambda: tmp_path / "logs")
    return tmp_path / "project.godot"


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

    launcher.prune_logs()

    assert launcher.list_logs() == [new]
    assert not old.with_suffix(".json").exists()
    assert not launcher.test_report_dir(old).exists()
    assert new.with_suffix(".json").is_file()
    assert html_report(launcher.test_report_dir(new)) == page
    assert unmanaged.is_file()
