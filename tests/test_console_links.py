from pathlib import Path

import pytest
from PySide6.QtCore import QUrl

from gogo.ui.tabs.console_links import link_url, log_links


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("See (https://example.test/a_(b)), please", "https://example.test/a_(b)"),
        ("at: run (res://tests/example.gd:42)", "res://tests/example.gd:42"),
        ("at: res://tests/test space.gd:42:8", "res://tests/test space.gd:42:8"),
        ('Open "C:/Project Name/asset.gd".', "C:/Project Name/asset.gd"),
        ("Executed test cases: (15/15)", None),
    ],
)
def test_log_link_spans(line: str, expected: str | None) -> None:
    links = list(log_links(line))
    if expected is None:
        assert links == []
    else:
        (link,) = links
        assert line[link.start : link.end] == link.text == expected


def test_link_paths_resolve_against_the_selected_project(tmp_path: Path) -> None:
    project_dir = tmp_path / "With spaces"
    source = project_dir / "test fixture.gd"
    file_url = QUrl.fromLocalFile(str(source))
    for text in (
        "res://test fixture.gd:42:8",
        "./test fixture.gd",
        file_url.toString(QUrl.ComponentFormattingOption.FullyEncoded),
    ):
        resolved = link_url(text, project_dir)
        assert resolved is not None
        assert Path(resolved.toLocalFile()) == source
    assert link_url("res://test fixture.gd:42", None) is None


def test_unquoted_report_path_with_spaces_and_parentheses() -> None:
    report = (
        "C:/Users/Test User/AppData/Local/Killian W (krosseye)/GoGo/logs/"
        "20261201-173224-485800 OnEDS (GUT tests)/results.xml"
    )
    line = f"Results saved to {report}"

    (link,) = log_links(line)

    assert link.text == report
    assert line[link.start : link.end] == report
