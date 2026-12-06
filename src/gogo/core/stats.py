import datetime
import json
import logging
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from threading import Lock
from typing import Any, NamedTuple

from gogo.core import paths
from gogo.core.json_file import lock_json_file, write_json_atomic

logger = logging.getLogger(__name__)
_stats_lock = Lock()


@contextmanager
def _edit_stats() -> Iterator[dict[str, Any]]:
    path = paths.stats_file()
    with _stats_lock, ExitStack() as stack:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            stack.enter_context(lock_json_file(path, blocking=True))
            try:
                stats = json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                stats = {}
            if not isinstance(stats, dict):
                raise TypeError("Expected a JSON object.")
        except (OSError, TypeError, ValueError) as error:
            logger.warning("Could not load usage stats from %s: %s", path, error)
            yield {}
            return

        previous = stats.copy()
        yield stats
        if stats != previous:
            try:
                write_json_atomic(path, stats)
            except OSError as error:
                logger.warning("Could not save usage stats to %s: %s", path, error)


class UsageStats(NamedTuple):
    dialog_views: int
    dialog_first_found: str
    current_streak: int
    longest_streak: int
    open_count: int
    first_opened: str
    project_launches: int
    most_used_engine: str


class StatsManager:
    @staticmethod
    def _get_int(stats: dict[str, Any], key: str) -> int:
        value = stats.get(key)
        return value if type(value) is int and value >= 0 else 0

    @staticmethod
    def _get_date(stats: dict[str, Any], key: str) -> datetime.date | None:
        value = stats.get(key)
        if not isinstance(value, str):
            return None
        try:
            return datetime.date.fromisoformat(value)
        except ValueError:
            return None

    @staticmethod
    def _engine_usage(stats: dict[str, Any]) -> dict[str, Any]:
        usage = stats.get("engine_usage")
        return usage if isinstance(usage, dict) else {}

    @classmethod
    def track_app_open(cls) -> None:
        """Count an app open and update the daily streak."""
        with _edit_stats() as stats:
            today = datetime.date.today()
            stats["open_count"] = cls._get_int(stats, "open_count") + 1
            if not cls._get_date(stats, "first_opened"):
                logger.info("First time opening the app! Welcome!")
                stats["first_opened"] = today.isoformat()
            cls._update_streak(stats, today)

    @classmethod
    def update_streak(cls) -> None:
        """Extend or reset the daily streak. Safe to call repeatedly."""
        with _edit_stats() as stats:
            cls._update_streak(stats, datetime.date.today())

    @classmethod
    def _update_streak(cls, stats: dict[str, Any], today: datetime.date) -> None:
        last_date = cls._get_date(stats, "last_date")
        if last_date == today:
            return
        if last_date == today - datetime.timedelta(days=1):
            current_streak = cls._get_int(stats, "current_streak") + 1
            logger.info("Streak incremented to %d!", current_streak)
        else:
            current_streak = 1
            logger.info("Streak started.")

        stats["last_date"] = today.isoformat()
        stats["current_streak"] = current_streak
        stats["longest_streak"] = max(
            cls._get_int(stats, "longest_streak"), current_streak
        )

    @classmethod
    def track_project_launch(cls, version: str) -> int:
        """Count a project launch and its engine, and return the new launch total."""
        with _edit_stats() as stats:
            count = cls._get_int(stats, "project_launch_count") + 1
            stats["project_launch_count"] = count
            usage = cls._engine_usage(stats)
            stats["engine_usage"] = {**usage, version: cls._get_int(usage, version) + 1}
            return count

    @classmethod
    def register_dialog_view(cls) -> UsageStats:
        """Count a view of the (secret) stats dialog and return all stats."""
        with _edit_stats() as stats:
            view_count = cls._get_int(stats, "dialog_view_count") + 1
            stats["dialog_view_count"] = view_count

            first_found = cls._get_date(stats, "first_dialog_discovered")
            if first_found is None:
                first_found = datetime.date.today()
                stats["first_dialog_discovered"] = first_found.isoformat()

            usage = cls._engine_usage(stats)
            most_used_engine = max(
                sorted(usage),
                key=lambda version: cls._get_int(usage, version),
                default="None",
            )

            fmt = "%B %d, %Y"
            first_opened = cls._get_date(stats, "first_opened")
            return UsageStats(
                dialog_views=view_count,
                dialog_first_found=first_found.strftime(fmt),
                current_streak=cls._get_int(stats, "current_streak"),
                longest_streak=cls._get_int(stats, "longest_streak"),
                open_count=cls._get_int(stats, "open_count"),
                first_opened=first_opened.strftime(fmt) if first_opened else "Unknown",
                project_launches=cls._get_int(stats, "project_launch_count"),
                most_used_engine=most_used_engine,
            )

    @staticmethod
    def get_emoji(streak: int) -> str:
        """The emoji for a streak milestone."""
        if streak == 420:
            return "🌿"
        if streak == 69:
            return "🍑"
        if streak >= 100:
            return "🐐"
        milestones = ("🌱", "🔥", "⚡️", "🚀", "☄️", "💥", "🌋", "💎", "👑", "🐐")
        return milestones[streak // 10]
