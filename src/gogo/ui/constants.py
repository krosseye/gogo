from pathlib import Path

from PySide6.QtWidgets import QStyleFactory

from gogo.core.paths import construct_path

APP_ICON_PATH = construct_path(["raster", "icon.png"])
GODOT_ICON_PATH = Path(construct_path(["vector", "godot.svg"]))

THEME_OPTIONS = ["default"] + list(QStyleFactory.keys())
