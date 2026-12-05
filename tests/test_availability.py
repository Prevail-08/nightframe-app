from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend.availability import (
    annotate_local,
    release_state,
    source_state,
    subtitle_tracks,
)
from backend.providers import Title


class AvailabilityTests(TestCase):
    def test_subtitle_tracks_match_only_the_local_video(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "Scene [1].mp4").write_bytes(b"fixture")
            for name in ("Scene [1].vtt", "Scene [1].en-US.vtt", "Scene [1]2.en.vtt", "Scene [1].notes.vtt"):
                (root / name).write_text("WEBVTT\n\n", encoding="utf-8")
            self.assertCountEqual(subtitle_tracks("/media/Scene%20%5B1%5D.mp4", root), [
                {"language": "und", "url": "/media/Scene%20%5B1%5D.vtt"},
                {"language": "en-US", "url": "/media/Scene%20%5B1%5D.en-US.vtt"},
            ])
            self.assertEqual(subtitle_tracks("https://example.test/Scene.mp4", root), [])
            self.assertEqual(subtitle_tracks("/media/missing.mp4", root), [])

    def test_release_states_describe_metadata_only(self):
        today = date(2026, 12, 3)
        self.assertEqual(release_state("2027-01-05", "Released", today=today), "upcoming")
        self.assertEqual(release_state("2025-01-05", "Released", today=today), "released")
        self.assertEqual(release_state(None, "RELEASING", today=today), "airing")
        self.assertEqual(release_state(None, "Ended", today=today), "completed")
        self.assertEqual(release_state("2026", None, today=today), "unknown")
        title = Title("tmdb-movie-1", "tmdb", {"tmdb": 1}, "movie", "Fixture",
                      release_date="2025-01-05", trailer_url="https://www.youtube-nocookie.com/embed/abcdefghijk")
        result = title.public()["availability"]
        self.assertTrue(result["trailer"])
        self.assertEqual(result["stream"], "unavailable")
        self.assertEqual(result["download"], "unavailable")

    def test_file_and_remote_source_states(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "My video.mp4").write_bytes(b"fixture")
            (root / "empty.mp4").touch()
            self.assertEqual(source_state("/media/My%20video.mp4", root), "available")
            self.assertEqual(source_state("/media/empty.mp4", root), "unavailable")
            self.assertEqual(source_state("/media/missing.mp4", root), "unavailable")
            self.assertEqual(source_state("/media/../other.mp4", root), "unavailable")
            self.assertEqual(source_state("https://example.test/film.mp4", root), "unknown")

    def test_first_available_episode_and_future_release(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "episode.mp4").write_bytes(b"fixture")
            title = {"year": 2008, "source": "", "episodes": [
                {"id": 33, "source": "https://example.test/uncertain.mp4"},
                {"id": 34, "source": "/media/episode.mp4"},
            ]}
            annotate_local(title, root)
            self.assertEqual(title["availability"]["stream"], "available")
            self.assertEqual(title["playback_episode_id"], 34)
            title["year"] = date.today().year + 1
            annotate_local(title, root)
            self.assertEqual(title["availability"]["release"], "upcoming")
            self.assertEqual(title["availability"]["stream"], "unavailable")
            self.assertIsNone(title["playback_episode_id"])

