import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QDeadlineTimer, QEventLoop

from gogo.core import launcher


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
    log = launcher.start_tests(Path(sys.executable), project, "game", args)
    with pytest.raises(OSError, match="already running"):
        launcher.start_tests(Path(sys.executable), project, "game", args)
    _wait_until_done(project)

    text = log.read_text(encoding="utf-8")
    assert "ran" in text
    assert text.rstrip().endswith("Test runner exited with code 3.")
    launcher.start_tests(Path(sys.executable), project, "game", args)
    _wait_until_done(project)


def test_start_tests_rejects_missing_binary(project: Path, tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        launcher.start_tests(tmp_path / "missing.exe", project, "game", [])
    assert launcher._running_tests == {}
