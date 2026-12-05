import argparse
import getpass
import json
import re
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import account_routes, admin
from .account_mail import AccountMail
from .accounts import AccountError
from .acquisition import Acquisition, maintenance
from .availability import VIDEO_TYPES
from .catalog import Invalid, record, taxonomy, titles
from .catalogue_install import install as install_reviewed_catalogue, load_manifest
from .discovery import REMOTE_ID, Discovery, arguments
from .downloads import delivery, disposition, download_options
from .media_sources import MediaResolver, coordinates_query, identifier
from .media_starters import seed_open_media
from .open_hd import install_open_hd
from .portfolio import edition_details, install_portfolio_media
from .production import Production, ProductionServer
from .provider_http import ProviderError
from .storage import ROOT, connect, initialize, password_hash

ID = re.compile(r"[1-9][0-9]{0,9}")
MEDIA_TYPES = {
    **VIDEO_TYPES,
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
    ".avif": "image/avif", ".gif": "image/gif", ".vtt": "text/vtt",
    ".m3u8": "application/vnd.apple.mpegurl", ".ts": "video/mp2t", ".m4s": "video/iso.segment",
    ".m4a": "audio/mp4", ".aac": "audio/aac",
}
STATIC_TYPES = {".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                ".html": "text/html; charset=utf-8", ".svg": "image/svg+xml"}


class Handler(BaseHTTPRequestHandler):
    @property
    def production(self):
        return getattr(self.server, "production", None)

    @property
    def request_origin(self):
        return self.production.origin if self.production else "http://" + self.headers.get("Host", "")

    @property
    def client_ip(self):
        return self.production.client(self.headers) if self.production else self.client_address[0]

    def send_response(self, code, message=None):
        self.response_started = True
        super().send_response(code, message)
    def log_request(self, code="-", size="-"):
        if self.production or self.path.startswith(("/account/", "/api/account/")):
            self.log_message('%s Nightframe request %s %s', self.command, code, size)
        else:
            super().log_request(code, size)

    def send_bytes(self, status, data, mime, headers=None):
        self.send_response(status)
        self.common_headers()
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def common_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        external = self.server.media.external_players.frame_origins() if self.path.startswith("/watch/") else ()
        players = " ".join(("https://www.youtube-nocookie.com", "https://player.vimeo.com", *external))
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' https: http:; media-src 'self' blob: https: http:; "
                         f"connect-src 'self' {' '.join(sorted(self.server.media.origins))}; "
                         f"frame-src {players}; "
                         "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")

    def respond(self, status, data, headers=None):
        self.send_bytes(status, json.dumps(data, ensure_ascii=True).encode(), "application/json",
                        {"Cache-Control": "no-store", **(headers or {})})

    def body(self):
        if self.headers.get_content_type() != "application/json":
            raise Invalid("Send an application/json request.")
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,7}", length) or not 0 < int(length) <= 1_500_000:
            raise Invalid("Missing or oversized request body.")
        try:
            return json.loads(self.rfile.read(int(length)))
        except (ValueError, RecursionError):
            raise Invalid("Invalid JSON body.") from None

    def serve_file(self, root, relative, media=False, attachment=None):
        if not relative or any(char in relative for char in ("\\", "\x00", ":")) or relative.startswith("/"):
            return self.respond(404, {"error": "File not found."})
        location = (root / relative).resolve()
        mime = (MEDIA_TYPES if media else STATIC_TYPES).get(location.suffix.lower())
        if not location.is_relative_to(root) or not mime or not location.is_file():
            return self.respond(404, {"error": "File not found."})
        if media and attachment is None and location.relative_to(root).parts[0].casefold() == "downloads":
            return self.respond(404, {"error": "File not found."})
        with location.open("rb") as handle:
            info = location.stat()
            size = info.st_size
            etag = f'"{info.st_mtime_ns:x}-{size:x}"'
            start, end, status = 0, size - 1, 200
            range_header = self.headers.get("Range")
            if media and range_header and self.headers.get("If-Range", etag) == etag:
                match = re.fullmatch(r"bytes=([0-9]{0,18})-([0-9]{0,18})", range_header)
                if match and size and any(match.groups()):
                    first, last = match.groups()
                    if first:
                        start = int(first)
                        end = min(size - 1, int(last)) if last else size - 1
                    else:
                        start = max(0, size - int(last))
                if not match or not any(match.groups()) or start > end:
                    return self.respond(416, {"error": "Range unavailable."}, {"Content-Range": f"bytes */{size}"})
                status = 206
            remaining = max(0, end - start + 1)
            self.send_response(status)
            self.common_headers()
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(remaining))
            if media:
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("ETag", etag)
            if attachment:
                self.send_header("Content-Disposition", disposition(attachment))
                self.send_header("Cache-Control", "private, no-store")
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if self.command != "HEAD":
                handle.seek(start)
                while remaining:
                    chunk = handle.read(min(remaining, 65536))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)

    def route(self):
        if self.production and not self.client_ip:
            return self.respond(403, {"error": "Use the configured public HTTPS address."})
        if not self.production and self.headers.get("Host") not in (f"127.0.0.1:{self.server.server_port}",
                                            f"localhost:{self.server.server_port}"):
            return self.respond(400, {"error": "Use the local address printed by the server."})
        parts = urlsplit(self.path)
        path = parts.path
        method = "GET" if self.command == "HEAD" else self.command
        if method == "GET":
            if path == "/healthz":
                with closing(connect(self.server.database)) as database:
                    initialized = database.execute("SELECT 1 FROM settings WHERE name='initialized'").fetchone()
                ready = initialized and (ROOT / "web" / "dist" / "cinema.js").is_file()
                return self.respond(200 if ready else 503, {"status": "ready" if ready else "unavailable"})
            if path in ("/", "/credits") or re.fullmatch(r"/account/(?:signin|register|recover|reset|verify|settings)", path) or re.fullmatch(r"/(?:title|watch)/[1-9][0-9]{0,9}", path) or re.fullmatch(
                rf"/(?:title|watch)/{REMOTE_ID}", path
            ):
                if getattr(self.server, "temporary_demo", False):
                    page = (ROOT / "frontend" / "index.html").read_bytes().replace(
                        b"<!-- demo-notice -->",
                        b'<p class="notice" role="note">Temporary portfolio demo. Accounts, watchlists and viewing progress reset when this service sleeps or restarts.</p>',
                    )
                    return self.send_bytes(200, page, STATIC_TYPES[".html"])
                return self.serve_file(ROOT / "frontend", "index.html")
            if path in ("/admin", "/admin/"):
                return self.serve_file(ROOT / "admin", "index.html")
            for prefix, folder in (("/assets/", "frontend"), ("/admin-assets/", "admin")):
                if path.startswith(prefix) and path[len(prefix):] in (
                    "style.css", "cinema.css", "viewing.css", "collections.css", "watch.css", "downloads.css", "account.css", "app.js", "discovery.js",
                    "tmdb.svg", "nightframe.svg", "media.js", "acquisition.js"
                ):
                    return self.serve_file(ROOT / folder, path[len(prefix):])
            if path in ("/ui/cinema.js", "/ui/tokens.css") or re.fullmatch(r"/ui/assets/[A-Za-z0-9_-]+\.js", path):
                return self.serve_file(ROOT / "web" / "dist", path[4:])
            if artwork := re.fullmatch(r"/media/portfolio/artwork/([a-z0-9-]+\.webp)", path):
                return self.serve_file(ROOT / "frontend" / "artwork", artwork[1], media=True)
            if path.startswith("/media/"):
                return self.serve_file(self.server.media_path, unquote(path[7:]), media=True)
            if path.startswith("/api/discovery/"):
                endpoint = path[15:]
                result = self.server.discovery.route(endpoint, parts.query)
                if result[0] == 200 and (endpoint.startswith("title/") or endpoint in {"feed", "collection"}):
                    with closing(connect(self.server.database)) as db:
                        self.server.media.annotate_discovery(db, result[1], endpoint)
                return self.respond(*result)
        with closing(connect(self.server.database)) as db:
            if path.startswith("/api/account/"):
                return self.respond(*account_routes.route(self, db, path[13:], method, parts.query))
            if path.startswith("/api/admin/"):
                return self.admin_route(db, path[11:], method, parts.query)
            if method == "GET" and path == "/api/catalog":
                with db:
                    db.execute("BEGIN")
                    return self.catalog_route(db, parts.query)
            playback = re.fullmatch(rf"/api/playback/((?:local-)?[1-9][0-9]{{0,9}}|{REMOTE_ID})(/watch|/downloads)?", path)
            if method == "GET" and playback:
                key = identifier(playback[1])
                if playback[2] == "/watch":
                    arguments(parts.query, ())
                    row = self.server.media.watch_title(db, key, self.server.discovery)
                    return self.respond(200, edition_details(row)) if row else self.respond(404, {"error": "No playback title was found."})
                if playback[2] == "/downloads":
                    options = arguments(parts.query, ("season", "episode"))
                    season, episode = coordinates_query(options)
                    return self.respond(200, download_options(self.server.media, db, key,
                                                              season if season >= 0 else None, episode if episode >= 0 else None))
                options = arguments(parts.query, ("season", "episode", "protocols", "exclude", "source", "quality"))
                return self.respond(200, self.server.media.read(db, key, options))
            download = re.fullmatch(r"/api/downloads/file/([1-9][0-9]{0,9})/(0|[1-9][0-9]{0,9})", path)
            if method == "GET" and download:
                query = arguments(parts.query, ("subtitle",))
                file = delivery(self.server.media, db, int(download[1]), int(download[2]), query)
                if file:
                    location, filename = file
                    return self.serve_file(self.server.media_path, location, media=True, attachment=filename)
                return self.respond(404, {"error": "This download is currently unavailable."})
            match = re.fullmatch(r"/api/titles/([1-9][0-9]{0,9})", path)
            if method == "GET" and match:
                if parts.query:
                    raise Invalid("This endpoint does not accept query parameters.")
                with db:
                    db.execute("BEGIN")
                    rows = titles(db, key=int(match[1]))
                if rows:
                    title = self.server.media.annotate_local(db, rows[0], include_tracks=True)
                    published = self.server.media.watch_title(db, identifier(title["id"])) if title.get("managed_source") or title["episodes"] else None
                    if published and published.get("edition"):
                        title["edition"] = published["edition"]
                    return self.respond(200, edition_details(title))
            return self.respond(404, {"error": "Page or resource not found."})

    def catalog_route(self, db, query):
        filters = parse_qs(query, keep_blank_values=True, max_num_fields=4)
        if set(filters) - {"q", "category", "genre", "playable"} or any(len(v) != 1 for v in filters.values()):
            raise Invalid("Use one value per supported filter.")
        search = filters.get("q", [""])[0].strip()
        if len(search) > 120 or "\x00" in search:
            raise Invalid("Search must be at most 120 characters.")
        ids = {}
        for name, table in (("category", "categories"), ("genre", "genres")):
            value = filters.get(name, [""])[0]
            if value:
                if not ID.fullmatch(value) or not record(db, table, int(value)):
                    raise Invalid(f"Unknown {name}.")
                ids[name] = int(value)
        items = [self.server.media.annotate_local(db, title) for title in titles(db, search, **ids)]
        featured = {row["title_id"] for row in db.execute("SELECT title_id FROM portfolio_titles")}
        editions = {row["local_title_id"]: json.loads(row["metadata"]).get("edition") for row in db.execute(
            "SELECT DISTINCT t.local_title_id,t.metadata FROM acquisition_sources a JOIN media_sources s ON s.id=a.source_id "
            "JOIN media_targets t ON t.id=s.target_id WHERE t.local_title_id IS NOT NULL"
        )}
        for item in items:
            if editions.get(item["id"]):
                item["edition"] = editions[item["id"]]
            edition_details(item)
            if item["id"] in featured:
                item["portfolio_release"] = True
        playable = filters.get("playable", [""])[0]
        if playable not in ("", "1"):
            raise Invalid("Use playable=1 to show playable titles.")
        if playable:
            items = [item for item in items if item["availability"]["stream"] == "available"]
        self.respond(200, {"titles": items, **taxonomy(db)})

    def admin_route(self, db, route, method, query):
        if query and not route.startswith(("media-", "acquisition-")):
            raise Invalid("Admin endpoints do not accept query parameters.")
        if method != "GET":
            origin = self.headers.get("Origin")
            if self.headers.get("Sec-Fetch-Site") == "cross-site" or (
                origin is not None and origin != self.request_origin
            ) or self.headers.get("X-Nightframe-Action") != "1":
                return self.respond(403, {"error": "Admin changes require a same-origin request."})
        token = admin.session_token(self)
        if route == "login" and method == "POST":
            with db:
                status, data, headers = admin.login(db, self.body(), self.client_ip, token, secure=bool(self.production))
            return self.respond(status, data, headers)
        if not admin.logged_in(db, token):
            return self.respond(401, {"error": "Sign in as an administrator."})
        if route == "session" and method == "GET":
            return self.respond(200, {"ok": True})
        if route == "logout" and method == "POST":
            with db:
                db.execute("DELETE FROM sessions WHERE token_hash=?", (admin.token_hash(token),))
            return self.respond(200, {"ok": True}, {"Set-Cookie": admin.cookie_header("", 0, secure=bool(self.production))})
        if route.startswith("acquisition-"):
            return self.respond(*self.server.acquisition.route(db, self.server.media, self.server.discovery, route, method, query,
                                self.body() if method == "POST" else None))
        if route.startswith("media-"):
            return self.respond(*self.server.media.administer(db, self.server.discovery, route, method, query,
                                self.body() if method in {"POST", "PUT"} else None))
        match = re.fullmatch(r"(titles|categories|genres)(?:/([1-9][0-9]{0,9}))?", route)
        if not match:
            return self.respond(404, {"error": "Admin resource not found."})
        payload = self.body() if method in ("POST", "PUT") else None
        with db:
            db.execute("BEGIN IMMEDIATE" if method != "GET" else "BEGIN")
            status, data = admin.administer(db, match[1], int(match[2]) if match[2] else None, method, payload)
        return self.respond(status, data)

    def dispatch(self):
        self.response_started = False
        try:
            self.route()
        except (Invalid, ValueError) as error:
            self.respond(400, {"error": str(error)})
        except AccountError as error:
            self.respond(error.status, {"error": str(error)})
        except sqlite3.IntegrityError:
            self.respond(409, {"error": "This change conflicts with an existing record."})
        except ProviderError as error:
            self.respond(502, {"error": "The catalogue provider could not complete the request.", "issue": error.public()})
        except (ConnectionError, TimeoutError):
            pass
        except Exception as error:
            if not self.production:
                raise
            self.log_error("Nightframe request failed (%s).", type(error).__name__)
            self.close_connection = True
            if not self.response_started:
                status = 503 if isinstance(error, sqlite3.OperationalError) else 500
                self.respond(status, {"error": "Nightframe could not complete the request."})

    do_GET = do_HEAD = do_POST = do_PUT = do_DELETE = dispatch


def main():
    parser = argparse.ArgumentParser(description="Nightframe local media catalog")
    parser.add_argument("--data", type=Path, default=ROOT / "instance", help="SQLite data directory")
    parser.add_argument("--media", type=Path, default=ROOT / "media", help="Media directory")
    parser.add_argument("--empty", action="store_true", help="Skip demo titles when creating a fresh database")
    subcommands = parser.add_subparsers(dest="command", required=True)
    serve = subcommands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--production", action="store_true", help="Run behind the configured HTTPS proxy")
    serve.add_argument("--bind", choices=("127.0.0.1", "0.0.0.0"), help="Override the production listener")
    serve.add_argument("--temporary-demo", action="store_true", help="Show the hosted demo's storage notice")
    create = subcommands.add_parser("create-admin")
    create.add_argument("username")
    portfolio = subcommands.add_parser("install-portfolio-media", help="Verify and register full films and archival episodes")
    portfolio.add_argument("--local-only", action="store_true", help="Verify media in the configured directory only")
    hd = subcommands.add_parser("install-open-hd", help="Verify and register optional renditions of the bundled open films")
    hd.add_argument("--local-only", action="store_true", help="Register available local HD files without contacting the original hosts")
    acquire = subcommands.add_parser("acquire", help="Discover or recheck acquisition media")
    acquire.add_argument("operation", choices=("discover", "lookup", "recheck"))
    acquire.add_argument("--provider", choices=("archive", "commons", "loc", "youtube"))
    acquire.add_argument("--query", default="")
    acquire.add_argument("--include-existing", action="store_true", help="Also inspect a bounded batch of legacy media")
    reviewed = subcommands.add_parser("install-reviewed-catalogue", help="Reverify and install approved public archive editions")
    reviewed.add_argument("--allow-noncommercial", action="store_true", help="Include noncommercial-only editions for an eligible service")
    args = parser.parse_args()
    try:
        production = Production.from_env() if args.command == "serve" and args.production else None
    except ValueError as error:
        parser.error(str(error))
    if args.command == "serve":
        if args.bind and not production:
            parser.error("--bind requires production proxy configuration.")
        if args.temporary_demo and (not production or args.bind != "127.0.0.1"):
            parser.error("--temporary-demo requires a production loopback listener.")
    args.data.mkdir(parents=True, exist_ok=True)
    database = args.data / "catalog.sqlite3"
    initialize(database, not args.empty)
    if args.command == "create-admin":
        name = args.username.lower()
        if not admin.USERNAME.fullmatch(name):
            parser.error("Use 3–40 ASCII letters, digits, periods, underscores, or hyphens for the username.")
        password = getpass.getpass("Password (12–128 characters): ")
        if not 12 <= len(password) <= 128 or password != password.strip():
            parser.error("Use 12–128 characters with no leading or trailing whitespace.")
        if password != getpass.getpass("Confirm password: "):
            parser.error("Passwords did not match.")
        try:
            with closing(connect(database)) as db, db:
                db.execute("INSERT INTO admins(username,password_hash) VALUES (?,?)", (name, password_hash(password)))
        except sqlite3.IntegrityError:
            parser.error("That administrator already exists.")
        print(f"Administrator created: {name}")
        return
    if args.command == "acquire":
        try:
            if args.operation == "recheck":
                resolver = MediaResolver(ROOT, args.media.resolve(), Discovery(ROOT).tmdb.region)
                results = maintenance(database, resolver, include_existing=args.include_existing)
                print(json.dumps([{"id": item["id"], "status": item["status"], "history": item["history"][:1]} for item in results]))
            else:
                with closing(connect(database)) as db:
                    print(json.dumps(Acquisition().discover(db, args.provider, args.query, args.operation == "lookup")))
        except (Invalid, ProviderError) as error:
            parser.error(str(error) if isinstance(error, Invalid) else f"{error.provider}: {error.code}")
        return
    if args.command == "install-portfolio-media":
        resolver = MediaResolver(ROOT, args.media.resolve(), Discovery(ROOT).tmdb.region)
        if not install_portfolio_media(database, resolver, local_only=args.local_only):
            raise SystemExit(1)
        return
    if args.command == "install-reviewed-catalogue":
        resolver = MediaResolver(ROOT, args.media.resolve(), Discovery(ROOT).tmdb.region)
        try:
            results = install_reviewed_catalogue(database, resolver, Discovery(ROOT), load_manifest(),
                                                 allow_noncommercial=args.allow_noncommercial)
        except Invalid as error:
            parser.error(str(error))
        print(json.dumps(results, indent=2))
        if any("error" in row for row in results):
            raise SystemExit(1)
        return
    if args.command == "install-open-hd":
        resolver = MediaResolver(ROOT, args.media.resolve(), Discovery(ROOT).tmdb.region)
        seed_open_media(database, resolver)
        install_open_hd(database, resolver, local_only=args.local_only)
        return
    address = (args.bind or "0.0.0.0") if production else "127.0.0.1"
    if production:
        with closing(connect(database)) as db:
            db.execute("PRAGMA journal_mode=WAL")
    with ProductionServer((address, args.port), Handler) as server:
        server.production = production
        server.temporary_demo = args.temporary_demo
        server.database = database
        server.discovery = Discovery(ROOT)
        server.acquisition = Acquisition()
        server.media_path = args.media.resolve()
        server.media = MediaResolver(ROOT, server.media_path, server.discovery.tmdb.region)
        server.account_mail = AccountMail(args.data.resolve(), origin=f"http://127.0.0.1:{server.server_port}")
        if not args.empty:
            seed_open_media(database, server.media)
        origin = production.origin if production else f"http://127.0.0.1:{server.server_port}"
        print(f"Nightframe is running at {origin}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass

