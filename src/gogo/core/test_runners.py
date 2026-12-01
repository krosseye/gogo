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

    @property
    def activity(self) -> str:
        """How a run of this runner is labelled in logs and the console."""
        return f"{self.name} tests"

    def arguments(
        self, project_dir: Path, version: GodotVersion, report_dir: Path
    ) -> list[str]:
        mode = ["--headless"] if self is GUT and version.major >= 4 else []
        if self is GUT:
            report_options = [
                f"-gjunit_xml_file={(report_dir / 'results.xml').as_posix()}"
            ]
        else:
            config = _gdunit_config(project_dir)
            if config is None:
                raise ValueError("Select tests in GdUnit4 before running them.")
            report_options = [
                "-conf",
                f"res://{config.relative_to(project_dir).as_posix()}",
                "-rd",
                report_dir.as_posix(),
            ]
        return [
            *mode,
            "--path",
            str(project_dir),
            *self.engine_options,
            "-s",
            f"res://{self.script}",
            *self.options,
            *report_options,
        ]

    def report_files(self, report_dir: Path) -> list[Path]:
        pattern = "*.xml" if self is GUT else "report_*/results.xml"
        return sorted(report_dir.glob(pattern))


def html_report(report_dir: Path) -> Path | None:
    """GdUnit4's HTML report page; GUT only writes JUnit XML."""
    return next(iter(sorted(report_dir.glob("report_*/index.html"))), None)


GUT = TestRunner("GUT", "addons/gut/gut_cmdln.gd", ("-gexit",))
GDUNIT4 = TestRunner(
    "GdUnit4",
    "addons/gdUnit4/bin/GdUnitCmdTool.gd",
    ("-c",),
    ("-d", "--remote-debug", "tcp://127.0.0.1:0"),
)


def _read_config(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _gdunit_config(project_dir: Path) -> Path | None:
    for relative in ("GdUnitRunner.cfg", "addons/gdUnit4/GdUnitRunner.cfg"):
        path = project_dir / relative
        config = _read_config(path)
        tests = config.get("tests")
        included = config.get("included")
        if isinstance(tests, list) and any(
            isinstance(test, dict) and test for test in tests
        ):
            return path
        if isinstance(included, dict) and any(path.strip() for path in included):
            return path
    return None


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

    if (project_dir / GDUNIT4.script).is_file() and _gdunit_config(project_dir):
        runners.append(GDUNIT4)
    return runners
