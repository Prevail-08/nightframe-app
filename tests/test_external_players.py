import json
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.catalog import Invalid
from backend.external_players import VIDY_ORIGIN, vidy_location
from backend.media_sources import MediaResolver, registered, save_target, source_configuration, source_insert
from backend.storage import connect, initialize


class ExternalPlayerTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        db_path = self.root / "catalog.sqlite3"
        initialize(db_path, False)
        self.db = self.enterContext(closing(connect(db_path)))
        self.grants = self.root / "grants.json"
        self.grant = dict(identifier="tmdb-tv-990001", season=2, episode=3, regions=["US"],
                          expires_at="2099-01-01T00:00:00Z", approval_reference="Private test fixture only")
        self.url = vidy_location("tmdb-tv-990001", 2, 3)

    def resolver(self, grants=None, region="US"):
        if grants is not None:
            self.grants.write_text(json.dumps({"version": 1, "provider": "vidy", "grants": grants}), encoding="utf-8")
        with patch.dict("os.environ", {"NIGHTFRAME_VIDY_RIGHTS_FILE": str(self.grants) if grants is not None else ""}):
            return MediaResolver(self.root, self.root, region)

    def add(self, resolver, url=None, episode=3, **changes):
        target = save_target(self.db, "tmdb-tv-990001", 2, episode, {"name": "Cross-origin fixture"})
        source = source_configuration({
            "label": "External fixture", "format": "embed", "stream_allowed": True,
            "location": url or self.url, "authorization": "Fixture rights review", **changes,
        }, resolver.origins)
        return registered(self.db, source_id=source_insert(self.db, target, source))[0]

    def test_canonical_routes_require_exact_identity_and_episode(self):
        self.assertEqual(vidy_location("tmdb-movie-99", -1, -1), VIDY_ORIGIN + "/movie/99")
        self.assertEqual(vidy_location("tmdb-tv-99", 0, 9), VIDY_ORIGIN + "/tv/99/0/9")
        self.assertEqual(vidy_location("anilist-21", 0, 6), VIDY_ORIGIN + "/anime/21/6")
        self.assertEqual(vidy_location("anilist-21", -1, -1), VIDY_ORIGIN + "/anime/21/1")
        for args in (("tmdb-tv-99", -1, -1), ("anilist-21", 1, 3), ("tvmaze-7", 2, 3), ("local-1", -1, -1)):
            self.assertIsNone(vidy_location(*args))

    def test_absent_expired_malformed_and_out_of_region_rights_stay_closed(self):
        source = self.add(self.resolver())
        for resolver in (self.resolver(), self.resolver([self.grant], "NG"),
                         self.resolver([{**self.grant, "expires_at": "2000-01-01T00:00:00Z"}]),
                         self.resolver([{**self.grant, "regions": "US"}])):
            with self.subTest(regions=resolver.region, count=len(resolver.external_players.grants)):
                self.assertEqual(resolver.state({**source, "verification": "attested"}), "restricted")
                self.assertEqual(resolver.external_players.frame_origins(), ())
                with self.assertRaisesRegex(Invalid, "rights grant"):
                    resolver.inspect(source, confirmed_embed=True)

    def test_approval_is_exact_and_keeps_native_and_download_behavior(self):
        resolver = self.resolver([self.grant])
        source = self.add(resolver)
        swapped = self.add(resolver, episode=4)
        self.assertEqual(resolver.state({**swapped, "verification": "attested"}), "restricted")
        self.assertEqual(resolver.state(source), "pending")
        with self.assertRaisesRegex(Invalid, "tested"):
            resolver.inspect(source)
        resolver.verify(self.db, source, confirmed_embed=True)
        value = resolver.resolve(self.db, "tmdb-tv-990001", 2, 3)
        self.assertEqual(value["source"]["external_player"], "vidy")
        self.assertEqual(value["source"]["url"], self.url)
        self.assertIs(value["source"]["download_allowed"], False)
        self.assertNotIn("approval_reference", json.dumps(value))
        native = self.add(resolver, "native.mp4", format="mp4")
        (self.root / "native.mp4").write_bytes(b"fixture")
        self.db.execute("UPDATE media_sources SET verification='verified' WHERE id=?", (native["id"],))
        native_result = resolver.resolve(self.db, "tmdb-tv-990001", 2, 3)
        self.assertEqual(native_result["source"]["id"], native["id"])
        self.assertEqual(len(native_result["sources"]), 2)

    def test_url_or_download_overrides_are_rejected(self):
        resolver = self.resolver([self.grant])
        for url in (self.url + "?progress=12", self.url + "#episode", self.url.replace("www.vidy.st", "vidy.st"),
                    self.url.replace("www.vidy.st", "www.vidy.st.lookalike.invalid"), VIDY_ORIGIN + "/tv/990001/2"):
            with self.subTest(url=url), self.assertRaises(Invalid):
                self.add(resolver, url)
        with self.assertRaises(Invalid):
            self.add(resolver, download_allowed=True)
