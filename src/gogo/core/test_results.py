import re
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from gogo.core.log_sessions import TestStatus
from gogo.core.test_runners import GDUNIT4, GUT, TestRunner

_ANSI = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")
IMPORT_MESSAGE = "Open in Godot to import project files, then run tests again."


@dataclass(frozen=True)
class TestResult:
    status: TestStatus
    summary: str


def _read_counts(path: Path) -> tuple[int, int, int] | None:
    try:
        root = ElementTree.parse(path).getroot()
        if root.tag not in ("testsuite", "testsuites") or "tests" not in root.attrib:
            return None
        cases = list(root.iter("testcase"))
        tests = int(root.attrib["tests"])
        failed = max(
            int(root.get("failures", "0")) + int(root.get("errors", "0")),
            sum(
                case.find("failure") is not None or case.find("error") is not None
                for case in cases
            ),
        )
        skipped = max(
            int(root.get("skipped", "0")),
            sum(case.find("skipped") is not None for case in cases),
        )
        if (
            min(tests, failed, skipped) < 0
            or failed + skipped > tests
            or len(cases) != tests
        ):
            return None
        return tests, failed, skipped
    except (OSError, ValueError, ElementTree.ParseError):
        return None


def test_result(
    runner: TestRunner, report_dir: Path, log_path: Path, code: int
) -> TestResult:
    reports = runner.report_files(report_dir)
    counts = _read_counts(reports[0]) if len(reports) == 1 else None
    if counts is None:
        try:
            with log_path.open("rb") as log:
                log.seek(max(0, log_path.stat().st_size - 32768))
                tail = _ANSI.sub(b"", log.read()).lower()
        except OSError:
            tail = b""
        if runner is GUT and b"class_names have not been imported" in tail:
            return TestResult(TestStatus.INCOMPLETE, IMPORT_MESSAGE)
        empty_message = (
            b"nothing was run."
            if runner is GUT
            else b"no test cases found, abort test run!"
        )
        if code == 0 and empty_message in tail:
            return TestResult(
                TestStatus.NO_TESTS, "No tests found. Check the configured test paths."
            )
        return TestResult(
            TestStatus.INCOMPLETE,
            "The runner produced no usable JUnit report. See the output above.",
        )

    tests, failed, skipped = counts
    if failed:
        return TestResult(TestStatus.FAILED, f"{failed} of {tests} tests failed.")
    if code not in (0, 101) or (code == 101 and runner is not GDUNIT4):
        return TestResult(
            TestStatus.INCOMPLETE, "The runner reported an error. See the output above."
        )
    if tests == 0:
        return TestResult(
            TestStatus.NO_TESTS, "No tests found. Check the configured test paths."
        )
    if tests == skipped:
        return TestResult(TestStatus.SKIPPED, f"All {tests} tests were skipped.")
    status = TestStatus.WARNINGS if code == 101 else TestStatus.PASSED
    return TestResult(status, f"{tests - skipped} tests passed. {skipped} skipped.")
