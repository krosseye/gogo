from PySide6.QtCore import QCoreApplication, QThreadPool, QTimer

from gogo.core.stats import StatsManager

USAGE_STREAK_TIMEOUT = 30 * 60 * 1000  # milliseconds


def setup_usage_stats(app: QCoreApplication) -> None:
    """Record the GUI launch and keep the streak current off the UI thread."""
    pool = QThreadPool(app)
    pool.setMaxThreadCount(1)
    pool.start(StatsManager.track_app_open)

    streak_timer = QTimer(app)
    streak_timer.timeout.connect(lambda: pool.start(StatsManager.update_streak))
    streak_timer.start(USAGE_STREAK_TIMEOUT)
