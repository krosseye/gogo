import re

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QColor, QFont, QPalette, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import QPlainTextEdit

from gogo.core.test_runners import GDUNIT4, GUT
from gogo.ui.tabs.console_links import log_links, utf16_length

_GUT_ACTIVITY = GUT.activity
_GDUNIT_ACTIVITY = GDUNIT4.activity

ERROR_RE = re.compile(r"^\s*(?:(?:USER |SCRIPT )?ERROR\b|\[ERROR\])")
WARNING_RE = re.compile(r"^\s*(?:(?:USER |SCRIPT )?WARNING\b|\[WARN(?:ING)?\])")
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_COLUMN_RE = re.compile(r"\x1b\[\d+G")
_STACK_RE = re.compile(r"^\s+(?:at(?::|\s)|GDScript backtrace\b|\[\d+\])")

_GUT_TAG_RE = re.compile(
    r"^\s*\[(?P<status>Passed|Failed|Skipped|Pending|Risky)\]", re.IGNORECASE
)
_GUT_SUMMARY_RE = re.compile(
    r"^\s*----\s+(?:All tests (?P<passed>passed)!|"
    r"(?P<count>\d+ (?P<status>failing|pending/risky) tests\.?))\s+----\s*$",
    re.IGNORECASE,
)
_GUT_COUNT_RE = re.compile(
    r"^\s*(?P<count>(?P<passed>\d+)/(?P<total>\d+) passed\.)\s*$"
)
_GDUNIT_STATUS_RE = re.compile(
    r"^\s*(?:.+ > .+?|Statistics: .+?)\s+"
    r"(?P<status>PASSED|FAILED|SKIPPED|FLAKY|WARNING)"
    r"(?: \((?:retry \d+|\d+ retries)\))?(?: \d+(?:h|min|ms|s))+\s*$"
)
_GDUNIT_TOTALS_RE = re.compile(
    r"^\s*(?:Statistics|Overall Summary):\s+\d+ test cases \|"
)
_GDUNIT_COUNT_RE = re.compile(
    r"(?<=\| )[1-9]\d* (?P<status>errors|failures|flaky|skipped|orphans)(?= \|)"
)
_GDUNIT_SKIPPED_RE = re.compile(
    r"^\s*Executed test (?:cases|suites)\s*:\s*\(\d+/\d+\), "
    r"(?P<count>[1-9]\d* skipped)\s*$"
)
_RUN_SUMMARY_RE = re.compile(
    r"^(?:(?P<passed>[1-9]\d* tests passed\.)(?: (?P<partial_skip>[1-9]\d* skipped\.)| 0 skipped\.)"
    r"|(?P<failed>[1-9]\d* of \d+ tests failed\.)"
    r"|(?P<all_skipped>All [1-9]\d* tests were skipped\.))$"
)


def _log_format(
    palette: QPalette, light_theme: str, dark_theme: str, *, bold: bool = False
) -> QTextCharFormat:
    dark = palette.color(QPalette.ColorRole.Base).lightness() < 128
    fmt = QTextCharFormat()
    fmt.setForeground(QColor(dark_theme if dark else light_theme))
    if bold:
        fmt.setFontWeight(QFont.Weight.Bold)
    return fmt


class GodotLogHighlighter(QSyntaxHighlighter):
    """Highlight engine diagnostics and the selected test runner's result markers."""

    def __init__(self, output: QPlainTextEdit) -> None:
        super().__init__(output.document())
        self._activity = ""
        self._update_formats(output.palette())
        output.installEventFilter(self)

    def set_activity(self, activity: str) -> None:
        self._activity = activity

    def plain_text(self, line: str) -> str:
        if self._activity == _GDUNIT_ACTIVITY:
            line = _COLUMN_RE.sub(" ", line)
        return _ANSI_RE.sub("", line).rstrip("\r")

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if isinstance(watched, QPlainTextEdit) and event.type() in (
            QEvent.Type.PaletteChange,
            QEvent.Type.StyleChange,
        ):
            self._update_formats(watched.palette())
            self.rehighlight()
        return super().eventFilter(watched, event)

    def _update_formats(self, palette: QPalette) -> None:
        self._error = _log_format(palette, "#a61e28", "#ff969f", bold=True)
        self._warning = _log_format(palette, "#805000", "#ffca72")
        self._passed = _log_format(palette, "#21643c", "#87dba4")
        self._stack = _log_format(palette, "#596573", "#abb7c7")
        self._link = _log_format(palette, "#1755a6", "#8abaff")
        self._link.setFontUnderline(True)

    def highlightBlock(self, text: str) -> None:
        if ERROR_RE.match(text):
            self._highlight(text, 0, len(text), self._error)
        elif WARNING_RE.match(text):
            self._highlight(text, 0, len(text), self._warning)
        elif _STACK_RE.match(text):
            self._highlight(text, 0, len(text), self._stack)

        if self._activity == _GUT_ACTIVITY:
            self._highlight_gut_results(text)
        elif self._activity == _GDUNIT_ACTIVITY:
            self._highlight_gdunit_results(text)
        if self._activity in (_GUT_ACTIVITY, _GDUNIT_ACTIVITY):
            self._highlight_run_summary(text)

        for link in log_links(text):
            self._highlight(text, link.start, link.end, self._link)

    def _highlight_gut_results(self, text: str) -> None:
        if outcome := _GUT_TAG_RE.match(text):
            self._highlight(
                text, *outcome.span("status"), self._outcome_format(outcome["status"])
            )
        elif summary := _GUT_SUMMARY_RE.match(text):
            if summary["passed"]:
                self._highlight(text, *summary.span("passed"), self._passed)
            else:
                self._highlight(
                    text,
                    *summary.span("count"),
                    self._outcome_format(summary["status"]),
                )
        elif (count := _GUT_COUNT_RE.match(text)) and count["total"] != "0":
            fmt = self._passed if count["passed"] == count["total"] else self._warning
            self._highlight(text, *count.span("count"), fmt)

    def _highlight_gdunit_results(self, text: str) -> None:
        if outcome := _GDUNIT_STATUS_RE.match(text):
            self._highlight(
                text, *outcome.span("status"), self._outcome_format(outcome["status"])
            )
        if _GDUNIT_TOTALS_RE.match(text):
            for count in _GDUNIT_COUNT_RE.finditer(text):
                self._highlight(
                    text, *count.span(), self._outcome_format(count["status"])
                )
        elif skipped := _GDUNIT_SKIPPED_RE.match(text):
            self._highlight(text, *skipped.span("count"), self._warning)

    def _highlight_run_summary(self, text: str) -> None:
        if summary := _RUN_SUMMARY_RE.fullmatch(text):
            for label, fmt in (
                ("passed", self._passed),
                ("failed", self._error),
                ("partial_skip", self._warning),
                ("all_skipped", self._warning),
            ):
                if summary[label]:
                    self._highlight(text, *summary.span(label), fmt)

    def _outcome_format(self, status: str) -> QTextCharFormat:
        status = status.lower()
        if status == "passed":
            return self._passed
        if status in ("failed", "failing", "errors", "failures"):
            return self._error
        return self._warning

    def _highlight(self, text: str, start: int, end: int, fmt: QTextCharFormat) -> None:
        position = utf16_length(text[:start])
        length = utf16_length(text[start:end])
        self.setFormat(position, length, fmt)
