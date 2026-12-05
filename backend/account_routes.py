"""Same-origin browser and native account API dispatch."""

from urllib.parse import urlsplit

from . import accounts, user_library
from .catalog import Invalid, fields


def signed_in(db, auth, handler):
    user = accounts.current(db, auth)
    expected = handler.headers.get("X-Nightframe-Owner")
    if auth[1] == "web" and expected is not None and (not user or user["device_key"] != expected):
        raise accounts.AccountError(401, "This browser session changed. Refresh and try again.")
    return user


def route(handler, db, endpoint, method, query):
    if query:
        raise Invalid("Account endpoints do not accept query parameters.")
    mail = handler.server.account_mail
    secure = urlsplit(mail.origin).scheme == "https"
    if method != "GET":
        origin = handler.headers.get("Origin")
        allowed_origins = (handler.request_origin,) if handler.production else (mail.origin, handler.request_origin)
        if (handler.headers.get("Sec-Fetch-Site") == "cross-site" or
            (origin is not None and origin not in allowed_origins) or
            handler.headers.get("X-Nightframe-Account") != "1"):
            raise accounts.AccountError(403, "Account changes require a same-origin request.")
    auth = accounts.credentials(handler.headers)
    client = handler.client_ip
    payload = handler.body() if method in ("POST", "PUT") else None
    if endpoint == "config" and method == "GET":
        return 200, {"mail_mode": mail.mode}, {}
    if endpoint == "register" and method == "POST":
        return accounts.register(db, payload, client, auth, mail, secure)
    if endpoint in ("login", "native/session") and method == "POST":
        return accounts.login(db, payload, client, auth, secure, native=endpoint == "native/session")
    if endpoint == "recover" and method == "POST":
        return 200, accounts.request_recovery(db, payload, client, mail), {}
    if endpoint in ("reset", "verify") and method == "POST":
        return 200, accounts.reset_or_verify(db, endpoint, payload, client), {}
    if endpoint == "logout" and method == "POST":
        fields(payload, "")
        with db:
            signed_in(db, auth, handler)
            db.execute("DELETE FROM user_sessions WHERE token_hash=? AND mode=?", (accounts.hashed(auth[0]), auth[1]))
        return 200, {"ok": True}, {"Set-Cookie": accounts.cookie("", 0, secure)} if auth[1] == "web" else {}

    if method == "GET":
        if endpoint == "session":
            user = accounts.current(db, auth)
            return 200, {"profile": accounts.profile(user) if user else None,
                         "expires_at": user["expires"] if user else None, "mail_mode": mail.mode}, {}
        user = signed_in(db, auth, handler)
        if not user:
            raise accounts.AccountError(401, "Sign in to access your library.")
        key = user["id"]
        if endpoint == "profile":
            return 200, {"profile": accounts.profile(user)}, {}
        with db:
            db.execute("BEGIN")
            readers = {
                "library": lambda: user_library.snapshot(db, key),
                "watchlist": lambda: {"watchlist": user_library.watchlist(db, key)},
                "progress": lambda: {"progress": user_library.progress_rows(db, key)},
                "history": lambda: {"history": user_library.recent_titles(user_library.progress_rows(db, key))},
                "continue": lambda: {"continue_watching": user_library.recent_titles(user_library.progress_rows(db, key), unfinished=True)},
                "downloads": lambda: {"downloads": user_library.requests(db, key)},
                "preferences": lambda: {"preferences": user_library.preferences(db, key)},
            }
            if endpoint in readers:
                return 200, readers[endpoint](), {}
    elif endpoint in ("password", "delete") and method == "POST":
        user = signed_in(db, auth, handler)
        if not user:
            raise accounts.AccountError(401, "Sign in to manage your account.")
        return accounts.change_credentials(db, auth, user, endpoint, payload, client, secure)
    else:
        if endpoint == "verify-email" and method == "POST":
            accounts.check_rate(db, "verify-email", client, 6, 3600)
        with db:
            db.execute("BEGIN IMMEDIATE")
            user = signed_in(db, auth, handler)
            if not user:
                raise accounts.AccountError(401, "Sign in to change your library.")
            key = user["id"]
            if endpoint == "profile" and method == "PUT":
                name = accounts.display_name(fields(payload, "display_name")["display_name"])
                db.execute("UPDATE users SET display_name=? WHERE id=?", (name, key))
                return 200, {"profile": {**accounts.profile(user), "display_name": name}}, {}
            if endpoint == "settings" and method == "PUT":
                form = fields(payload, "display_name preferences")
                name = accounts.display_name(form["display_name"])
                prefs = user_library.update_preferences(db, key, form["preferences"])
                db.execute("UPDATE users SET display_name=? WHERE id=?", (name, key))
                return 200, {"profile": {**accounts.profile(user), "display_name": name}, "preferences": prefs}, {}
            if endpoint == "preferences" and method == "PUT":
                return 200, {"preferences": user_library.update_preferences(db, key, payload)}, {}
            if endpoint == "watchlist" and method == "PUT":
                return 200, {"watchlist": user_library.set_saved(db, key, payload)}, {}
            if endpoint == "progress" and method == "PUT":
                status, data = user_library.write_progress(db, key, payload)
                return status, data, {}
            if endpoint == "continue" and method == "PUT":
                user_library.hide_progress(db, key, payload)
                return 200, {"ok": True}, {}
            if endpoint == "merge" and method == "POST":
                return 200, user_library.merge(db, key, payload), {}
            if endpoint == "downloads" and method == "POST":
                user_library.add_request(db, handler.server.media, key, payload)
                return 200, {"ok": True}, {}
            if endpoint == "verify-email" and method == "POST":
                fields(payload, "")
                token = accounts.new_token(db, user, "verify") if user["verified_at"] is None and mail.mode != "disabled" else ""
            else:
                return 404, {"error": "This account endpoint does not exist."}, {}
        if token:
            mail.send(user["email"], "verify", token)
        return 200, {"ok": True}, {}
    return 404, {"error": "This account endpoint does not exist."}, {}
