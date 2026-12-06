import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import pytest

from gogo.core import paths
from gogo.core.stats import StatsManager


@pytest.fixture
def stats_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "stats.json"
    monkeypatch.setattr(paths, "stats_file", lambda: path)
    return path


def test_app_open_preserves_existing_counts_and_extends_streak(
    stats_file: Path,
) -> None:
    yesterday = date.today() - timedelta(days=1)
    stats_file.write_text(
        json.dumps(
            {
                "open_count": 12,
                "first_opened": "2026-01-01",
                "last_date": yesterday.isoformat(),
                "current_streak": 3,
                "longest_streak": 5,
                "dialog_view_count": 2,
                "project_launch_count": 7,
                "engine_usage": {"4.7.stable": 5, "4.6.stable": 2},
            }
        ),
        encoding="utf-8",
    )

    StatsManager.track_app_open()
    StatsManager.update_streak()
    stats = StatsManager.register_dialog_view()

    assert stats.open_count == 13
    assert stats.first_opened == date(2026, 1, 1).strftime("%B %d, %Y")
    assert stats.current_streak == 4
    assert stats.longest_streak == 5
    assert stats.dialog_views == 3
    assert stats.project_launches == 7
    assert stats.most_used_engine == "4.7.stable"


def test_concurrent_launches_count_projects_and_engines_together(
    stats_file: Path,
) -> None:
    versions = ["4.6.stable"] * 8 + ["4.7.stable"] * 12
    with ThreadPoolExecutor(max_workers=4) as executor:
        totals = list(executor.map(StatsManager.track_project_launch, versions))

    assert sorted(totals) == list(range(1, 21))
    assert json.loads(stats_file.read_text(encoding="utf-8")) == {
        "project_launch_count": 20,
        "engine_usage": {"4.6.stable": 8, "4.7.stable": 12},
    }
