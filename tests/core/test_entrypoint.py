import json
import subprocess
import sys
from pathlib import Path

import pytest

WITHOUT_GUI = """
import importlib.abc
import sys

class WithoutGui(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in {"PySide6", "kq_icon_engine", "mistune"}:
            raise ModuleNotFoundError(f"No module named {fullname!r}", name=fullname)

sys.meta_path.insert(0, WithoutGui())
"""
RUN_GOGO = "import runpy; runpy.run_module('gogo', run_name='__main__')"


def test_core_and_cli_import_without_gui() -> None:
    import_modules = """
from importlib import import_module
from pkgutil import walk_packages

from gogo import cli, core

for package in (cli, core):
    for module in walk_packages(package.__path__, package.__name__ + "."):
        import_module(module.name)
"""
    result = subprocess.run(
        [sys.executable, "-c", WITHOUT_GUI + import_modules],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("command", ["engine", "project"])
def test_cli_runs_without_gui(tmp_path: Path, command: str) -> None:
    use_temp_data = """
from pathlib import Path
from gogo.core import paths

data_dir = Path(sys.argv.pop(1))
paths.data_dir = lambda: data_dir
"""
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            WITHOUT_GUI + use_temp_data + RUN_GOGO,
            str(tmp_path),
            command,
            "list",
            "--json",
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {f"{command}s": []}


def test_no_arguments_explains_how_to_use_cli_without_gui() -> None:
    result = subprocess.run(
        [sys.executable, "-c", WITHOUT_GUI + RUN_GOGO],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 1
    assert "gui extra" in result.stderr
    assert "gogo --help" in result.stderr
