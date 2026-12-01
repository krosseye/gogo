import codecs
from collections import Counter, deque
from pathlib import Path

from kq_icon_engine import IconStyle, KQIcon
from PySide6.QtCore import QSignalBlocker, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QDesktopServices,
    QFontDatabase,
    QKeySequence,
    QShortcut,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from gogo.core import launcher, paths
from gogo.core.log_sessions import group_sessions
from gogo.core.test_runners import html_report
from gogo.ui.components.search_bar import SearchBarWidget
from gogo.ui.tabs.console_highlighting import ERROR_RE, WARNING_RE, GodotLogHighlighter
from gogo.ui.tabs.console_links import ConsoleOutput

POLL_INTERVAL_MS = 500
MAX_LINES = 20_000

SESSION_ACTIVITY_ROLE = Qt.ItemDataRole.UserRole + 1
SESSION_PROJECT_DIR_ROLE = Qt.ItemDataRole.UserRole + 2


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
        self._pending_output = False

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

        self.output = ConsoleOutput()
        self.output.setFont(
            QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        )
        self.output.setMaximumBlockCount(MAX_LINES)
        self.output.setPlaceholderText(
            "Open a project or engine, or run project tests, to see the output here."
        )
        self.highlighter = GodotLogHighlighter(self.output)
        layout.addWidget(self.output)

        layout.addLayout(self._create_footer())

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
        self.open_log_action = menu.addAction("Open Log File", self._open_log)
        self.open_report_action = menu.addAction("Open Test Report", self._open_report)
        menu.addAction("Open Logs Folder", self._open_logs_folder)
        menu.aboutToShow.connect(
            lambda: self.open_report_action.setEnabled(self._html_report() is not None)
        )
        self.options_btn.setMenu(menu)

        self._update_stats()

    def _create_footer(self) -> QHBoxLayout:
        footer = QHBoxLayout()
        self.stats_label = QLabel()
        footer.addWidget(self.stats_label)

        self.previous_issue = QToolButton()
        self.next_issue = QToolButton()
        for button, label, icon in (
            (self.previous_issue, "Previous issue", "caret-up"),
            (self.next_issue, "Next issue", "caret-down"),
        ):
            button.setIcon(KQIcon(icon, style=IconStyle.REGULAR))
            button.setToolTip(label)
            button.setAccessibleName(label)
            button.setAutoRaise(True)
            footer.addWidget(button)
        self.previous_issue.clicked.connect(lambda: self._navigate_issue(forward=False))
        self.next_issue.clicked.connect(lambda: self._navigate_issue(forward=True))

        self.test_status_label = QLabel()
        self.test_status_label.hide()
        footer.addWidget(self.test_status_label)
        footer.addStretch()
        self.jump_button = QPushButton("Jump to latest")
        self.jump_button.hide()
        self.jump_button.clicked.connect(self._jump_to_latest)
        footer.addWidget(self.jump_button)
        self.output.verticalScrollBar().valueChanged.connect(self._update_jump_button)
        return footer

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
        self._update_test_status()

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

    def _open_log(self) -> None:
        if self._log_path is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._log_path)))

    def _html_report(self) -> Path | None:
        if self._log_path is None:
            return None
        return html_report(launcher.test_report_dir(self._log_path))

    def _open_report(self) -> None:
        if report := self._html_report():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(report)))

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
                    group.setData(
                        0, SESSION_PROJECT_DIR_ROLE, Path(source.identity).parent
                    )
                self._group_items[key] = group
                for session in sessions:
                    label = f"{session.timestamp:%Y-%m-%d %H:%M:%S} · {session.source.activity}"
                    child = QTreeWidgetItem(group, [label])
                    child.setData(0, Qt.ItemDataRole.UserRole, session.path)
                    child.setData(0, SESSION_ACTIVITY_ROLE, session.source.activity)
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
        self.output.project_dir = (
            group.data(0, SESSION_PROJECT_DIR_ROLE) if group is not None else None
        )
        self.highlighter.set_activity(
            item.data(0, SESSION_ACTIVITY_ROLE) if item is not None else ""
        )
        self._offset = 0
        self._decoder.reset()
        self._partial = ""
        self._clear_view()
        self._read_new_output(live=False)
        self._update_test_status()

    def _read_new_output(self, *, live: bool = True) -> None:
        if self._log_path is None:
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
        new_lines = [self.highlighter.plain_text(line) for line in complete]
        self._lines.extend(new_lines)
        self._append([line for line in new_lines if self._matches(line)], live=live)
        self._update_stats()

    def _matches(self, line: str) -> bool:
        return not self._filter or self._filter in line.lower()

    def _append(self, lines: list[str], *, live: bool = False) -> None:
        if not lines:
            return
        bar = self.output.verticalScrollBar()
        previous_value = bar.value()
        was_at_end = previous_value == bar.maximum()
        following = was_at_end and self.auto_scroll_action.isChecked()
        self.output.appendPlainText("\n".join(lines))
        if following:
            self._jump_to_latest()
        else:
            if was_at_end:
                bar.setValue(previous_value)
            if live and bar.value() < bar.maximum():
                self._pending_output = True
            self._update_jump_button()

    def _jump_to_latest(self) -> None:
        bar = self.output.verticalScrollBar()
        bar.setValue(bar.maximum())
        self._update_jump_button()

    def _update_jump_button(self) -> None:
        bar = self.output.verticalScrollBar()
        if bar.value() == bar.maximum():
            self._pending_output = False
        self.jump_button.setVisible(self._pending_output)

    def _navigate_issue(self, *, forward: bool) -> None:
        document = self.output.document()
        current = self.output.textCursor().block()
        block = current
        for _ in range(document.blockCount()):
            block = block.next() if forward else block.previous()
            if not block.isValid():
                block = document.firstBlock() if forward else document.lastBlock()
            text = block.text()
            if ERROR_RE.match(text) or WARNING_RE.match(text):
                cursor = QTextCursor(block)
                cursor.movePosition(
                    QTextCursor.MoveOperation.EndOfBlock,
                    QTextCursor.MoveMode.KeepAnchor,
                )
                self.output.setTextCursor(cursor)
                self.output.centerCursor()
                self.output.setFocus()
                return

    def _update_test_status(self) -> None:
        status = (
            launcher.test_status(self._log_path) if self._log_path is not None else None
        )
        self.test_status_label.setText(status or "")
        self.test_status_label.setVisible(status is not None)

    def _set_filter(self, text: str) -> None:
        self._filter = text.lower()
        self._pending_output = False
        self.output.clear()
        self._append([line for line in self._lines if self._matches(line)])
        self._update_jump_button()
        self._update_stats()

    def _clear_view(self) -> None:
        self._pending_output = False
        self._lines.clear()
        self.output.clear()
        self._update_jump_button()
        self._update_stats()

    def _update_stats(self) -> None:
        errors = sum(1 for line in self._lines if ERROR_RE.match(line))
        warnings = sum(1 for line in self._lines if WARNING_RE.match(line))
        self.stats_label.setText(
            f"Lines: {len(self._lines)} | Errors: {errors} | Warnings: {warnings}"
        )
        has_issues = bool(errors or warnings)
        self.previous_issue.setEnabled(has_issues)
        self.next_issue.setEnabled(has_issues)
        self.open_log_action.setEnabled(self._log_path is not None)
