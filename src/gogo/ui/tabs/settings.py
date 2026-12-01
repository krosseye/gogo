import sys
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from kq_icon_engine import IconStyle, KQIcon
from PySide6.QtCore import QProcess, QSize, Qt
from PySide6.QtGui import QCloseEvent, QFont, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFontComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from gogo.core import engines, paths
from gogo.core.config import config
from gogo.core.constants import THEME_OPTIONS
from gogo.ui.appearance import apply_appearance
from gogo.ui.components.worker import Worker
from gogo.ui.dialogs.install_engine import install_events
from gogo.ui.motion import system_prefers_reduced_motion

LIVE_APPEARANCE_KEYS = {"theme", "font_family", "font_size"}
# Read once when the window is built (tab transitions, navbar buttons).
RESTART_REQUIRED_KEYS = {"reduced_motion"}


class _EngineTransferProgress(QProgressDialog):
    def reject(self) -> None:
        pass

    def closeEvent(self, event: QCloseEvent) -> None:
        event.ignore()


class BaseSettingField(ABC):
    """One setting: its config key, its input widget and a reset button."""

    def __init__(
        self,
        key: str,
        label: str,
        default: Any,
        tooltip: str | None = None,
        group: str = "General",
    ):
        self.key = key
        self.label = label
        self.default = default
        self.tooltip = tooltip
        self.group = group
        self.widget: Any = None
        self.reset_btn: QPushButton | None = None
        self.locked = False

    @abstractmethod
    def create_widget(self) -> QWidget:
        """Create and return the main widget for this setting."""

    @abstractmethod
    def get_value(self) -> Any:
        """Get the current value from the widget."""

    @abstractmethod
    def set_value(self, value: Any) -> None:
        """Set the widget to the given value."""

    @abstractmethod
    def connect_change_signal(self, callback) -> None:
        """Connect the widget's change signal to a callback."""

    def create_reset_button(self) -> QPushButton:
        btn = QPushButton()
        btn.setIcon(KQIcon("arrow-counter-clockwise", style=IconStyle.REGULAR))
        btn.setIconSize(QSize(16, 16))
        btn.setFixedSize(24, 24)
        btn.setToolTip(f"Reset {self.label.lower().rstrip(':')} to default")
        return btn

    def create_layout(self) -> QHBoxLayout:
        self.widget = self.create_widget()
        self.reset_btn = self.create_reset_button()

        if self.tooltip:
            self.widget.setToolTip(self.tooltip)

        layout = QHBoxLayout()
        layout.addWidget(self.widget)
        layout.addWidget(self.reset_btn)

        return layout

    def reset_to_default(self) -> None:
        self.set_value(self.default)

    def has_changed(self, current_config: dict) -> bool:
        if self.locked:
            return False
        return self.get_value() != current_config.get(self.key)

    def lock(self, value: Any, reason: str) -> None:
        """Show `value`, read-only, without touching the user's saved preference."""
        self.set_value(value)
        self.locked = True
        self.widget.setEnabled(False)
        self.widget.setToolTip(reason)
        if self.reset_btn:
            self.reset_btn.setEnabled(False)


class CheckboxField(BaseSettingField):
    def create_widget(self) -> QCheckBox:
        return QCheckBox()

    def get_value(self) -> bool:
        return self.widget.isChecked()

    def set_value(self, value: bool) -> None:
        self.widget.setChecked(value)

    def connect_change_signal(self, callback) -> None:
        self.widget.stateChanged.connect(callback)


class ComboBoxField(BaseSettingField):
    def __init__(
        self,
        key: str,
        label: str,
        default: Any,
        options: list[str],
        tooltip: str | None = None,
        group: str = "General",
        display_names: dict[str, str] | None = None,
    ):
        super().__init__(key, label, default, tooltip, group)
        self.options = options
        self.display_names = display_names or {}

    def create_widget(self) -> QComboBox:
        combo = QComboBox()
        for option in self.options:
            combo.addItem(self.display_names.get(option, option), option)
        return combo

    def get_value(self) -> str:
        return self.widget.currentData()

    def set_value(self, value: str) -> None:
        index = self.widget.findData(value)
        if index != -1:
            self.widget.setCurrentIndex(index)

    def connect_change_signal(self, callback) -> None:
        self.widget.currentIndexChanged.connect(callback)


class FontComboField(BaseSettingField):
    def create_widget(self) -> QFontComboBox:
        combo = QFontComboBox()
        combo.setEditable(False)
        return combo

    def get_value(self) -> str:
        return self.widget.currentFont().family()

    def set_value(self, value: str) -> None:
        self.widget.setCurrentFont(QFont(value))

    def connect_change_signal(self, callback) -> None:
        self.widget.currentFontChanged.connect(callback)


class SpinBoxField(BaseSettingField):
    def __init__(
        self,
        key: str,
        label: str,
        default: int,
        min_val: int = 0,
        max_val: int = 100,
        tooltip: str | None = None,
        group: str = "General",
    ):
        super().__init__(key, label, default, tooltip, group)
        self.min_val = min_val
        self.max_val = max_val

    def create_widget(self) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(self.min_val, self.max_val)
        return spin

    def get_value(self) -> int:
        return self.widget.value()

    def set_value(self, value: int) -> None:
        self.widget.setValue(value)

    def connect_change_signal(self, callback) -> None:
        self.widget.valueChanged.connect(callback)


class PathField(BaseSettingField):
    """A folder path with a Browse button."""

    def __init__(
        self,
        key: str,
        label: str,
        default: str,
        placeholder: str = "Select a path",
        tooltip: str | None = None,
        group: str = "General",
    ):
        super().__init__(key, label, default, tooltip, group)
        self.placeholder = placeholder
        self.browse_btn: QPushButton | None = None

    def create_widget(self) -> QLineEdit:
        line_edit = QLineEdit()
        line_edit.setPlaceholderText(self.placeholder)
        return line_edit

    def get_value(self) -> str:
        return self.widget.text()

    def set_value(self, value: str) -> None:
        self.widget.setText(value)

    def connect_change_signal(self, callback) -> None:
        self.widget.textChanged.connect(callback)

    def create_layout(self) -> QHBoxLayout:
        self.widget = self.create_widget()
        self.browse_btn = QPushButton("Browse")
        self.browse_btn.setIcon(QIcon.fromTheme("folder-open"))
        self.reset_btn = self.create_reset_button()

        if self.tooltip:
            self.widget.setToolTip(self.tooltip)

        layout = QHBoxLayout()
        layout.addWidget(self.widget)
        layout.addWidget(self.browse_btn)
        layout.addWidget(self.reset_btn)

        return layout

    def browse_path(self, parent: QWidget) -> None:
        path = QFileDialog.getExistingDirectory(
            parent, f"Select {self.label.replace(':', '')}"
        )
        if path:
            self.set_value(path)


class SettingsTabContent(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.fields = self._define_settings_fields()
        self._setup_ui()
        self._load_config_values()
        self._apply_system_overrides()
        self._connect_signals()

    def _apply_system_overrides(self) -> None:
        """Lock settings that the operating system currently decides."""
        if system_prefers_reduced_motion():
            field = next(f for f in self.fields if f.key == "reduced_motion")
            field.lock(True, "Enforced by your system's accessibility settings")

    def _define_settings_fields(self) -> list[BaseSettingField]:
        """All settings, in display order. Add new settings here."""
        return [
            ComboBoxField(
                key="theme",
                label="Theme:",
                default=config.default_config["theme"],
                options=THEME_OPTIONS,
                display_names={"default": "Default"},
                tooltip="Select the application theme",
                group="Appearance",
            ),
            FontComboField(
                key="font_family",
                label="Font family:",
                default=config.default_config["font_family"],
                tooltip="Select the application font",
                group="Appearance",
            ),
            SpinBoxField(
                key="font_size",
                label="Font size:",
                default=config.default_config["font_size"],
                min_val=6,
                max_val=72,
                tooltip="Set the application font size",
                group="Appearance",
            ),
            CheckboxField(
                key="reduced_motion",
                label="Reduced motion:",
                default=config.default_config["reduced_motion"],
                tooltip="Reduce animations and transitions",
                group="Appearance",
            ),
            ComboBoxField(
                key="project_open_action",
                label="After opening a project:",
                default=config.default_config["project_open_action"],
                options=["keep_open", "minimize", "close"],
                display_names={
                    "keep_open": "Keep open",
                    "minimize": "Minimise",
                    "close": "Close",
                },
                tooltip="Choose what gogo does after launching a project",
                group="Behaviour",
            ),
            CheckboxField(
                key="remember_window_geometry",
                label="Remember window size and position:",
                default=config.default_config["remember_window_geometry"],
                tooltip="Restore the main window when gogo starts",
                group="Behaviour",
            ),
            PathField(
                key="default_project_path",
                label="Default project path:",
                default=config.default_config["default_project_path"],
                placeholder="Choose a folder",
                tooltip="Where new projects are created",
                group="Paths",
            ),
            PathField(
                key="engine_install_path",
                label="Godot installations folder:",
                default=config.default_config["engine_install_path"],
                placeholder="Choose an empty folder",
                tooltip="Where gogo installs and looks for Godot engines",
                group="Paths",
            ),
        ]

    def _create_settings_card(self, title: str) -> tuple[QFrame, QFormLayout]:
        card = QFrame()
        card.setFrameStyle(QFrame.Shape.StyledPanel)  # type: ignore
        card.setObjectName("panel")

        card_layout = QVBoxLayout(card)

        title_label = QLabel(f"<h3>{title}</h3>")
        card_layout.addWidget(title_label)

        form_layout = QFormLayout()
        form_layout.setContentsMargins(0, 0, 0, 0)
        card_layout.addLayout(form_layout)
        card_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        return card, form_layout

    def _create_group_card(self, group_name: str) -> QFrame:
        card, form_layout = self._create_settings_card(group_name)
        for field in (f for f in self.fields if f.group == group_name):
            layout = field.create_layout()
            form_layout.addRow(QLabel(field.label), layout)

        return card

    def _create_settings_panel(self) -> QWidget:
        """A scrollable, centred column with one card per group."""
        wrapper = QWidget()
        wrapper_layout = QVBoxLayout(wrapper)
        wrapper_layout.setContentsMargins(0, 0, 0, 0)

        scroll_area = QScrollArea()
        scroll_area.setFrameStyle(QFrame.Shape.NoFrame)  # type: ignore
        scroll_area.setWidgetResizable(True)

        scroll_container = QWidget()
        scroll_layout = QVBoxLayout(scroll_container)
        scroll_layout.setContentsMargins(0, 0, 0, 0)
        scroll_layout.setAlignment(
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop
        )

        self.settings_content = QWidget()
        self.settings_content.setMaximumWidth(1660)
        settings_layout = QVBoxLayout(self.settings_content)
        settings_layout.setContentsMargins(0, 0, 0, 0)

        for group in dict.fromkeys(f.group for f in self.fields):
            settings_layout.addWidget(self._create_group_card(group))

        settings_layout.addStretch(1)

        scroll_layout.addWidget(self.settings_content)
        scroll_area.setWidget(scroll_container)
        wrapper_layout.addWidget(scroll_area)

        return wrapper

    def _setup_ui(self):
        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)

        self.apply_button = QPushButton("Apply")
        self.apply_button.setFixedHeight(32)
        self.apply_button.setIcon(QIcon.fromTheme("document-save"))
        self.apply_button.setEnabled(False)

        main_layout.addWidget(self._create_settings_panel())

    def _connect_signals(self):
        for field in self.fields:
            field.connect_change_signal(self._update_apply_button_state)
            field.reset_btn.clicked.connect(
                lambda checked=False, f=field: f.reset_to_default()
            )

            if isinstance(field, PathField):
                field.browse_btn.clicked.connect(
                    lambda checked=False, f=field: f.browse_path(self)
                )

        self.apply_button.clicked.connect(self._apply_changes)

    def _load_config_values(self):
        for field in self.fields:
            if not field.locked:
                field.set_value(config.get(field.key))
        self._update_apply_button_state()

    def _update_apply_button_state(self):
        current = config.copy()
        has_changes = any(field.has_changed(current) for field in self.fields)
        self.apply_button.setEnabled(has_changes)
        for field in self.fields:
            field.reset_btn.setEnabled(
                not field.locked and field.get_value() != field.default
            )

    def _apply_changes(self):
        """Validate, save, and apply what can be applied live."""
        current = config.copy()
        changes = {f.key: f.get_value() for f in self.fields if f.has_changed(current)}
        for field in self.fields:
            if (
                isinstance(field, PathField)
                and field.key in changes
                and field.key != "engine_install_path"
            ):
                new_path = field.get_value()
                if new_path and not Path(new_path).is_dir():
                    QMessageBox.warning(
                        self,
                        "Invalid Path",
                        f"This folder doesn't exist:\n\n{new_path}",
                        QMessageBox.StandardButton.Ok,
                    )
                    return

        try:
            if "engine_install_path" in changes:
                source = paths.versions_dir().resolve()
                folder = changes["engine_install_path"].strip()
                if not folder:
                    raise ValueError("Choose a folder for Godot installations.")
                destination = engines.installation_destination(source, Path(folder))
                if destination != source:
                    self._change_engine_folder(source, destination, changes)
                    return
                del changes["engine_install_path"]
            config.save(changes)
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(self, "Could Not Save Settings", str(error))
            return
        self._settings_saved(set(changes))

    def _change_engine_folder(
        self, source: Path, destination: Path, changes: dict[str, Any]
    ) -> None:
        installed = engines.list_installed(strict=True)
        move = False
        if installed:
            prompt = QMessageBox(
                QMessageBox.Icon.Question,
                "Change Godot Installations Folder",
                f"Use this folder for Godot installations?\n\n{destination}",
                parent=self,
            )
            prompt.setTextFormat(Qt.TextFormat.PlainText)
            prompt.setInformativeText(
                "Move installed engines to keep them available. "
                f"Starting fresh leaves the old files in:\n{source}"
            )
            move_button = prompt.addButton(
                "Move installed engines", QMessageBox.ButtonRole.AcceptRole
            )
            fresh_button = prompt.addButton(
                "Start fresh", QMessageBox.ButtonRole.ActionRole
            )
            prompt.addButton(QMessageBox.StandardButton.Cancel)
            prompt.setDefaultButton(move_button)
            prompt.exec()
            clicked = prompt.clickedButton()
            if clicked not in (move_button, fresh_button):
                return
            move = clicked is move_button

        dialog = _EngineTransferProgress(
            "Preparing Godot installations folder…", "", 0, 0, self.window()
        )
        dialog.setWindowTitle("Changing Godot Installations Folder")
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        dialog.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)

        def transfer(worker: Worker) -> list[Path]:
            return engines.change_installation_folder(
                source, destination, installed, move, changes, worker.progress.emit
            )

        def update_progress(text: str, done: int, total: int) -> None:
            dialog.setLabelText(text)
            dialog.setRange(0, total)
            dialog.setValue(done)

        def on_finished() -> None:
            dialog.hide()
            dialog.deleteLater()
            self._update_apply_button_state()
            if failure:
                QMessageBox.warning(
                    self, "Could Not Change Installations Folder", failure[0]
                )
                return
            install_events.changed.emit()
            if leftovers:
                QMessageBox.warning(
                    self,
                    "Old Engine Copies Remain",
                    "The new folder is active. gogo could not fully remove these old copies:\n\n"
                    + "\n".join(map(str, leftovers)),
                )
            self._settings_saved(set(changes))

        failure: list[str] = []
        leftovers: list[Path] = []
        worker = Worker(transfer, dialog)
        worker.progress.connect(update_progress)
        worker.succeeded.connect(leftovers.extend)
        worker.failed.connect(failure.append)
        worker.finished.connect(on_finished)
        self.apply_button.setEnabled(False)
        dialog.show()
        worker.start()

    def _settings_saved(self, changed: set[str]) -> None:
        self._load_config_values()
        if changed & LIVE_APPEARANCE_KEYS:
            apply_appearance()
        if changed & RESTART_REQUIRED_KEYS:
            self._offer_restart()

    @staticmethod
    def restart_app():
        app = QApplication.instance()
        if app is None:
            return
        command = SettingsTabContent.restart_command()
        # Start the replacement after the existing shutdown callbacks save the window.
        app.aboutToQuit.connect(lambda: QProcess.startDetached(*command))
        app.quit()

    @staticmethod
    def restart_command() -> tuple[str, list[str]]:
        """Program and arguments that relaunch the GUI.

        No extra arguments may reach main(), or it starts in CLI mode. In a frozen
        build sys.argv[0] is the executable itself, so passing sys.argv would do that.
        """
        if getattr(sys, "frozen", False):
            return sys.executable, []
        return sys.executable, ["-c", "from gogo.main import main; main()"]

    def _offer_restart(self):
        """Offer a restart for settings that only take effect at startup."""
        msg = QMessageBox(self)
        msg.setIcon(QMessageBox.Icon.Information)
        msg.setText("Settings saved")
        msg.setInformativeText(
            "Restart GoGo for the reduced motion setting to take effect."
        )
        msg.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        msg.button(QMessageBox.StandardButton.Yes).setText("Restart Now")
        msg.button(QMessageBox.StandardButton.No).setText("Later")

        if msg.exec() == QMessageBox.StandardButton.Yes:
            self.restart_app()
