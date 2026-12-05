import http.client
import json
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from backend.account_mail import AccountMail
from backend.discovery import Discovery
from backend.media_sources import MediaResolver
from backend.production import Production, ProductionServer
from backend.server import Handler
from backend.storage import ROOT, connect, initialize, password_hash


class ProductionTests(unittest.TestCase):
    def test_https_contract_and_secure_sessions(self):
        origin = "https://nightframe.example.com"
        token = "sample-qa-proxy-proof-do-not-use-in-production"
        config = {"NIGHTFRAME_PUBLIC_ORIGIN": origin, "NIGHTFRAME_PROXY_TOKEN": token, "NIGHTFRAME_MAIL_MODE": "disabled"}
        with tempfile.TemporaryDirectory() as directory, patch.dict("os.environ", config):
            root = Path(directory)
            database = root / "catalog.sqlite3"
            initialize(database, False)
            with closing(connect(database)) as db, db:
                db.execute("INSERT INTO admins(username,password_hash) VALUES (?,?)",
                           ("librarian", password_hash("admin-test-password")))
            class QuietHandler(Handler):
                def log_message(self, *_args):
                    pass
            with ProductionServer(("127.0.0.1", 0), QuietHandler) as server:
                server.production = Production.from_env()
                server.database = database
                server.discovery = Discovery(ROOT)
                server.media_path = root
                server.media = MediaResolver(ROOT, root, "US")
                server.account_mail = AccountMail(root, origin=origin)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                self.addCleanup(thread.join, 5)
                try:
                    proxy = {"Host": "nightframe.example.com", "X-Nightframe-Proxy-Token": token,
                             "X-Nightframe-Client-IP": "203.0.113.8", "Origin": origin,
                             "Content-Type": "application/json", "X-Nightframe-Account": "1",
                             "X-Nightframe-Action": "1"}

                    def request(path, *, headers=proxy, body=None):
                        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=8)
                        try:
                            connection.request("POST" if body is not None else "GET", path,
                                               json.dumps(body) if body is not None else None, headers)
                            response = connection.getresponse()
                            response.read()
                            return response.status, response.getheader("Set-Cookie", "")
                        finally:
                            connection.close()

                    self.assertEqual(request("/api/account/session", headers={})[0], 403)
                    self.assertEqual(request("/api/account/session", headers={**proxy, "Host": "wrong.example.com"})[0], 403)
                    self.assertEqual(request("/api/admin/session")[0], 401)
                    registration = {"email": "viewer@example.com", "password": "viewer-test-password", "display_name": "Viewer"}
                    self.assertEqual(request("/api/account/register", headers={**proxy, "Origin": "http://nightframe.example.com"},
                                             body=registration)[0], 403)
                    status, cookie = request("/api/account/register", body=registration)
                    self.assertEqual(status, 201)
                    self.assertIn("HttpOnly", cookie)
                    self.assertIn("Secure", cookie)
                    self.assertEqual(request("/api/account/logout", headers={**proxy, "Cookie": cookie.split(";")[0]}, body={})[0], 200)
                    status, cookie = request("/api/admin/login", body={"username": "librarian", "password": "admin-test-password"})
                    self.assertEqual(status, 200)
                    self.assertIn("HttpOnly", cookie)
                    self.assertIn("Secure", cookie)
                    self.assertEqual(request("/api/admin/session", headers={**proxy, "Cookie": cookie.split(";")[0]})[0], 200)
                finally:
                    server.shutdown()


if __name__ == "__main__":
    unittest.main()
