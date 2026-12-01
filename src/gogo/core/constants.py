from pathlib import Path

from PySide6.QtWidgets import QStyleFactory

import gogo
from gogo.core.paths import construct_path

APP_TITLE = gogo.APP_TITLE
APP_VERSION = gogo.__version__
DEVELOPER = gogo.DEVELOPER
GITHUB_URL = "https://github.com/krosseye/gogo"

APP_ICON_PATH = construct_path(["raster", "icon.png"])
GODOT_ICON_PATH = Path(construct_path(["vector", "godot.svg"]))  # not in Phosphor

THEME_OPTIONS = ["default"] + list(QStyleFactory.keys())

FEED_CACHE_LIFETIME = 1440  # 1 day

USAGE_STREAK_TIMEOUT = 30
