from pathlib import Path

import pytest

from gogo.core.log_sessions import TestStatus as Status
from gogo.core.test_results import test_result as read_result
from gogo.core.test_runners import GDUNIT4, GUT
from gogo.core.test_runners import TestRunner as Runner
from gogo.ui.tabs.console_highlighting import _RUN_SUMMARY_RE


def _report(report_dir: Path, runner: Runner, xml: str) -> None:
    path = report_dir / ("report_1/results.xml" if runner is GDUNIT4 else "results.xml")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(xml, encoding="utf-8")


@pytest.mark.parametrize(
    ("runner", "code", "xml", "log", "status"),
    [
        (GUT, 0, '<testsuite tests="1"><testcase/></testsuite>', "", Status.PASSED),
        (
            GUT,
            1,
            '<testsuite tests="1"><testcase><failure/></testcase></testsuite>',
            "",
            Status.FAILED,
        ),
        (
            GDUNIT4,
            100,
            '<testsuites tests="1"><testcase><error/></testcase></testsuites>',
            "",
            Status.FAILED,
        ),
        (
            GDUNIT4,
            101,
            '<testsuite tests="1"><testcase/></testsuite>',
            "",
            Status.WARNINGS,
        ),
        (GUT, 0, '<testsuites tests="0"/>', "", Status.NO_TESTS),
        (
            GUT,
            0,
            '<testsuite tests="1"><testcase><skipped/></testcase></testsuite>',
            "",
            Status.SKIPPED,
        ),
        (GUT, 0, '<testsuite tests="2"><testcase/></testsuite>', "", Status.INCOMPLETE),
        (GDUNIT4, 0, None, "No test cases found, abort test run!", Status.NO_TESTS),
        (GDUNIT4, 0, None, "", Status.INCOMPLETE),
    ],
)
def test_result_status(
    tmp_path: Path,
    runner: Runner,
    code: int,
    xml: str | None,
    log: str,
    status: Status,
) -> None:
    report_dir = tmp_path / "reports"
    report_dir.mkdir()
    if xml:
        _report(report_dir, runner, xml)
    log_path = tmp_path / "run.log"
    log_path.write_text(log, encoding="utf-8")
    assert read_result(runner, report_dir, log_path, code).status is status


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
    _report(tmp_path, GUT, f'<testsuite tests="{count}">{cases}</testsuite>')
    summary = read_result(GUT, tmp_path, tmp_path / "missing.log", 0).summary
    assert _RUN_SUMMARY_RE.fullmatch(summary), summary
