import io
import json
import unittest
from pathlib import Path
from types import MappingProxyType
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from backend.catalog import Invalid
from backend.discovery import Discovery
from backend.provider_http import ProviderError, ProviderHTTP
from backend.providers import TMDB, AniList


class HTTPTests(unittest.TestCase):
    def test_credential_stays_in_provider_request_and_error_is_redacted(self):
        client = ProviderHTTP("tmdb", "https://api.themoviedb.org/3", "unit-test-sentinel")
        client.opener.open = Mock(side_effect=HTTPError(
            "https://api.themoviedb.org/3/test", 401, "Denied", {}, io.BytesIO(b"unit-test-sentinel")
        ))
        with self.assertRaises(ProviderError) as result:
            client.json("/test")
        request = client.opener.open.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer unit-test-sentinel")
        self.assertNotIn("unit-test-sentinel", request.full_url)
        self.assertEqual(result.exception.public(), {"provider": "tmdb", "code": "invalid_credentials"})

    def test_rate_limit_stops_other_cache_misses_until_retry(self):
        client = ProviderHTTP("anilist", "https://graphql.anilist.co")
        client.opener.open = Mock(side_effect=HTTPError("", 429, "", {"Retry-After": "72"}, io.BytesIO()))
        for target in ("/one", "/two"):
            with self.assertRaises(ProviderError) as result:
                client.json(target)
            self.assertEqual(result.exception.code, "rate_limited")
            self.assertGreaterEqual(result.exception.retry_after, 71)
        self.assertEqual(client.opener.open.call_count, 1)

    def test_network_error_has_no_sensitive_exception_details(self):
        client = ProviderHTTP("tmdb", "https://api.themoviedb.org/3")
        client.opener.open = Mock(side_effect=URLError("unit-test-private-url"))
        with self.assertRaises(ProviderError) as result:
            client.json()
        self.assertEqual(result.exception.public()["code"], "offline")
        self.assertNotIn("unit-test-private-url", json.dumps(result.exception.public()))

    def test_repeated_request_uses_cache(self):
        client = ProviderHTTP("tvmaze", "https://api.tvmaze.com")

        class Response(io.BytesIO):
            headers = MappingProxyType({})

        client.opener.open = Mock(return_value=Response(b'{"ok": true}'))
        self.assertEqual(client.json("/shows/1"), {"ok": True})
        self.assertEqual(client.json("/shows/1"), {"ok": True})
        client.opener.open.assert_called_once()


class MappingTests(unittest.TestCase):
    def test_tmdb_search_excludes_people_anime_and_repeat_ids(self):
        provider = TMDB("", "", "US")
        movie = {"id": 7, "title": "Fixture movie", "media_type": "movie"}
        provider.get = Mock(return_value={"total_pages": 2, "results": [
            {"id": 6, "name": "Person", "media_type": "person"},
            movie, movie,
            {"id": 7, "name": "Fixture series", "media_type": "tv"},
            {"id": 4, "name": "Fixture anime", "genre_ids": [16], "original_language": "ja", "media_type": "tv"},
        ]})
        page = provider.feed("all", "search", 1, "fixture", None)
        self.assertEqual([title["id"] for title in page["items"]], ["tmdb-movie-7", "tmdb-tv-7"])
        self.assertTrue(page["has_more"])
        self.assertTrue(all(not title["stream_available"] for title in page["items"]))

    def test_tmdb_details_separate_trailer_and_playback(self):
        provider = TMDB("", "", "US")
        provider.get = Mock(return_value={
            "id": 9, "title": "Fixture", "runtime": 90, "poster_path": "/test.jpg",
            "videos": {"results": [{"site": "YouTube", "type": "Trailer", "key": "a1234567890"}]},
            "credits": {"cast": [{"name": "Actor", "character": "Character"}]},
            "release_dates": {"results": [
                {"iso_3166_1": "GB", "release_dates": [{"certification": "12"}]},
                {"iso_3166_1": "US", "release_dates": [{"certification": "PG-13"}]},
            ]},
            "images": {"logos": [
                {"iso_639_1": None, "file_path": "/neutral.png", "vote_average": 9},
                {"iso_639_1": "en", "file_path": "/english.png", "vote_average": 8},
            ]},
        })
        title = provider.details("movie", 9)
        self.assertEqual(title.poster_url, "https://image.tmdb.org/t/p/w500/test.jpg")
        self.assertEqual(title.trailer_url, "https://www.youtube-nocookie.com/embed/a1234567890")
        self.assertEqual(title.logo_url, "https://image.tmdb.org/t/p/w500/english.png")
        self.assertEqual(title.age_rating, "PG-13")
        self.assertFalse(title.stream_available)
        self.assertFalse(title.download_available)

    def test_anilist_keeps_ids_partial_dates_and_plain_text(self):
        title = AniList().normalize({
            "id": 12, "idMal": 45, "title": {"romaji": "Example"}, "description": "<b>One</b><br>Two",
            "startDate": {"year": 2026, "month": 6}, "averageScore": 74,
            "nextAiringEpisode": {"id": 122, "episode": 3, "airingAt": 1780950000},
        })
        self.assertEqual(title.provider_ids, {"anilist": 12, "mal": 45})
        self.assertEqual(title.release_date, "2026-06")
        self.assertEqual(title.description, "One Two")
        self.assertEqual(title.rating, 7.4)
        self.assertEqual(title.next_episode.number, 3)

    def test_bad_input_does_not_contact_upstream(self):
        service = Discovery(Path(__file__).parent)
        with self.assertRaises(Invalid):
            service.read("feed", "kind=movie&kind=tv")
        with self.assertRaises(Invalid):
            service.read("feed", "mode=search&q=a")
        with self.assertRaises(Invalid):
            service.read("schedule", "date=not-a-date")

    def test_tvmaze_resolves_to_tmdb_only_by_exact_external_match(self):
        with patch("backend.discovery.settings", return_value=("test-token", "", "US")):
            service = Discovery(Path(__file__).parent)
        service.tvmaze.http.json = Mock(side_effect=[
            {"id": 3, "name": "Fixture", "externals": {"imdb": "tt12345"}},
            [],
        ])
        service.tmdb.get = Mock(side_effect=[
            {"tv_results": [{"id": 7}]}, {"id": 7, "name": "Fixture"},
        ])
        title = service.read("title/tvmaze-3", "")
        self.assertEqual(title["id"], "tmdb-tv-7")
        self.assertEqual(title["provider_ids"]["tvmaze"], 3)
        self.assertEqual(service.tmdb.get.call_args_list[0].args[0], "/find/tt12345")

    def test_tvmaze_year_numbered_season_uses_targeted_episode_resource(self):
        service = Discovery(Path(__file__).parent)
        service.tvmaze.http.json = Mock(side_effect=[
            [{"number": 2026, "id": 123}], [{"id": 9, "season": 2026, "name": "Fixture episode"}],
        ])
        self.assertEqual(service.read("title/tvmaze-3/season/2026", "")["items"][0]["id"], 9)
        self.assertEqual(service.tvmaze.http.json.call_args.args[0], "/seasons/123/episodes")

