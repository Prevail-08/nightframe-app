import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from backend.acquisition import (
    Acquisition,
    inspect_row,
    intake,
    publish,
    read,
    recheck,
    review_rights,
    target_match,
    withdraw,
)
from backend.acquisition_providers import Commons, candidate, rendition
from backend.catalog import Invalid
from backend.catalogue_install import install
from backend.media_sources import MediaResolver, registered
from backend.storage import connect, initialize

ARCHIVE = "https://upload.wikimedia.org/wikipedia/commons/0/01/Fixture.webm"
INSPECTED = {"verification": "verified", "dimensions": (1280, 720), "duration": 4200, "video_codec": "V_VP9",
             "size_bytes": 124000000, "download_verification": "verified"}
OBSERVATION = {"started": True, "seeked": True, "duration": 4200, "width": 1280, "height": 720}


class AcquisitionTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.database = self.root / "catalog.sqlite3"
        initialize(self.database, False)
        self.db = connect(self.database)
        self.addCleanup(self.db.close)
        self.resolver = MediaResolver(self.root, self.root, "US")
        self.resolver.inspect = Mock(return_value=INSPECTED)
        self.discovery = Mock()
        self.service = Acquisition()

    def add(self, external="1234", name="Acquisition test film", url=ARCHIVE, identifiers=None, *, embed=False):
        row = candidate("youtube" if embed else "commons", external, name, "https://commons.wikimedia.org/?curid=" + external,
                        date="1924", creator="Test director", runtime=4200, rights="Public domain claim",
                        sources=[rendition(url, mime="embed" if embed else "video/webm", width=1280, height=720, runtime=4200)],
                        identifiers=identifiers or {})
        return intake(self.db, [row])[0]

    def form(self, **changes):
        return {
            "revision": 0, "source_index": 0, "basis": "public_domain", "subtitle_tracks": [],
            "evidence": ["https://www.copyright.gov/circs/circ15a.pdf", "https://www.loc.gov/item/fixture/"],
            "rights_note": "Reviewed the exact fixture edition and its U.S. release.",
            "license_url": "", "attribution": "Fixture archive", "regions": ["US"], "worldwide": False,
            "download": True, "offline": False, "conditions": "Use unmodified in the reviewed territory.",
            "expiry": "", "verified": True, "target": "", "identity_evidence": [], "title": "Acquisition test film",
            "year": 1924, "description": "A fixture for the catalogue review.", "artwork": "", "category_id": 1,
            "genre_ids": [1], "kind": "feature", "season": None, "episode": None, "series": "", "episode_name": "",
            "minimum_seconds": 3900, **changes,
        }

    def route(self, path, payload):
        return self.service.route(self.db, self.resolver, self.discovery, path, "POST", "", payload)[1]

    def prepare(self, **changes):
        ident = self.add()
        self.route(f"acquisition-candidates/{ident}/review", self.form(**changes))
        result = self.route(f"acquisition-candidates/{ident}/probe", {"revision": 1})
        return ident, result

    def test_review_probe_publish_are_independent_and_audited(self):
        ident = self.add()
        self.assertEqual(self.add(), ident)
        with self.assertRaisesRegex(Invalid, "rights review"):
            publish(self.db, self.resolver, self.discovery, ident, 0, OBSERVATION)
        self.route(f"acquisition-candidates/{ident}/review", self.form())
        self.route(f"acquisition-candidates/{ident}/probe", {"revision": 1})
        self.assertEqual(registered(self.db), [])
        with self.assertRaisesRegex(Invalid, "successful seek"):
            publish(self.db, self.resolver, self.discovery, ident, 2, {**OBSERVATION, "seeked": False})
        result = publish(self.db, self.resolver, self.discovery, ident, 2, OBSERVATION)
        source = registered(self.db, source_id=result["source_id"])[0]
        self.assertEqual(self.resolver.state(source), "ready")
        self.assertEqual(source["height"], 720)
        self.assertEqual(source["download_verification"], "verified")
        self.assertEqual(MediaResolver(self.root, self.root, "NG").state(source), "restricted")
        self.assertEqual([row["event"] for row in inspect_row(self.db, ident)["history"]],
                         ["published", "inspected", "reviewed", "discovered"])
        with self.assertRaises(Invalid):
            publish(self.db, self.resolver, self.discovery, ident, 2, OBSERVATION)

    def test_claims_do_not_establish_territory_or_redistribution(self):
        ident = self.add()
        for change in (
            {"evidence": ["https://archive.org/details/uploader", "https://commons.wikimedia.org/wiki/File:Fixture.webm"]},
            {"worldwide": True, "regions": []},
            {"verified": False},
            {"expiry": "2000-01-01T00:00:00Z"},
            {"basis": "creative_commons", "license_url": "https://creativecommons.org/licenses/by-nc/4.0/"},
        ):
            with self.subTest(change=change), self.assertRaises(Invalid):
                review_rights(self.db, self.resolver, self.discovery, read(self.db, ident), self.form(**change))
        self.assertEqual(read(self.db, ident)["status"], "pending")
        withdraw(self.db, ident, 0, "Unverified uploader claim.")
        self.assertEqual(read(self.db, ident)["status"], "rejected")

    def test_fails_short_edition_and_expired_review(self):
        ident = self.add()
        self.route(f"acquisition-candidates/{ident}/review", self.form())
        self.resolver.inspect.return_value = {**INSPECTED, "duration": 92}
        row = self.route(f"acquisition-candidates/{ident}/probe", {"revision": 1})
        self.assertEqual(row["inspection"]["verification"], "invalid")
        with self.assertRaises(Invalid):
            publish(self.db, self.resolver, self.discovery, ident, 2, OBSERVATION)

    def test_match_prefers_external_identifier_and_validates_episode(self):
        target = {"id": "tmdb-tv-77", "name": "Series", "provider": "tmdb", "provider_ids": {"imdb": "tt1234567"}}
        self.discovery.read.side_effect = [target, {"items": [{"id": 1, "season": 2, "number": 3}]}]
        result = target_match(self.db, self.discovery, {"identifiers": {"imdb": "tt1234567"}}, target["id"], 2, 3)
        self.assertEqual(result[3]["level"], "identifier")
        self.discovery.read.side_effect = [target, {"items": []}]
        with self.assertRaisesRegex(Invalid, "exact season and episode"):
            target_match(self.db, self.discovery, {"identifiers": {}}, target["id"], 2, 3)

    def test_batch_rechecks_revision_and_source_withdrawal_is_effective(self):
        ident, _ = self.prepare()
        sibling = self.add("5678", "Duplicate source")
        self.route(f"acquisition-candidates/{sibling}/review", self.form(title="Duplicate source"))
        self.route(f"acquisition-candidates/{sibling}/probe", {"revision": 1})
        batch = self.route("acquisition-batch", {"items": [
            {"id": ident, "revision": 2, "browser": OBSERVATION},
            {"id": sibling, "revision": 2, "browser": OBSERVATION},
        ]})
        self.assertIn("title_id", batch["items"][0])
        self.assertIn("already registered", batch["items"][1]["error"])
        self.resolver.inspect.return_value = {"verification": "missing", "verification_error": "Source removed.",
                                              "download_verification": ""}
        row = recheck(self.db, self.resolver, ident)
        self.assertEqual(row["status"], "withdrawn")
        self.assertFalse(registered(self.db)[0]["enabled"])

    def test_catalogue_filenames_with_same_year_are_duplicate_candidates(self):
        one = self.add(name="Example Film (1924 film)")
        two = self.add("5678", "Example Film (1924) by Test Director")
        self.assertEqual(inspect_row(self.db, one)["duplicates"], [
            {"candidate_id": two, "status": "pending", "reason": "title and year"},
        ])

    def test_embed_is_locked_to_official_player_and_no_download(self):
        ident = self.add(url="https://www.youtube-nocookie.com/embed/abcdefghijk", embed=True)
        form = self.form(basis="official_embed", download=False, offline=False)
        with self.assertRaises(Invalid):
            review_rights(self.db, self.resolver, self.discovery, read(self.db, ident), {**form, "download": True})
        result = review_rights(self.db, self.resolver, self.discovery, read(self.db, ident), form)
        self.assertEqual(result["source"]["protocol"], "embed")
        self.assertFalse(result["source"]["download_allowed"])

    def test_commons_uses_reported_derivatives_and_strips_only_tracking_query(self):
        adapter = Commons()
        adapter.api = Mock(return_value={"query": {"pages": [{
            "pageid": 42, "title": "File:Example Film (1924).webm",
            "videoinfo": [{
                "url": ARCHIVE + "?utm_source=commons.wikimedia.org", "mime": "video/webm", "duration": 4200,
                "width": 1440, "height": 1080, "size": 100,
                "derivatives": [{"transcodekey": "test", "src": ARCHIVE.replace("Fixture", "Fixture.720p"),
                                 "type": "video/webm", "width": 1280, "height": 720}],
                "extmetadata": {"UsageTerms": {"value": "Public domain"}},
            }],
        }]}})
        result = adapter.detail("42")
        self.assertEqual(result["year"], 1924)
        self.assertEqual([item["height"] for item in result["sources"]], [1080, 720])
        self.assertEqual(result["sources"][0]["url"], ARCHIVE)
        self.assertEqual(result["rights"], "Public domain")

    def test_episode_publish_and_snapshot(self):
        ident = self.add()
        self.route(f"acquisition-candidates/{ident}/review", self.form(
            season=1, episode=2, kind="episode", category_id=2, series="Archive TV", episode_name="Second episode",
        ))
        self.route(f"acquisition-candidates/{ident}/probe", {"revision": 1})
        result = publish(self.db, self.resolver, self.discovery, ident, 2, OBSERVATION)
        info = self.resolver.watch_title(self.db, f"local-{result['title_id']}")
        self.assertEqual(info["episodes"][0]["name"], "Second episode")
        self.assertEqual(info["edition"]["runtime_seconds"], 4200)

    def test_reviewed_install_rechecks_and_maps_multiple_episodes_idempotently(self):
        def edition(number, url):
            key = self.add(str(number), f"Archive installment {number}", url)
            return {
                "record": read(self.db, key)["record"], "category": "Series", "genres": ["Documentary"],
                "review": self.form(kind="episode", season=1, episode=number, series="Portable Archive",
                                    episode_name=f"Installment {number}",
                                    identity_evidence=["https://www.loc.gov/item/archive-series/"]),
                "browser": OBSERVATION, "inspection": {**INSPECTED, "preview_url": url, "checked_at": "2026-12-05T00:00:00Z"},
            }
        entries = [edition(1, ARCHIVE), edition(2, ARCHIVE.replace("Fixture.webm", "Episode2.webm"))]
        self.resolver.inspect.return_value = {**INSPECTED, "size_bytes": INSPECTED["size_bytes"] + 1}
        self.assertTrue(all("error" in row for row in install(self.database, self.resolver, self.discovery, entries)))
        self.assertEqual(registered(self.db), [])
        self.resolver.inspect.return_value = INSPECTED
        results = install(self.database, self.resolver, self.discovery, entries)
        self.assertEqual(len({row["title_id"] for row in results}), 1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM episodes").fetchone()[0], 2)
        self.assertTrue(all(row["already_installed"] for row in install(self.database, self.resolver, self.discovery, entries)))

    def test_reviewed_install_obeys_noncommercial_and_territory_scope(self):
        ident = self.add()
        scopes = [self.form(basis="creative_commons", license_url="https://creativecommons.org/licenses/by-nc-sa/3.0/"),
                  self.form(regions=["NG"])]
        for form in scopes:
            entries = [{"record": read(self.db, ident)["record"], "review": form}]
            self.assertIn("skipped", install(self.database, self.resolver, self.discovery, entries)[0])
        self.resolver.inspect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
