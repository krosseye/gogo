import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from godotkit.engine import utils
from typer.testing import CliRunner

from gogo.cli.core import app
from gogo.core import launcher, paths, projects
from gogo.core.log_sessions import read_session

runner = CliRunner()
VERSION = "4.6.stable"


@pytest.fixture
def project_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(paths, "data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths, "versions_dir", paths.default_versions_dir)
    folder = tmp_path / "Game [prototype]"
    folder.mkdir()
    project = folder / "project.godot"
    project.write_text('[application]\nconfig/name="Example Game"\n', encoding="utf-8")
    projects.add(project)
    return project


def test_list_projects_uses_the_shared_registry(project_file: Path) -> None:
    projects.set_favourite(project_file, True)
    result = runner.invoke(app, ["project", "list", "--json"])

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {
        "projects": [
            {
                "path": str(project_file.parent.resolve()),
                "favourite": True,
                "last_opened": None,
            }
        ]
    }
    result = runner.invoke(app, ["project", "list"], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    assert project_file.parent.name in result.stdout


@pytest.mark.parametrize("use_folder", [True, False])
def test_open_uses_the_pinned_engine_and_records_activity(
    project_file: Path, monkeypatch: pytest.MonkeyPatch, use_folder: bool
) -> None:
    project_file.with_name(".godot-version").write_text(VERSION, encoding="utf-8")
    engine_dir = paths.versions_dir() / VERSION
    engine_dir.mkdir(parents=True)
    binary = engine_dir / "Godot"
    binary.touch()
    find_binary = Mock(return_value=binary)
    monkeypatch.setattr(utils, "find_binary", find_binary)

    def launch(command: list[str], *, output: Path) -> None:
        assert command == [
            str(binary),
            "--path",
            str(project_file.parent.resolve()),
            "--editor",
        ]
        output.write_text("Editor started", encoding="utf-8")

    monkeypatch.setattr(utils, "launch_daemon_command", launch)
    path = project_file.parent if use_folder else project_file
    result = runner.invoke(app, ["project", "open", str(path)])

    assert result.exit_code == 0, result.output
    find_binary.assert_called_once_with(engine_dir)
    [log] = launcher.list_logs()
    assert str(log) in result.stdout
    session = read_session(log)
    assert session is not None
    assert session.source.identity == str(project_file.resolve())
    assert session.source.name == "Example Game"
    [entry] = projects.load()
    assert entry.last_opened is not None


def test_open_requires_registration(project_file: Path) -> None:
    projects.remove(project_file)
    result = runner.invoke(app, ["project", "open", str(project_file)])

    assert result.exit_code == 1, result.output
    assert "Project isn't registered" in result.stderr


@pytest.mark.parametrize(
    ("pin", "message"),
    [
        (None, "no pinned engine version"),
        ("invalid", "Couldn't read the engine pin"),
        (VERSION, f"Godot {VERSION} isn't installed"),
    ],
)
def test_open_fails_without_a_usable_pin(
    project_file: Path, pin: str | None, message: str
) -> None:
    if pin is not None:
        project_file.with_name(".godot-version").write_text(pin, encoding="utf-8")
    result = runner.invoke(app, ["project", "open", str(project_file)])

    assert result.exit_code == 1, result.output
    assert message in result.stderr
    [entry] = projects.load()
    assert entry.last_opened is None
    assert launcher.list_logs() == []
