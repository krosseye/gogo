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
        (
            "addons/gdUnit4/GdUnitRunner.cfg",
            {"version": "5.0", "tests": [{"name": "test_example"}]},
            test_runners.GDUNIT4,
        ),
    ],
)
def test_runner_requires_addon_and_test_selection(
    tmp_path: Path, config_name: str, data: dict, runner: test_runners.TestRunner
) -> None:
    config = tmp_path / config_name
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps(data), encoding="utf-8")
    assert test_runners.configured_runners(tmp_path) == []

    script = tmp_path / runner.script
    script.parent.mkdir(parents=True, exist_ok=True)
    script.touch()
    assert test_runners.configured_runners(tmp_path) == [runner]

    for invalid in ("{}", "[]", "{"):
        config.write_text(invalid, encoding="utf-8")
        assert test_runners.configured_runners(tmp_path) == []


def test_runner_arguments_use_project_directory(tmp_path: Path) -> None:
    version = GodotVersion(4, 6)
    project_dir = tmp_path / "With spaces"
    project_dir.mkdir()
    (project_dir / "GdUnitRunner.cfg").write_text('{"tests":[{"name":"test_example"}]}')
    report_dir = tmp_path / "report output"
    assert test_runners.GUT.arguments(project_dir, version, report_dir) == [
        "--headless",
        "--path",
        str(project_dir),
        "-s",
        "res://addons/gut/gut_cmdln.gd",
        "-gexit",
        f"-gjunit_xml_file={(report_dir / 'results.xml').as_posix()}",
    ]
    assert "--headless" not in test_runners.GUT.arguments(
        project_dir, GodotVersion(3, 6), report_dir
    )
    assert test_runners.GDUNIT4.arguments(project_dir, version, report_dir) == [
        "--path",
        str(project_dir),
        "-d",
        "--remote-debug",
        "tcp://127.0.0.1:0",
        "-s",
        "res://addons/gdUnit4/bin/GdUnitCmdTool.gd",
        "-c",
        "-conf",
        "res://GdUnitRunner.cfg",
        "-rd",
        report_dir.as_posix(),
    ]
