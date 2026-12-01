from importlib.metadata import PackageNotFoundError, version

APP_TITLE = "GoGo"
DEVELOPER = "Killian W (krosseye)"

try:
    __version__ = version("gogo")
except PackageNotFoundError:
    __version__ = "0.0.0"
