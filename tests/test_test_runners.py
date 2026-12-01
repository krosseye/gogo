import json
from pathlib import Path

import pytest
from godotkit.engine import GodotVersion

from gogo.core import test_runners


@pytest.mark.parametrize(
    ("config_name", "data", "runner"),
    [
        (".gutconfig.json", {"dirs": ["res://test"]}, test_runners.GUT),
        (".gutconfig.json", {"tests": ["res://test/example.gd"]}, test_runners.GUT),
        ("GdUnitRunner.cfg", {"included": {"res://test/": []}}, test_runners.GDUNIT4),
    ],
)
def test_runner_requires_addon_and_test_selection(
    tmp_path: Path, config_name: str, data: dict, runner: test_runners.TestRunner
) -> None:
    config = tmp_path / config_name
    config.write_text(json.dumps(data), encoding="utf-8")
    assert test_runners.configured_runners(tmp_path) == []

    script = tmp_path / runner.script
    script.parent.mkdir(parents=True)
    script.touch()
    assert test_runners.configured_runners(tmp_path) == [runner]

    for invalid in ("{}", "[]", "{"):
        config.write_text(invalid, encoding="utf-8")
        assert test_runners.configured_runners(tmp_path) == []


def test_runner_arguments_use_project_directory(tmp_path: Path) -> None:
    version = GodotVersion(4, 6)
    project_dir = tmp_path / "With spaces"
    assert test_runners.GUT.arguments(project_dir, version) == [
        "--headless",
        "--path",
        str(project_dir),
        "-s",
        "res://addons/gut/gut_cmdln.gd",
        "-gexit",
    ]
    assert "--headless" not in test_runners.GUT.arguments(
        project_dir, GodotVersion(3, 6)
    )
    assert test_runners.GDUNIT4.arguments(project_dir, version) == [
        "--path",
        str(project_dir),
        "-d",
        "--remote-debug",
        "tcp://127.0.0.1:0",
        "-s",
        "res://addons/gdUnit4/bin/GdUnitCmdTool.gd",
        "-conf",
        "GdUnitRunner.cfg",
        "-c",
    ]
