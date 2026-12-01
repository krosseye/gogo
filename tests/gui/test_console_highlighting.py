from pathlib import Path

import pytest

from gogo.core.test_results import test_result as read_result
from gogo.core.test_runners import GUT
from gogo.ui.tabs.console_highlighting import _RUN_SUMMARY_RE


@pytest.mark.parametrize(
    "cases",
    [
        "<testcase/><testcase><skipped/></testcase>",
        "<testcase><failure/></testcase><testcase/>",
        "<testcase><skipped/></testcase>",
    ],
)
def test_console_highlights_every_run_summary(tmp_path: Path, cases: str) -> None:
    count = cases.count("<testcase")
    (tmp_path / "results.xml").write_text(
        f'<testsuite tests="{count}">{cases}</testsuite>', encoding="utf-8"
    )
    summary = read_result(GUT, tmp_path, tmp_path / "missing.log", 0).summary
    assert _RUN_SUMMARY_RE.fullmatch(summary), summary
