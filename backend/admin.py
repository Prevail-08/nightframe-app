import hashlib
import re
import secrets
import time
from http.cookies import CookieError, SimpleCookie

from .catalog import Invalid, fields, record, save_title, string, taxonomy, titles
from .storage import password_hash

USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{2,39}")
COOKIE = "nightframe_session"
SESSION_SECONDS = 8 * 60 * 60


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def session_token(handler):
    try:
        cookie = SimpleCookie(handler.headers.get("Cookie", ""))
        return cookie[COOKIE].value if COOKIE in cookie else ""
    except CookieError:
        return ""


def logged_in(db, token):
    return bool(token and db.execute(
        "SELECT 1 FROM sessions WHERE token_hash=? AND expires>?", (token_hash(token), int(time.time()))
    ).fetchone())


def cookie_header(token, age, *, secure=False):
    return f"{COOKIE}={token}; Max-Age={age}; Path=/api/admin; HttpOnly; SameSite=Strict" + ("; Secure" if secure else "")


def login(db, payload, address, previous, *, secure=False):
    form = fields(payload, "username password")
    username = string(form["username"], "Username", 40).lower()
    password = string(form["password"], "Password", 128)
    now = int(time.time())
    db.execute("BEGIN IMMEDIATE")
    db.execute("DELETE FROM login_attempts WHERE expires<=?", (now,))
    attempt = db.execute("SELECT attempts FROM login_attempts WHERE address=?", (address,)).fetchone()
    if attempt and attempt["attempts"] >= 8:
        return 429, {"error": "Too many login attempts. Try again in 5 minutes."}, {}
    user = db.execute("SELECT * FROM admins WHERE username=?", (username,)).fetchone()
    expected = user["password_hash"] if user else f"{'0' * 32}.{'0' * 128}"
    actual = password_hash(password, expected.split(".")[0])
    if not secrets.compare_digest(actual, expected) or user is None:
        db.execute(
            "INSERT INTO login_attempts VALUES (?,1,?) ON CONFLICT(address) "
            "DO UPDATE SET attempts=attempts+1", (address, now + 300),
        )
        return 401, {"error": "Invalid username or password."}, {}
    db.execute("DELETE FROM login_attempts WHERE address=?", (address,))
    db.execute("DELETE FROM sessions WHERE expires<=? OR token_hash=?", (now, token_hash(previous)))
    token = secrets.token_urlsafe(32)
    db.execute("INSERT INTO sessions VALUES (?,?,?)", (token_hash(token), user["id"], now + SESSION_SECONDS))
    return 200, {"ok": True}, {"Set-Cookie": cookie_header(token, SESSION_SECONDS, secure=secure)}


def administer(db, resource, key, method, payload):
    if resource == "titles":
        if method == "GET" and key is None:
            return 200, {"titles": titles(db, admin=True), **taxonomy(db)}
        if method == "POST" and key is None:
            return 201, {"id": save_title(db, payload)}
        if key is not None and method in ("PUT", "DELETE"):
            if not record(db, "titles", key):
                return 404, {"error": "Title not found."}
            if method == "PUT":
                save_title(db, payload, key)
            else:
                db.execute("DELETE FROM titles WHERE id=?", (key,))
            return 200, {"id": key}
    if resource in ("categories", "genres"):
        if method == "GET" and key is None:
            return 200, taxonomy(db)
        if (key is None and method == "POST") or (key is not None and method in ("PUT", "DELETE")):
            if key is not None and not record(db, resource, key):
                return 404, {"error": "Entry not found."}
            if method == "DELETE":
                if resource == "categories" and db.execute(
                    "SELECT 1 FROM titles WHERE category_id=? LIMIT 1", (key,)
                ).fetchone():
                    raise Invalid("Move or delete titles in this category first.")
                db.execute(f"DELETE FROM {resource} WHERE id=?", (key,))
                return 200, {"id": key}
            form = fields(payload, "name episodic" if resource == "categories" else "name")
            name = string(form["name"], "Name", 60)
            if db.execute(f"SELECT 1 FROM {resource} WHERE casefold(name)=? AND id<>?",
                          (name.casefold(), key or 0)).fetchone():
                raise Invalid("That name already exists.")
            if resource == "categories":
                episodic = form["episodic"]
                if type(episodic) is not bool:
                    raise Invalid("Episode support must be true or false.")
                if key is not None and not episodic and db.execute(
                    "SELECT 1 FROM titles t WHERE category_id=? AND "
                    "(source='' OR EXISTS (SELECT 1 FROM episodes e WHERE e.title_id=t.id)) LIMIT 1",
                    (key,),
                ).fetchone():
                    raise Invalid("Move episodic titles or remove their episodes and add title videos first.")
                if key is None:
                    key = db.execute("INSERT INTO categories(name,episodic) VALUES (?,?)", (name, episodic)).lastrowid
                else:
                    db.execute("UPDATE categories SET name=?,episodic=? WHERE id=?", (name, episodic, key))
            elif key is None:
                key = db.execute("INSERT INTO genres(name) VALUES (?)", (name,)).lastrowid
            else:
                db.execute("UPDATE genres SET name=? WHERE id=?", (name, key))
            return (201 if method == "POST" else 200), {"id": key}
    return 405, {"error": "Method not allowed."}

