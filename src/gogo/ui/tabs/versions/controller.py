import json
from datetime import datetime, timedelta

from godotkit.engine import detect_architecture, detect_platform

from gogo.core import engines, paths


class GodotReleasesController:
    """Fetches Godot releases for this machine and remembers the filters."""

    DEFAULT_SORT_BY = "Date"
    DEFAULT_VARIANT = "Standard"
    DEFAULT_CHANNEL = "Stable"
    DEFAULT_LIMIT = 5

    def __init__(self):
        self.user_platform = detect_platform()
        self.user_arch = detect_architecture()
        # Releases are cached by godotkit; this file only keeps the filters.
        self.cache_file = paths.cache_dir() / "releases_cache.json"
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        self.fetched_at: datetime | None = None

    def load_settings(self) -> dict:
        """The filter settings saved by the last fetch, or {}."""
        try:
            with open(self.cache_file, "r") as f:
                return json.load(f).get("settings", {})
        except (OSError, ValueError, AttributeError):
            return {}

    def save_settings(self, settings: dict) -> None:
        with open(self.cache_file, "w") as f:
            json.dump({"settings": settings}, f, indent=4)

    def fetch_releases(
        self, sort_by: str, variant: str, channel: str, limit: int, refresh: bool
    ) -> list[dict]:
        """Fetch releases as JSON-ready dicts (blocking). `refresh` skips the
        cache; otherwise it's used if under an hour old."""
        mono = variant.startswith(".NET")
        with engines.fetcher() as fetcher:
            results = fetcher.fetch_releases(
                stable_only=channel == "Stable",
                sort_by=sort_by.lower(),  # "Date" / "Version"
                max_releases=limit,
                platform=self.user_platform,
                arch=self.user_arch,
                refresh_cache=refresh,
            )
            self.fetched_at = fetcher.fetched_at

        releases = []
        for release in results:
            asset = release.get_asset(self.user_platform, self.user_arch, mono)
            if not asset:
                continue
            releases.append(
                {
                    "tag": release.tag,
                    "published_at": release.published_at.isoformat(),
                    "download_links": {self.user_platform: {"url": asset.url}},
                }
            )
        return releases

    def friendly_timestamp(self, when: datetime | None) -> str | None:
        """e.g. 'Just now' or 'Today at 14:05' (local time), or None for None."""
        if when is None:
            return None
        dt = when.astimezone()
        now = datetime.now().astimezone()
        delta = now - dt
        if delta < timedelta(minutes=5):
            return "Just now"
        if dt.date() == now.date():
            return f"Today at {dt.strftime('%H:%M')}"
        if dt.date() == now.date() - timedelta(days=1):
            return f"Yesterday at {dt.strftime('%H:%M')}"
        if delta < timedelta(days=7):
            return f"This week on {dt.strftime('%A')} at {dt.strftime('%H:%M')}"
        return dt.strftime("%d %B %Y at %H:%M")
