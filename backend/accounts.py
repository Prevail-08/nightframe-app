"""Public user credentials and sessions, separate from the administrative store."""

import hashlib
import re
import secrets
import time
from http.cookies import CookieError, SimpleCookie
from threading import BoundedSemaphore

from .catalog import Invalid, fields, string

COOKIE = "nightframe_user"
WEB_TTL = 14 * 86400
NATIVE_TTL = 7 * 86400
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
EMAIL = re.compile(r"[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,63}")
WORK = BoundedSemaphore(2)
DUMMY = "0" * 32 + "." + "0" * 128


class AccountError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def hashed(token):
    return hashlib.sha256(token.encode()).hexdigest()


def password_hash(password, salt=None):
    with WORK:
        salt = salt or secrets.token_hex(16)
        digest = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt), n=2**16, r=8, p=2, maxmem=96 * 1024**2)
    return f"{salt}.{digest.hex()}"


def password_value(value, *, new=False):
    if not isinstance(value, str) or not 1 <= len(value) <= 128 or any(0xD800 <= ord(c) <= 0xDFFF for c in value) or "\x00" in value:
        raise Invalid("Enter a valid password.")
    if new and len(value) < 12:
        raise Invalid("Use a password with at least 12 characters.")
    return value


def address(value):
    email = string(value, "Email address", 254).lower()
    if not EMAIL.fullmatch(email) or ".." in email:
        raise Invalid("Enter a valid email address.")
    return email


def display_name(value):
    name = string(value, "Display name", 60)
    if any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in name):
        raise Invalid("Enter a valid display name.")
    return name


def matches(value, expected):
    return secrets.compare_digest(password_hash(value, expected.split(".", 1)[0]), expected)


def profile(row):
    return {"id": row["id"], "device_key": row["device_key"], "email": row["email"], "display_name": row["display_name"],
            "email_verified": row["verified_at"] is not None}


def check_rate(db, action, client, limit, ttl):
    now = int(time.time())
    bucket = hashed(f"{action}:{client}")
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM user_rate_limits WHERE expires<=?", (now,))
        row = db.execute("SELECT attempts FROM user_rate_limits WHERE bucket=?", (bucket,)).fetchone()
        if row and row[0] >= limit:
            raise AccountError(429, "Too many requests. Try again later.")
        db.execute("INSERT INTO user_rate_limits VALUES (?,1,?) ON CONFLICT(bucket) DO UPDATE SET attempts=attempts+1",
                   (bucket, now + ttl))


def credentials(headers):
    authorization = headers.get("Authorization")
    if authorization is not None:
        scheme, _, token = authorization.partition(" ")
        return (token, "native") if scheme.lower() == "bearer" and TOKEN.fullmatch(token) else ("", "native")
    try:
        cookie = SimpleCookie(headers.get("Cookie", "")).get(COOKIE)
        token = cookie.value if cookie else ""
    except CookieError:
        token = ""
    return (token if TOKEN.fullmatch(token) else "", "web")


def current(db, auth):
    token, mode = auth
    return db.execute("SELECT u.*,s.expires FROM users u JOIN user_sessions s ON s.user_id=u.id "
                      "WHERE s.token_hash=? AND s.mode=? AND s.expires>?", (hashed(token), mode, int(time.time()))).fetchone() if token else None


def cookie(token, ttl, secure):
    return f"{COOKIE}={token}; Max-Age={ttl}; Path=/api/account; HttpOnly; SameSite=Strict" + ("; Secure" if secure else "")


def open_session(db, user, mode, previous, secure):
    ttl = WEB_TTL if mode == "web" else NATIVE_TTL
    expires = int(time.time()) + ttl
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM user_sessions WHERE expires<=? OR (token_hash=? AND user_id=? AND mode=?)",
               (int(time.time()), hashed(previous), user["id"], mode))
    db.execute("INSERT INTO user_sessions VALUES (?,?,?,?)", (hashed(token), user["id"], mode, expires))
    data = {"profile": profile(user), "expires_at": expires}
    if mode == "native":
        data["access_token"] = token
    return data, {"Set-Cookie": cookie(token, ttl, secure)} if mode == "web" else {}


def new_token(db, user, purpose):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    expires = now + (1800 if purpose == "reset" else 86400)
    db.execute("DELETE FROM user_tokens WHERE expires<=? OR (user_id=? AND purpose=?)", (now, user["id"], purpose))
    db.execute("INSERT INTO user_tokens VALUES (?,?,?,?)", (hashed(token), user["id"], purpose, expires))
    return token


def register(db, payload, client, auth, mail, secure):
    check_rate(db, "register", client, 6, 3600)
    form = fields(payload, "email display_name password")
    email, name = address(form["email"]), display_name(form["display_name"])
    digest = password_hash(password_value(form["password"], new=True))
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            raise AccountError(409, "Unable to create this account. Try signing in or recovering access.")
        key = db.execute("INSERT INTO users(email,display_name,password_hash,created_at) VALUES (?,?,?,?)",
                         (email, name, digest, int(time.time()))).lastrowid
        db.execute("INSERT INTO user_preferences(user_id) VALUES (?)", (key,))
        user = db.execute("SELECT * FROM users WHERE id=?", (key,)).fetchone()
        token = new_token(db, user, "verify") if mail.mode != "disabled" else ""
        session, headers = open_session(db, user, "web", auth[0], secure)
    if token:
        mail.send(email, "verify", token)
    return 201, session, headers


def login(db, payload, client, auth, secure, *, native=False):
    check_rate(db, "login", client, 16, 600)
    form = fields(payload, "email password")
    email, password = address(form["email"]), password_value(form["password"])
    user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    expected = user["password_hash"] if user else DUMMY
    if not matches(password, expected) or user is None:
        raise AccountError(401, "Email or password is incorrect.")
    with db:
        db.execute("BEGIN IMMEDIATE")
        fresh = db.execute("SELECT * FROM users WHERE id=? AND password_hash=?", (user["id"], expected)).fetchone()
        if fresh is None:
            raise AccountError(401, "Email or password is incorrect.")
        db.execute("DELETE FROM user_rate_limits WHERE bucket=?", (hashed(f"login:{client}"),))
        session, headers = open_session(db, fresh, "native" if native else "web", auth[0], secure)
    return 200, session, headers


def request_recovery(db, payload, client, mail):
    check_rate(db, "recover", client, 8, 900)
    email = address(fields(payload, "email")["email"])
    token = ""
    if mail.mode != "disabled":
        with db:
            db.execute("BEGIN IMMEDIATE")
            user = db.execute("SELECT * FROM users WHERE email=? AND verified_at IS NOT NULL", (email,)).fetchone()
            if user:
                token = new_token(db, user, "reset")
    if token:
        mail.send(email, "reset", token)
    return {"ok": True}


def consume(db, token, purpose):
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        raise Invalid("This link is invalid or has expired.")
    key = hashed(token)
    row = db.execute("SELECT user_id FROM user_tokens WHERE token_hash=? AND purpose=? AND expires>?",
                     (key, purpose, int(time.time()))).fetchone()
    if not row:
        raise Invalid("This link is invalid or has expired.")
    db.execute("DELETE FROM user_tokens WHERE token_hash=?", (key,))
    return row["user_id"]


def reset_or_verify(db, route, payload, client):
    check_rate(db, route, client, 12, 900)
    if route == "reset":
        form = fields(payload, "token password")
        if not isinstance(form["token"], str) or not TOKEN.fullmatch(form["token"]):
            raise Invalid("This link is invalid or has expired.")
        digest = password_hash(password_value(form["password"], new=True))
        with db:
            db.execute("BEGIN IMMEDIATE")
            key = consume(db, form["token"], "reset")
            db.execute("UPDATE users SET password_hash=? WHERE id=?", (digest, key))
            db.execute("DELETE FROM user_sessions WHERE user_id=?", (key,))
    else:
        with db:
            db.execute("BEGIN IMMEDIATE")
            key = consume(db, fields(payload, "token")["token"], "verify")
            db.execute("UPDATE users SET verified_at=? WHERE id=?", (int(time.time()), key))
    return {"ok": True}


def change_credentials(db, auth, user, route, payload, client, secure):
    check_rate(db, "credentials", client, 8, 900)
    form = fields(payload, "password new_password" if route == "password" else "password")
    if not matches(password_value(form["password"]), user["password_hash"]):
        raise AccountError(401, "Your current password is incorrect.")
    digest = password_hash(password_value(form["new_password"], new=True)) if route == "password" else ""
    with db:
        db.execute("BEGIN IMMEDIATE")
        fresh = current(db, auth)
        if fresh is None or fresh["password_hash"] != user["password_hash"]:
            raise AccountError(401, "Sign in again to continue.")
        if route == "delete":
            db.execute("DELETE FROM users WHERE id=?", (fresh["id"],))
            return 200, {"ok": True}, {"Set-Cookie": cookie("", 0, secure)} if auth[1] == "web" else {}
        db.execute("UPDATE users SET password_hash=? WHERE id=?", (digest, fresh["id"]))
        db.execute("DELETE FROM user_sessions WHERE user_id=?", (fresh["id"],))
        db.execute("DELETE FROM user_tokens WHERE user_id=? AND purpose='reset'", (fresh["id"],))
        session, headers = open_session(db, fresh, auth[1], "", secure)
        return 200, session, headers
