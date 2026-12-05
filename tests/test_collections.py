from datetime import date
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from backend.catalog import Invalid
from backend.discovery import Discovery
from backend.providers import TMDB, tv_release


class CollectionTests(TestCase):
    def test_filters_platforms_by_region_and_keeps_sources_separate(self):
        tmdb = TMDB("", "", "US")
        tmdb.get = Mock(side_effect=[
            {"results": [{"provider_id": 2303}, {"provider_id": 2616}, {"provider_id": 582}]},
            {"results": [{"provider_id": 2303}]},
            {"results": [{"id": 1, "title": "A movie"}]},
            {"results": [{"id": 1, "name": "A series"}]},
        ])
        result = tmdb.platform("paramount-plus")
        self.assertEqual([item["id"] for item in result["items"]], ["tmdb-movie-1", "tmdb-tv-1"])
        self.assertTrue(all(item["availability"]["stream"] == "unavailable" for item in result["items"]))
        self.assertEqual(result["region"], "US")
        for call in tmdb.get.call_args_list:
            self.assertEqual(call.args[1]["watch_region"], "US")
        filters = tmdb.get.call_args_list[2].args[1]
        self.assertEqual(filters["with_watch_providers"], "2303|2616")
        self.assertEqual(filters["with_watch_monetization_types"], "flatrate")

    def test_release_labels_use_event_dates_and_season_number(self):
        today = date(2026, 12, 3)
        row = {"first_air_date": "2025-11-28", "seasons": [{"season_number": 2, "air_date": "2026-12-01"}],
               "last_episode_to_air": {"season_number": 2, "episode_number": 1, "air_date": "2026-12-01"}}
        self.assertEqual(tv_release(row, today)["kind"], "new_season")
        row["seasons"][0]["air_date"] = "2026-11-01"
        self.assertEqual(tv_release(row, today)["kind"], "new_episode")
        row["last_episode_to_air"]["air_date"] = "2026-11-01"
        self.assertIsNone(tv_release(row, today))
        row["next_episode_to_air"] = {"season_number": 2, "episode_number": 2, "air_date": "2026-12-04"}
        self.assertEqual(tv_release(row, today)["kind"], "coming_soon")

    def test_recent_collection_ignores_future_and_old_results(self):
        tmdb = TMDB("", "", "US")
        tmdb.get = Mock(return_value={"results": [
            {"id": 1, "title": "New", "release_date": "2026-12-01"},
            {"id": 2, "title": "Future", "release_date": "2026-12-04"},
            {"id": 3, "title": "Old", "release_date": "2024-01-01"},
        ]})
        items = tmdb.recent_movies(date(2026, 12, 3))["items"]
        self.assertEqual([item["name"] for item in items], ["New"])
        self.assertEqual(items[0]["release_event"], {"kind": "recently_released", "date": "2026-12-01"})

    def test_tv_collection_includes_real_premieres_without_duplicate_titles(self):
        tmdb = TMDB("", "", "US")
        current = {"id": 1, "name": "On air", "first_air_date": "2025-12-01"}
        premiere = {"id": 2, "name": "Premiere", "first_air_date": "2026-12-05"}
        tmdb.get = Mock(side_effect=[{"results": [current, premiere]}, {"results": [premiere]}, current, premiere])
        items = tmdb.current_tv(date(2026, 12, 3))["items"]
        self.assertEqual([item["name"] for item in items], ["On air", "Premiere"])
        self.assertEqual(items[1]["release_event"], {"kind": "coming_soon", "date": "2026-12-05"})

    def test_rejects_arbitrary_platform_identifiers(self):
        discovery = Discovery(Path(__file__).parent)
        discovery.tmdb.get = Mock()
        for query in ("name=platform&platform=1", "name=recent&platform=netflix", "name=current-tv&name=recent"):
            with self.assertRaises(Invalid):
                discovery.read("collection", query)
        discovery.tmdb.get.assert_not_called()
