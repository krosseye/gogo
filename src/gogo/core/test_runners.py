import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from godotkit.engine import GodotVersion


@dataclass(frozen=True)
class TestRunner:
    name: str
    script: str
    options: tuple[str, ...]
    engine_options: tuple[str, ...] = ()

    def arguments(self, project_dir: Path, version: GodotVersion) -> list[str]:
        mode = ["--headless"] if self is GUT and version.major >= 4 else []
        return [
            *mode,
            "--path",
            str(project_dir),
            *self.engine_options,
            "-s",
            f"res://{self.script}",
            *self.options,
        ]


GUT = TestRunner("GUT", "addons/gut/gut_cmdln.gd", ("-gexit",))
GDUNIT4 = TestRunner(
    "GdUnit4",
    "addons/gdUnit4/bin/GdUnitCmdTool.gd",
    ("-conf", "GdUnitRunner.cfg", "-c"),
    ("-d", "--remote-debug", "tcp://127.0.0.1:0"),
)


def _read_config(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def configured_runners(project_dir: Path) -> list[TestRunner]:
    """Find installed runners with test selections in their standard config files."""
    runners = []
    if (project_dir / GUT.script).is_file():
        config = _read_config(project_dir / ".gutconfig.json")
        for key in ("dirs", "tests"):
            paths = config.get(key)
            if isinstance(paths, list) and any(
                isinstance(path, str) and path.strip() for path in paths
            ):
                runners.append(GUT)
                break

    if (project_dir / GDUNIT4.script).is_file():
        config = _read_config(project_dir / "GdUnitRunner.cfg")
        included = config.get("included")
        if isinstance(included, dict) and any(path.strip() for path in included):
            runners.append(GDUNIT4)
    return runners
