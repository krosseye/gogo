import os
import sys


def main() -> None:
    if len(sys.argv) > 1:
        from gogo.cli.core import app

        # Only count interactive CLI use (skip CI, scripts and bots)
        if sys.stdin and sys.stdin.isatty() and not os.environ.get("CI"):
            from gogo.core.stats import StatsManager

            StatsManager.track_app_open()
        app(sys.argv[1:])
        return

    try:
        from gogo.ui.app import run
    except ModuleNotFoundError as error:
        if error.name != "PySide6":
            raise
        print(
            "GoGo's GUI requires the gui extra. Run gogo --help for CLI commands.",
            file=sys.stderr,
        )
        sys.exit(1)

    run()
