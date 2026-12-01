import codecs
import re
from collections import Counter, deque
from pathlib import Path

from kq_icon_engine import IconStyle, KQIcon
from PySide6.QtCore import QSignalBlocker, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QFontDatabase,
    QKeySequence,
    QShortcut,
    QSyntaxHighlighter,
    QTextCharFormat,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from gogo.core import launcher, paths
from gogo.core.log_sessions import group_sessions
from gogo.ui.components.search_bar import SearchBarWidget

POLL_INTERVAL_MS = 500
MAX_LINES = 20_000

ERROR_RE = re.compile(r"^\s*(USER |SCRIPT )?ERROR\b")
WARNING_RE = re.compile(r"^\s*(USER |SCRIPT )?WARNING\b")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def _fmt(color: QColor, bold: bool = False) -> QTextCharFormat:
    fmt = QTextCharFormat()
    fmt.setForeground(color)
    if bold:
        fmt.setFontWeight(QFont.Weight.Bold)
    return fmt


class GodotLogHighlighter(QSyntaxHighlighter):
    """Colours Godot's ERROR / WARNING lines and their backtrace context."""

    RULES = (
        (re.compile(r"^\s*(USER |SCRIPT )?ERROR\b.*"), _fmt(QColor(220, 38, 38), True)),
        (re.compile(r"^\s*(USER |SCRIPT )?WARNING\b.*"), _fmt(QColor(217, 119, 6))),
        (
            re.compile(r"^\s+(at:|GDScript backtrace|\[\d+\]).*"),
            _fmt(QColor(128, 128, 128)),
        ),
        (re.compile(r"https?://\S+"), _fmt(QColor(59, 130, 246))),
    )

    def highlightBlock(self, text: str) -> None:
        for pattern, fmt in self.RULES:
            for match in pattern.finditer(text):
                self.setFormat(match.start(), match.end() - match.start(), fmt)


class ConsoleTabContent(QWidget):
    """Tails the engine log of the selected launch session."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._log_path: Path | None = None
        self._offset = 0
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._partial = ""
        self._lines: deque[str] = deque(maxlen=MAX_LINES)
        self._known_logs: list[Path] = []
        self._session_items: dict[Path, QTreeWidgetItem] = {}
        self._group_items: dict[tuple[str, str], QTreeWidgetItem] = {}
        self._filter = ""

        self._build_ui()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        self._timer.start(POLL_INTERVAL_MS)
        self._poll()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.filter_input = SearchBarWidget(self)
        self.filter_input.search_bar.setPlaceholderText("Filter output")
        self.filter_input.search_text_changed.connect(self._set_filter)
        QShortcut(
            QKeySequence.StandardKey.Find, self, self.filter_input.search_bar.setFocus
        )
        layout.addWidget(self.filter_input)

        self.output = QPlainTextEdit(readOnly=True)
        self.output.setFont(
            QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        )
        self.output.setMaximumBlockCount(MAX_LINES)
        self.output.setPlaceholderText(
            "Open a project or engine, or run project tests, to see the output here."
        )
        self.highlighter = GodotLogHighlighter(self.output.document())
        layout.addWidget(self.output)

        stats = QHBoxLayout()
        self.stats_label = QLabel()
        stats.addWidget(self.stats_label)
        stats.addStretch()
        layout.addLayout(stats)

        self.session_button = QPushButton("No sessions yet")
        self.session_button.setAccessibleName("Log sessions")
        self.session_button.setFixedHeight(32)
        self.session_button.setMaximumWidth(250)
        self.session_button.setEnabled(False)
        self.session_menu = QMenu(self.session_button)
        self.session_button.setMenu(self.session_menu)

        self.session_tree = QTreeWidget()
        self.session_tree.setFrameShape(QFrame.Shape.NoFrame)
        self.session_tree.setStyleSheet(
            "QTreeWidget { background-color: transparent; }"
        )
        self.session_tree.viewport().setAutoFillBackground(False)
        self.session_tree.setAccessibleName("Log sessions")
        self.session_tree.setHeaderHidden(True)
        self.session_tree.setUniformRowHeights(True)
        self.session_tree.setMinimumWidth(360)
        self.session_tree.setFixedHeight(280)
        self.session_tree.itemClicked.connect(self._activate_session)
        self.session_tree.itemActivated.connect(self._activate_session)
        tree_action = QWidgetAction(self.session_menu)
        tree_action.setDefaultWidget(self.session_tree)
        self.session_menu.addAction(tree_action)
        self.session_menu.aboutToShow.connect(self._prepare_session_menu)

        self.options_btn = QPushButton("Options  ")
        self.options_btn.setIcon(KQIcon("funnel", style=IconStyle.REGULAR))
        self.options_btn.setFixedHeight(32)
        menu = QMenu(self)
        self.auto_scroll_action = menu.addAction("Auto-Scroll")
        self.auto_scroll_action.setCheckable(True)
        self.auto_scroll_action.setChecked(True)
        wrap_action = menu.addAction("Wrap Text")
        wrap_action.setCheckable(True)
        wrap_action.toggled.connect(
            lambda on: self.output.setLineWrapMode(
                QPlainTextEdit.LineWrapMode.WidgetWidth
                if on
                else QPlainTextEdit.LineWrapMode.NoWrap
            )
        )
        wrap_action.setChecked(True)
        menu.addSeparator()
        menu.addAction("Clear View", self._clear_view)
        menu.addAction("Open Logs Folder", self._open_logs_folder)
        self.options_btn.setMenu(menu)

        self._update_stats()

    def create_tools(self) -> list[QLayout | QWidget]:
        return [self.session_button, self.options_btn]

    def _poll(self) -> None:
        logs = launcher.list_logs()
        if logs != self._known_logs:
            newest = next(iter(self._session_items), None)
            follow_newest = self._log_path == newest
            self._known_logs = logs
            self._refresh_sessions(follow_newest)
        self._read_new_output()

    def show_log(self, path: Path) -> None:
        self._poll()
        if item := self._session_items.get(path):
            self.session_tree.setCurrentItem(item)
            self.session_tree.scrollToItem(item)
            self._select_log(path)

    @staticmethod
    def _open_logs_folder() -> None:
        logs_dir = paths.logs_dir()
        logs_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(logs_dir)))

    def _refresh_sessions(self, follow_newest: bool) -> None:
        current = self._log_path
        expanded = {key for key, item in self._group_items.items() if item.isExpanded()}
        with QSignalBlocker(self.session_tree):
            self.session_tree.clear()
            self._group_items.clear()
            self._session_items.clear()
            groups = group_sessions(self._known_logs)
            names = Counter(sessions[0].source.name for sessions in groups.values())
            for key, sessions in groups.items():
                source = sessions[0].source
                title = source.name
                if names[title] > 1 and source.kind == "project":
                    title += f" · {Path(source.identity).parent.name}"
                group = QTreeWidgetItem(self.session_tree, [title])
                group.setFlags(group.flags() & ~Qt.ItemFlag.ItemIsSelectable)
                if source.kind == "project":
                    group.setToolTip(0, source.identity)
                self._group_items[key] = group
                for session in sessions:
                    label = f"{session.timestamp:%Y-%m-%d %H:%M:%S} · {session.source.activity}"
                    child = QTreeWidgetItem(group, [label])
                    child.setData(0, Qt.ItemDataRole.UserRole, session.path)
                    child.setToolTip(0, session.path.name)
                    self._session_items[session.path] = child
                group.setExpanded(key in expanded)

            selected = next(iter(self._session_items), None)
            if not follow_newest and current in self._session_items:
                selected = current
            if selected is not None:
                item = self._session_items[selected]
                self.session_tree.setCurrentItem(item)
                self.session_tree.scrollToItem(item)
        self._select_log(selected)

    def _prepare_session_menu(self) -> None:
        if self._log_path is not None and (
            item := self._session_items.get(self._log_path)
        ):
            self.session_tree.setCurrentItem(item)
            self.session_tree.scrollToItem(item)
        QTimer.singleShot(0, self.session_tree.setFocus)

    def _activate_session(self, item: QTreeWidgetItem) -> None:
        if item.parent() is not None:
            self._select_log(item.data(0, Qt.ItemDataRole.UserRole))
            self.session_menu.close()

    def _select_log(self, path: Path | None) -> None:
        item = self._session_items[path] if path is not None else None
        group = item.parent() if item is not None else None
        title = (
            f"{group.text(0)} · {item.text(0)}"
            if group is not None and item is not None
            else "No sessions yet"
        )
        self.session_button.setEnabled(item is not None)
        self.session_button.setToolTip(title)
        self.session_button.setAccessibleDescription(title)
        self.session_button.setText(
            self.session_button.fontMetrics().elidedText(
                title,
                Qt.TextElideMode.ElideRight,
                self.session_button.maximumWidth() - 30,
            )
        )
        if path == self._log_path:
            return
        self._log_path = path
        self._offset = 0
        self._decoder.reset()
        self._partial = ""
        self._lines.clear()
        self.output.clear()
        self._read_new_output()

    def _read_new_output(self) -> None:
        if self._log_path is None:
            self._update_stats()
            return
        try:
            with open(self._log_path, "rb") as f:
                f.seek(self._offset)
                data = f.read()
        except OSError:
            return
        if not data:
            return
        self._offset += len(data)

        text = self._partial + self._decoder.decode(data)
        *complete, self._partial = text.split("\n")
        new_lines = [ANSI_RE.sub("", line).rstrip("\r") for line in complete]
        self._lines.extend(new_lines)
        self._append([line for line in new_lines if self._matches(line)])
        self._update_stats()

    def _matches(self, line: str) -> bool:
        return not self._filter or self._filter in line.lower()

    def _append(self, lines: list[str]) -> None:
        if not lines:
            return
        self.output.appendPlainText("\n".join(lines))
        if self.auto_scroll_action.isChecked():
            bar = self.output.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _set_filter(self, text: str) -> None:
        self._filter = text.lower()
        self.output.clear()
        self._append([line for line in self._lines if self._matches(line)])

    def _clear_view(self) -> None:
        self._lines.clear()
        self.output.clear()
        self._update_stats()

    def _update_stats(self) -> None:
        errors = sum(1 for line in self._lines if ERROR_RE.match(line))
        warnings = sum(1 for line in self._lines if WARNING_RE.match(line))
        self.stats_label.setText(
            f"Lines: {len(self._lines)} | Errors: {errors} | Warnings: {warnings}"
        )
