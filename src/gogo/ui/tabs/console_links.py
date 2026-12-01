import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from kq_icon_engine import IconStyle, KQIcon
from PySide6.QtCore import QPoint, Qt, QUrl
from PySide6.QtGui import (
    QContextMenuEvent,
    QDesktopServices,
    QKeySequence,
    QMouseEvent,
    QShortcut,
    QTextLine,
)
from PySide6.QtWidgets import QMessageBox, QPlainTextEdit

_PATH_PREFIX = r"(?:res://|file://|[a-z]:[\\/]|\\\\|/(?!/)|\.{1,2}[\\/])"
_PREFIX = rf"(?:https?://|{_PATH_PREFIX})"
_LINK_RE = re.compile(
    rf"(?P<quote>[\"'])(?P<quoted>{_PREFIX}[^<>\"'\r\n]+)(?P=quote)"
    rf"|(?<![\w:/\\])(?P<source>{_PATH_PREFIX}(?:[^:<>\"'`()\t\r\n]|\([^()\r\n]*\))*?"
    r"\.[a-z][a-z0-9_]*(?::\d+(?::\d+)?)?)(?=$|[),\]]|\s+>)"
    rf"|(?<![\w:/\\])(?P<plain>{_PREFIX}[^\s<>\"'`]+)",
    re.IGNORECASE,
)
_SOURCE_LOCATION_RE = re.compile(r":\d+(?::\d+)?$")
_CLICK_SHORTCUT = "Command-click" if sys.platform == "darwin" else "Ctrl+click"


@dataclass(frozen=True)
class LogLink:
    start: int
    end: int
    text: str


def log_links(line: str) -> Iterator[LogLink]:
    """Find web URLs and paths in a displayed log line."""
    for match in _LINK_RE.finditer(line):
        group = (
            "quoted" if match["quoted"] else "source" if match["source"] else "plain"
        )
        text = match[group]
        if group == "plain":
            text = text.rstrip(".,;:!?")
            while text.endswith((")", "]")):
                opening = "(" if text.endswith(")") else "["
                if text.count(text[-1]) <= text.count(opening):
                    break
                text = text[:-1].rstrip(".,;:!?")
        start = match.start(group)
        yield LogLink(start, start + len(text), text)


def link_url(text: str, project_dir: Path | None) -> QUrl | None:
    if text.lower().startswith(("https://", "http://")):
        url = QUrl(text)
        return url if url.isValid() and url.host() else None

    text = _SOURCE_LOCATION_RE.sub("", text)
    if text.lower().startswith("file://"):
        url = QUrl(text)
        return url if url.isValid() and url.isLocalFile() else None
    if text.lower().startswith("res://"):
        if project_dir is None:
            return None
        path = project_dir / text[6:]
    else:
        path = Path(text)
        if not path.is_absolute():
            if project_dir is None:
                return None
            path = project_dir / path
    return QUrl.fromLocalFile(str(path))


def utf16_length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


class ConsoleOutput(QPlainTextEdit):
    """Selectable log text with modifier-click and context actions for links."""

    def __init__(self) -> None:
        super().__init__(readOnly=True)
        self.project_dir: Path | None = None
        self.viewport().setMouseTracking(True)
        self._pressed_link: tuple[int, LogLink] | None = None
        for key in ("Ctrl+Return", "Ctrl+Enter"):
            QShortcut(QKeySequence(key), self, self._open_link_at_cursor)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._pressed_link = None
        if self._is_open_click(event):
            self._pressed_link = self._link_at(event.position().toPoint())
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        link = self._pressed_link
        self._pressed_link = None
        if (
            link
            and self._is_open_click(event)
            and not self.textCursor().hasSelection()
            and self._link_at(event.position().toPoint()) == link
        ):
            self._open_link(link[1])
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        super().mouseMoveEvent(event)
        link = self._link_at(event.position().toPoint())
        if link:
            self.viewport().setToolTip(f"{_CLICK_SHORTCUT} or right-click to open")
        else:
            self.viewport().setToolTip("")
        pointing = bool(
            link and event.modifiers() & Qt.KeyboardModifier.ControlModifier
        )
        self.viewport().setCursor(
            Qt.CursorShape.PointingHandCursor
            if pointing
            else Qt.CursorShape.IBeamCursor
        )

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        if event.reason() == QContextMenuEvent.Reason.Keyboard:
            cursor = self.textCursor()
            link = self._link_at_column(cursor.block().text(), cursor.positionInBlock())
        else:
            hit = self._link_at(event.pos())
            link = hit[1] if hit else None
        menu = self.createStandardContextMenu()
        if link is not None:
            first = next(iter(menu.actions()), None)
            action = menu.addAction(
                KQIcon("arrow-square-out", style=IconStyle.REGULAR), "Open Link"
            )
            action.triggered.connect(lambda: self._open_link(link))
            if first is not None:
                menu.insertAction(first, action)
                menu.insertSeparator(first)
        menu.exec(event.globalPos())
        menu.deleteLater()

    @staticmethod
    def _is_open_click(event: QMouseEvent) -> bool:
        return event.button() == Qt.MouseButton.LeftButton and bool(
            event.modifiers() & Qt.KeyboardModifier.ControlModifier
        )

    @staticmethod
    def _link_at_column(text: str, column: int) -> LogLink | None:
        return next(
            (
                link
                for link in log_links(text)
                if utf16_length(text[: link.start])
                <= column
                < utf16_length(text[: link.end])
            ),
            None,
        )

    def _link_at(self, position: QPoint) -> tuple[int, LogLink] | None:
        block = self.cursorForPosition(position).block()
        point = (
            position
            - self.blockBoundingGeometry(block)
            .translated(self.contentOffset())
            .topLeft()
            .toPoint()
        )
        layout = block.layout()
        for index in range(layout.lineCount()):
            line = layout.lineAt(index)
            if (
                line.y() <= point.y() < line.y() + line.height()
                and line.x() <= point.x() < line.x() + line.naturalTextWidth()
            ):
                column = line.xToCursor(
                    point.x(), QTextLine.CursorPosition.CursorOnCharacter
                )
                link = self._link_at_column(block.text(), column)
                return (block.position(), link) if link else None
        return None

    def _open_link_at_cursor(self) -> None:
        cursor = self.textCursor()
        if link := self._link_at_column(
            cursor.block().text(), cursor.positionInBlock()
        ):
            self._open_link(link)

    def _open_link(self, link: LogLink) -> None:
        url = link_url(link.text, self.project_dir)
        if url is not None:
            try:
                exists = not url.isLocalFile() or Path(url.toLocalFile()).exists()
            except OSError:
                exists = False
            if exists and QDesktopServices.openUrl(url):
                return
        QMessageBox.warning(
            self, "Could Not Open Link", f"Could not open:\n\n{link.text}"
        )
