import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from backend.catalog import Invalid
from backend.downloads import delivery, disposition, download_options, safe_filename
from backend.media_dimensions import mp4_dimensions, webm_dimensions
from backend.media_sources import (
    MediaResolver,
    registered,
    save_target,
    source_configuration,
    source_insert,
)
from backend.server import Handler
from backend.storage import connect, initialize


class DownloadTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.database = self.root / "db.sqlite3"
        initialize(self.database, False)
        self.db = connect(self.database)
        self.addCleanup(self.db.close)
        self.resolver = MediaResolver(self.root, self.root, "US")
        (self.root / "downloads").mkdir()
        (self.root / "downloads" / "film.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + bytes(400))
        self.key = "tmdb-movie-89"
        self.meta = {"name": 'Tést / Movie "Title"', "year": 2020, "poster_url": None}

    def add(self, coordinate=(-1, -1), identity=None, **other):
        payload = {"label": "Review copy", "location": "downloads/film.mp4", "format": "mp4",
                   "authorization": "Operator-owned asset", "download_allowed": True, **other}
        config = source_configuration(payload, self.resolver.origins)
        target = save_target(self.db, identity or self.key, *coordinate,
                             {**self.meta, "episode_name": "Episode name" if coordinate[0] >= 0 else None})
        source = source_insert(self.db, target, config)
        return self.resolver.verify(self.db, registered(self.db, source_id=source)[0])

    def test_download_is_independent_and_requires_progressive_asset(self):
        self.add(height=360, width=640)
        self.assertEqual(self.resolver.read(self.db, self.key, {})["status"], "unavailable")
        variant = download_options(self.resolver, self.db, self.key)["items"][0]["variants"][0]
        self.assertEqual(variant["filename"], "Tést Movie Title (2020) 360p.mp4")
        self.assertEqual(variant["size_bytes"], 412)
        self.assertNotIn("Operator-owned asset", json.dumps(variant))
        hls = self.add(identity="tmdb-movie-90", location="missing.m3u8", format="hls")
        self.assertIsNone(delivery(self.resolver, self.db, hls["id"], hls["revision"], {}))
        with self.assertRaises(Invalid):
            self.add(stream_allowed=True)

    def test_episode_is_exact_and_filtered_by_rights(self):
        self.add((2, 3), "tmdb-tv-90", width=640, height=360)
        self.add((2, 4), "tmdb-tv-90", regions=["GB"])
        self.add((2, 5), "tmdb-tv-90", expires_at="2020-01-01T00:00:00Z")
        self.add((3, 1), "tmdb-tv-90", download_allowed=False)
        result = download_options(self.resolver, self.db, "tmdb-tv-90")
        self.assertEqual([(row["season"], row["episode"]) for row in result["items"]], [(2, 3)])
        self.assertEqual(result["items"][0]["variants"][0]["filename"], "Tést Movie Title (2020) S02E03 Episode name 360p.mp4")
        self.assertEqual(download_options(self.resolver, self.db, "tmdb-tv-90", 1, 3)["items"], [])

    def test_url_is_revoked_on_change_and_never_points_to_a_remote_proxy(self):
        media = self.add()
        key, revision = media["id"], media["revision"]
        self.assertIsNotNone(delivery(self.resolver, self.db, key, revision, {}))
        self.db.execute("UPDATE media_sources SET revision=revision+1,download_allowed=0 WHERE id=?", (key,))
        self.assertIsNone(delivery(self.resolver, self.db, key, revision, {}))
        self.assertIsNone(delivery(self.resolver, self.db, key, revision + 1, {}))

    def test_cors_delivery_requires_verified_origin_cors(self):
        configuration = source_configuration({
            "label": "External file", "location": "https://video.blender.org/release.mp4", "format": "mp4",
            "authorization": "Creator grant", "download_allowed": True, "download_delivery": "cors",
        }, self.resolver.origins)
        target = save_target(self.db, self.key, -1, -1, self.meta)
        key = source_insert(self.db, target, configuration)
        self.db.execute("UPDATE media_sources SET verification='verified' WHERE id=?", (key,))
        self.assertEqual(download_options(self.resolver, self.db, self.key)["items"], [])
        self.db.execute("UPDATE media_sources SET download_verification='verified' WHERE id=?", (key,))
        source = download_options(self.resolver, self.db, self.key)["items"][0]["variants"][0]
        self.assertEqual(source["delivery"], "cors")
        self.assertEqual(source["url"], configuration["location"])
        self.assertIsNone(delivery(self.resolver, self.db, key, 0, {}))

    def test_range_and_if_range_with_revision_gate(self):
        source = self.add(width=640, height=360)
        route = f"/api/downloads/file/{source['id']}/0"
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            server.database, server.media_path, server.media = self.database, self.root, self.resolver
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                with urlopen(Request(base + route, headers={"Range": "bytes=10-19"}), timeout=4) as response:
                    self.assertEqual(response.status, 206)
                    self.assertEqual(len(response.read()), 10)
                    self.assertEqual(response.headers["Content-Range"], "bytes 10-19/412")
                    self.assertIn("filename*=UTF-8''T%C3%A9st", response.headers["Content-Disposition"])
                with urlopen(Request(base + route, headers={"Range": "bytes=10-", "If-Range": '"stale"'}), timeout=4) as response:
                    self.assertEqual(response.status, 200)
                    self.assertEqual(len(response.read()), 412)
                with self.assertRaises(HTTPError) as outcome:
                    urlopen(base + "/media/downloads/film.mp4", timeout=4)
                self.assertEqual(outcome.exception.code, 404)
            finally:
                server.shutdown()
                thread.join()

    def test_filename_handles_bidi_and_header_delimiters(self):
        filename = safe_filename({"format": "mp4", "season": -1, "height": None},
                                 {"name": 'Llama\u202e／\r\n"test"', "year": 2013})
        header = disposition(filename)
        self.assertNotIn("\r", header)
        self.assertNotIn("\n", header)
        self.assertNotIn('／', header)
        self.assertNotIn('filename="Llama/', header)


class DimensionTests(unittest.TestCase):
    def test_coded_mp4_size_and_bounded_invalid_headers(self):
        def box(tag, data):
            return (8 + len(data)).to_bytes(4, "big") + tag + data
        entry = box(b"avc1", bytes(24) + (1920).to_bytes(2, "big") + (804).to_bytes(2, "big"))
        table = box(b"minf", box(b"stbl", box(b"stsd", bytes(8) + entry)))
        video = box(b"moov", box(b"trak", box(b"mdia", box(b"hdlr", bytes(8) + b"vide") + table)))
        self.assertEqual(mp4_dimensions(video), (1920, 804))
        self.assertIsNone(mp4_dimensions(video[:20]))
        self.assertIsNone(webm_dimensions(b"\x00\xff"))
