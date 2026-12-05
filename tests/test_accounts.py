import json
import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from email import policy
from email.parser import BytesParser
from http.cookiejar import CookieJar
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener
from uuid import uuid4

from backend import accounts
from backend.account_mail import AccountMail
from backend.media_sources import MediaResolver, save_target
from backend.server import Handler
from backend.storage import connect, initialize, password_hash

PASSWORD = "test-fixture-password"


class QuietHandler(Handler):
    def log_message(self, *_args):
        pass


class AccountTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = TemporaryDirectory()
        cls.root = Path(cls.directory.name).resolve()
        cls.db_path = cls.root / "catalog.sqlite3"
        initialize(cls.db_path, False)
        cls.fixture_hash = accounts.password_hash(PASSWORD)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        cls.server.database = cls.db_path
        cls.server.media = MediaResolver(cls.root, cls.root, "US")
        with patch.dict(os.environ, {"NIGHTFRAME_MAIL_MODE": "outbox", "NIGHTFRAME_PUBLIC_ORIGIN": cls.base}):
            cls.server.account_mail = AccountMail(cls.root, origin=cls.base)
        cls.thread = ThreadPoolExecutor(max_workers=1)
        cls.thread.submit(cls.server.serve_forever)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.shutdown()
        cls.server.server_close()
        cls.directory.cleanup()

    def setUp(self):
        with closing(connect(self.db_path)) as db, db:
            db.execute("DELETE FROM users")
            db.execute("DELETE FROM user_rate_limits")
            db.execute("DELETE FROM media_targets")
            save_target(db, "tmdb-movie-123", -1, -1, {"name": "Fixture"})
            save_target(db, "anilist-73", 0, 4, {"name": "Fixture episode"})
        self.web = build_opener(HTTPCookieProcessor(CookieJar()))

    def request(self, route, method="GET", body=None, *, browser=None, action=True, headers=None):
        fields = {"Content-Type": "application/json", **(headers or {})}
        if action:
            fields["X-Nightframe-Account"] = "1"
        data = json.dumps(body).encode() if body is not None else None
        request = Request(self.base + route, data=data, headers=fields, method=method)
        try:
            response = (browser or self.web).open(request, timeout=8)
        except HTTPError as error:
            response = error
        with response:
            return response.code, json.load(response), response.headers

    def api(self, route, *args, **kwargs):
        return self.request("/api/account/" + route, *args, **kwargs)

    def seed(self, email="first@example.test"):
        with closing(connect(self.db_path)) as db, db:
            key = db.execute("INSERT INTO users(email,display_name,password_hash,verified_at,created_at) VALUES (?,?,?,?,?)",
                             (email, "Test viewer", self.fixture_hash, 1, 1)).lastrowid
            db.execute("INSERT INTO user_preferences(user_id) VALUES (?)", (key,))
        return key

    def signin(self, browser=None, email="first@example.test", native=False):
        return self.api("native/session" if native else "login", "POST", {"email": email, "password": PASSWORD}, browser=browser)

    def test_registration_separates_role_and_requires_same_origin_actions(self):
        data = {"email": "Example@example.test", "display_name": "Test viewer", "password": PASSWORD}
        self.assertEqual(self.api("register", "POST", data, action=False)[0], 403)
        self.assertEqual(self.api("register", "POST", data, headers={"Origin": "https://somewhere.example"})[0], 403)
        code, result, headers = self.api("register", "POST", data)
        self.assertEqual(code, 201)
        self.assertEqual(result["profile"]["email"], "example@example.test")
        self.assertIn("HttpOnly; SameSite=Strict", headers["Set-Cookie"])
        self.assertNotIn("access_token", result)
        self.assertEqual(self.request("/api/admin/media-sources")[0], 401)
        with closing(connect(self.db_path)) as db, db:
            digest = db.execute("SELECT password_hash FROM users").fetchone()[0]
            self.assertNotEqual(digest, PASSWORD)
            self.assertTrue(accounts.matches(PASSWORD, digest))
        self.assertEqual(self.api("logout", "POST", {})[0], 200)
        self.assertIsNone(self.api("session")[1]["profile"])
        with closing(connect(self.db_path)) as db, db:
            db.execute("INSERT OR IGNORE INTO admins(username,password_hash) VALUES (?,?)", ("operator", password_hash(PASSWORD)))
        code, _, _ = self.request("/api/admin/login", "POST", {"username": "operator", "password": PASSWORD},
                                  headers={"X-Nightframe-Action": "1"})
        self.assertEqual(code, 200)
        self.assertIsNone(self.api("session")[1]["profile"])

    def test_rate_limits_are_independent_of_admin_sessions(self):
        with closing(connect(self.db_path)) as db:
            accounts.check_rate(db, "registration-fixture", "127.0.0.1", 1, 60)
            with self.assertRaises(accounts.AccountError) as blocked:
                accounts.check_rate(db, "registration-fixture", "127.0.0.1", 1, 60)
            self.assertEqual(blocked.exception.status, 429)
            accounts.check_rate(db, "different-action", "127.0.0.1", 1, 60)

    def test_watchlist_owner_and_tombstones_survive_guest_merge(self):
        self.seed()
        self.seed("second@example.test")
        other = build_opener(HTTPCookieProcessor(CookieJar()))
        first = self.signin()
        self.assertEqual(first[0], 200)
        self.assertEqual(self.signin(other, "second@example.test")[0], 200)
        stale = {"X-Nightframe-Owner": first[1]["profile"]["device_key"]}
        self.assertEqual(self.api("watchlist", "PUT", {"identifier": "tmdb-movie-123", "saved": True},
                                  browser=other, headers=stale)[0], 401)
        for _ in range(2):
            self.assertEqual(self.api("watchlist", "PUT", {"identifier": "tmdb-movie-123", "saved": True})[1]["watchlist"],
                             ["tmdb-movie-123"])
        self.assertEqual(self.api("watchlist", browser=other)[1]["watchlist"], [])
        self.assertEqual(self.api("watchlist", "PUT", {"identifier": "tmdb-movie-123", "saved": False})[0], 200)
        self.assertEqual(self.api("merge", "POST", {"watchlist": ["tmdb-movie-123", "anilist-73"], "progress": []})[1]["watchlist"], 1)
        self.assertEqual(self.api("watchlist")[1]["watchlist"], ["anilist-73"])
        self.assertEqual(self.api("watchlist?user_id=2")[0], 400)

    def test_progress_exactness_cas_retry_completion_and_hiding(self):
        self.seed()
        self.signin()
        draft = {"identifier": "anilist-73", "season": 0, "episode": 4, "position": 31.25, "duration": 210,
                 "completed": False, "revision": 0, "event_id": str(uuid4())}
        self.assertEqual(self.api("progress", "PUT", {**draft, "episode": 3})[0], 400)
        self.assertEqual(self.api("progress", "PUT", draft)[1]["entry"]["revision"], 1)
        self.assertEqual(self.api("progress", "PUT", draft)[1]["entry"]["revision"], 1)
        stale = self.api("progress", "PUT", {**draft, "position": 14, "event_id": str(uuid4())})
        self.assertEqual((stale[0], stale[1]["entry"]["position"]), (409, 31.25))
        self.assertEqual(len(self.api("continue")[1]["continue_watching"]), 1)
        self.assertEqual(self.api("continue", "PUT", {"identifier": "anilist-73", "season": 0, "episode": 4, "hidden": True})[0], 200)
        self.assertEqual(self.api("continue")[1]["continue_watching"], [])
        self.assertEqual(self.api("progress", "PUT", {**draft, "position": 210, "completed": True,
                                                      "revision": 1, "event_id": str(uuid4())})[0], 200)
        recent = self.api("history")[1]["history"][0]
        self.assertTrue(recent["completed"])
        self.assertEqual(recent["episode"], 4)

    def test_native_token_scope_expiry_and_password_revocation(self):
        owner = self.seed()
        self.signin()
        code, data, headers = self.signin(native=True)
        self.assertEqual(code, 200)
        self.assertIsNone(headers.get("Set-Cookie"))
        native = {"Authorization": "Bearer " + data["access_token"]}
        self.assertEqual(self.api("library", headers=native)[0], 200)
        self.assertEqual(self.request("/api/admin/session", headers=native)[0], 401)
        with closing(connect(self.db_path)) as db, db:
            token = db.execute("SELECT token_hash FROM user_sessions WHERE mode='native'").fetchone()[0]
            self.assertEqual(token, accounts.hashed(data["access_token"]))
            db.execute("UPDATE user_sessions SET expires=? WHERE user_id=? AND mode='native'", (int(time.time()) - 1, owner))
        self.assertEqual(self.api("library", headers=native)[0], 401)
        _, data, _ = self.signin(native=True)
        native = {"Authorization": "Bearer " + data["access_token"]}
        self.assertEqual(self.api("password", "POST", {"password": PASSWORD, "new_password": "updated-fixture-password"})[0], 200)
        self.assertEqual(self.api("library", headers=native)[0], 401)
        self.assertEqual(self.api("library")[0], 200)

    def test_recovery_outbox_single_use_and_no_account_disclosure(self):
        self.seed()
        self.signin()
        before = set((self.root / "account-outbox").glob("*.eml"))
        known = self.api("recover", "POST", {"email": "first@example.test"})
        missing = self.api("recover", "POST", {"email": "missing@example.test"})
        self.assertEqual(known[:2], missing[:2])
        after = set((self.root / "account-outbox").glob("*.eml")) - before
        self.assertEqual(len(after), 1)
        mail = BytesParser(policy=policy.default).parsebytes(after.pop().read_bytes())
        token = mail.get_body().get_content().split("#token=", 1)[1].splitlines()[0]
        self.assertNotIn(token, json.dumps(known[1]))
        payload = {"token": token, "password": "updated-fixture-password"}
        self.assertEqual(self.api("reset", "POST", payload)[0], 200)
        self.assertEqual(self.api("library")[0], 401)
        self.assertEqual(self.api("reset", "POST", payload)[0], 400)

    def test_settings_validates_input_atomically_and_delete_cascades(self):
        owner = self.seed()
        self.signin()
        self.assertEqual(self.api("settings", "PUT", {"display_name": "Updated", "preferences": {"region": 8}})[0], 400)
        self.assertEqual(self.api("profile")[1]["profile"]["display_name"], "Test viewer")
        settings = self.api("settings", "PUT", {"display_name": "Updated", "preferences": {"region": "NG", "auto_next": True}})
        self.assertEqual(settings[1]["preferences"]["region"], "NG")
        self.api("watchlist", "PUT", {"identifier": "tmdb-movie-123", "saved": True})
        self.assertEqual(self.api("delete", "POST", {"password": PASSWORD})[0], 200)
        with closing(connect(self.db_path)) as db, db:
            self.assertEqual(db.execute("SELECT count(*) FROM user_watchlist WHERE user_id=?", (owner,)).fetchone()[0], 0)
        self.assertEqual(self.api("library")[0], 401)
