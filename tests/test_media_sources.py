import json
import socket
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from backend.catalog import Invalid, save_title, titles
from backend.media_probe import ProbeError, public_ip, validate_location, verify_source
from backend.media_sources import (
    MediaResolver,
    coordinates_query,
    exact_episode,
    registered,
    save_target,
    source_configuration,
    source_insert,
)
from backend.storage import connect, initialize


class MediaSourcesTests(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()
        self.database = self.root / "test.sqlite"
        initialize(self.database, True)
        self.db = connect(self.database)
        self.addCleanup(self.db.close)
        self.resolver = MediaResolver(self.root, self.root, "US")
        self.origin = self.resolver.origins

    def source(self, **changes):
        return source_configuration({
            "label": "Authorized feature", "location": "movie.mp4", "format": "mp4",
            "authorization": "Internal permission document", "stream_allowed": True, **changes,
        }, self.origin)

    def add(self, source, key="tmdb-tv-102", season=2, episode=3, **target_kwargs):
        target = save_target(self.db, key, season, episode, {"name": "Test"}, **target_kwargs)
        return source_insert(self.db, target, source)

    def mp4(self, path):
        (self.root / path).write_bytes(b"\x00\x00\x00\x18ftypmp42" + bytes(64))

    def test_migration_preserves_titles_and_second_initialization_keeps_sources(self):
        source_id = self.add(self.source())
        self.db.commit()
        initialize(self.database, True)
        with closing(connect(self.database)) as after:
            self.assertEqual(after.execute("SELECT COUNT(*) FROM titles").fetchone()[0], 4)
            self.assertEqual(registered(after, source_id=source_id)[0]["season"], 2)
            markers = {row[0] for row in after.execute("SELECT name FROM settings WHERE name LIKE 'migration:%'")}
            self.assertEqual(markers, {
                "migration:001_media_sources", "migration:002_download_delivery", "migration:003_accounts",
                "migration:004_portfolio", "migration:005_portfolio_artwork", "migration:006_acquisition",
            })

    def test_real_coordinates_are_verified_against_each_provider(self):
        provider = Mock()
        known = {"season": 2, "number": 3, "id": 777, "name": "Episode three"}
        provider.read.return_value = {"items": [known]}
        for key, service in (("tmdb-tv-102", "tmdb"), ("tvmaze-788", "tvmaze")):
            title = {"id": key, "provider": service}
            self.assertEqual(exact_episode(provider, title, key, 2, 3), known)
            provider.read.assert_called_with(f"title/{key}/season/2", "")
            with self.assertRaises(Invalid):
                exact_episode(provider, title, key, 2, 4)
            with self.assertRaises(Invalid):
                exact_episode(provider, title, key, -1, -1)
        title = {"id": "anilist-102", "provider": "anilist", "episode_count": 12, "next_episode": {"number": 7}}
        self.assertEqual(exact_episode(provider, title, title["id"], 0, 6)["number"], 6)
        for season, number in ((1, 6), (0, 7)):
            with self.assertRaises(Invalid):
                exact_episode(provider, title, title["id"], season, number)
        with self.assertRaises(Invalid):
            coordinates_query({"season": "1"})

    def test_local_episodes_can_be_added_before_their_managed_sources(self):
        key = save_title(self.db, {
            "name": "Independent series", "description": "A local catalogue entry", "year": 2010,
            "category_id": 2, "rating": 0, "poster": "", "source": "", "genre_ids": [],
            "episodes": [{"season": 1, "number": 1, "name": "First episode", "source": ""}],
        })
        title = titles(self.db, key=key)[0]
        target = exact_episode(None, title, f"local-{key}", 1, 1)
        self.assertEqual(target["source"], "")
        self.assertEqual(self.resolver.read(self.db, f"local-{key}", {"season": "1", "episode": "1"})["status"], "unavailable")

    def test_source_selection_exact_mapping_and_no_private_authorization_data(self):
        source_id = self.add(self.source(download_allowed=True), provider_episode_id=777)
        self.mp4("movie.mp4")
        self.assertEqual(self.resolver.read(self.db, "tmdb-tv-102", {"season": "2", "episode": "3"})["status"], "pending")
        self.resolver.verify(self.db, registered(self.db, source_id=source_id)[0])
        result = self.resolver.read(self.db, "tmdb-tv-102", {"season": "2", "episode": "3"})
        self.assertEqual(result["source"]["provider_episode_id"], 777)
        self.assertIs(result["source"]["download_allowed"], True)
        self.assertEqual(result["source"]["size_bytes"], 76)
        self.assertNotIn("Internal permission document", json.dumps(result))
        other = self.resolver.read(self.db, "tmdb-tv-102", {"season": "2", "episode": "4"})
        self.assertEqual(other["status"], "unavailable")
        self.assertEqual(self.resolver.read(self.db, "tvmaze-102", {})["status"], "unavailable")
        self.assertEqual(self.resolver.read(self.db, "tmdb-tv-102", {
            "season": "2", "episode": "3", "protocols": "hls",
        })["status"], "unsupported")

    def test_expired_registered_source_cannot_fall_back_to_same_legacy_file(self):
        path = self.root / "films"
        path.mkdir()
        self.mp4("films/bunny.mp4")
        self.assertEqual(self.resolver.read(self.db, "local-1", {})["status"], "ready")
        source_id = self.add(self.source(location="films/bunny.mp4", expires_at="2020-01-01T00:00:00Z"),
                             "local-1", -1, -1, local_title_id=1)
        source = self.resolver.verify(self.db, registered(self.db, source_id=source_id)[0])
        self.assertEqual(source["verification"], "verified")
        result = self.resolver.read(self.db, "local-1", {})
        self.assertEqual((result["status"], result["source"]), ("expired", None))

    def test_missing_and_temporary_are_distinct(self):
        source_id = self.add(self.source())
        record = registered(self.db, source_id=source_id)[0]
        self.assertEqual(self.resolver.verify(self.db, record)["verification"], "missing")
        with patch("backend.media_sources.verify_source", side_effect=ProbeError("temporary", "Origin offline")):
            self.assertEqual(self.resolver.verify(self.db, record)["verification"], "temporary")
        self.assertEqual(self.resolver.read(self.db, "tmdb-tv-102", {"season": "2", "episode": "3"})["status"], "temporary")

    def test_hls_reports_manifest_variants_and_validates_resources(self):
        for name in ("lo", "hi", "sound"):
            (self.root / f"{name}.m3u8").write_text(
                f"#EXTM3U\n#EXTINF:4,\n{name}.ts\n#EXT-X-ENDLIST\n",
            )
            (self.root / f"{name}.ts").write_bytes(b"\x47" + bytes(400))
        manifest = self.root / "master.m3u8"
        manifest.write_text(
            '#EXTM3U\n#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="sound",NAME="Original",LANGUAGE="en",URI="sound.m3u8"\n'
            '#EXT-X-STREAM-INF:BANDWIDTH=100000,RESOLUTION=256x144,AUDIO="sound"\nlo.m3u8\n'
            '#EXT-X-STREAM-INF:BANDWIDTH=200000,RESOLUTION=320x180,AUDIO="sound"\nhi.m3u8\n',
        )
        source = self.source(location="master.m3u8", format="hls")
        result = verify_source(source, self.root, self.origin)
        self.assertEqual([row["height"] for row in result["variants"]], [144, 180])
        self.assertEqual(result["manifest_audio"], [{"name": "Original", "language": "en"}])
        for contents in ('#EXTM3U\n../private.ts\n#EXT-X-ENDLIST', '#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="key"'):
            manifest.write_text(contents)
            with self.assertRaises(ProbeError):
                verify_source(source, self.root, self.origin)

    def test_ssrf_and_illegal_source_fields_are_rejected(self):
        for value in ("../movie.mp4", "/movie.mp4", "https://example.com/movie.mp4",
                      "https://video.blender.org/m.mp4?token=secret", "https://video.blender.org/%2e%2e/movie.mp4",
                      "https://video.blender.org@169.254.169.254/movie.mp4"):
            with self.subTest(value=value), self.assertRaises(Invalid):
                validate_location(value, "progressive", self.origin)
        for address in ("127.0.0.1", "169.254.169.254", "224.0.0.1", "192.168.2.3", "::1"):
            with (patch("backend.media_probe.socket.getaddrinfo", return_value=[
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443)),
            ]), self.subTest(address=address), self.assertRaises(ProbeError)):
                public_ip("video.blender.org")
        with self.assertRaises(Invalid):
            self.source(offline_allowed=True)
        with self.assertRaises(Invalid):
            self.source(location="https://player.vimeo.com/video/123", format="embed", download_allowed=True)
