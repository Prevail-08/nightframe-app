import json
import tempfile
import unittest
from pathlib import Path
from backend.external_players import read_grants

class CompactNexstreamTests(unittest.TestCase):
    def test_compact_equivalent_to_v1_and_no_wildcard(self):
        agreement = dict(regions=['US'], expires_at='2099-01-01T00:00:00Z', approval_reference='Test fixture only')
        titles = [dict(identifier='tmdb-movie-990001', season=None, episode=None), dict(identifier='tmdb-tv-990002', season=1, episode=2)]
        with tempfile.TemporaryDirectory() as root:
            p = Path(root) / 'rights.json'
            compact = dict(version=2, provider='nexstream', agreement=agreement, titles=titles)
            p.write_text(json.dumps(compact))
            expected = read_grants(p, 'nexstream')
            p.write_text(json.dumps(dict(version=1, provider='nexstream', grants=[{**agreement, **t} for t in titles])))
            self.assertEqual(expected, read_grants(p, 'nexstream'))
            for invalid in ([dict(identifier='*', season=None, episode=None)], titles + titles, [dict(identifier='tmdb-tv-990002', season=1, episode=None)]):
                p.write_text(json.dumps({**compact, 'titles': invalid}))
                with self.assertRaises(ValueError):
                    read_grants(p, 'nexstream')
            p.write_text(json.dumps({**compact, 'titles': []}))
            self.assertEqual(read_grants(p, 'nexstream'), {})
