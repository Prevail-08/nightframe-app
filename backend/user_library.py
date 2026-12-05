"""Exact identity and conflict rules for the authenticated library."""

import json
import math
import re
import time
from urllib.parse import urlsplit

from .accounts import AccountError
from .catalog import Invalid, fields
from .downloads import describe, download_state
from .media_sources import catalog_key, coordinates, identifier, registered

EVENT = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
LANGUAGE = re.compile(r"[a-z]{2,3}(?:-[a-z0-9]{2,8}){0,3}")
PROGRESS = "identifier season episode position duration completed"


def milliseconds():
    return time.time_ns() // 1_000_000


def checked_identifier(value):
    if not isinstance(value, str):
        raise Invalid("Use a normalized catalogue identifier.")
    return identifier(value)


def event_id(value):
    if not isinstance(value, str) or not EVENT.fullmatch(value):
        raise Invalid("Use a valid request identifier.")
    return value


def preferences(db, key):
    row = db.execute("SELECT auto_next,subtitle,audio,quality,region FROM user_preferences WHERE user_id=?", (key,)).fetchone()
    return {**dict(row), "auto_next": bool(row["auto_next"])}


def update_preferences(db, key, payload):
    if not isinstance(payload, dict) or not payload or set(payload) - {"auto_next", "subtitle", "audio", "quality", "region"}:
        raise Invalid("Invalid preference fields.")
    values = preferences(db, key) | payload
    if type(values["auto_next"]) is not bool or type(values["quality"]) is not int or values["quality"] not in (0, 360, 480, 720, 1080, 1440, 2160):
        raise Invalid("Choose a supported playback preference.")
    region = values["region"]
    if not isinstance(region, str) or (region and not re.fullmatch(r"[A-Z]{2}", region)):
        raise Invalid("Use a two-letter country code or the server default.")
    for field, default in (("subtitle", "off"), ("audio", "original")):
        value = values[field]
        if not isinstance(value, str) or (value != default and not LANGUAGE.fullmatch(value)):
            raise Invalid("Use a valid language code, such as en or pt-br.")
    db.execute("UPDATE user_preferences SET auto_next=?,subtitle=?,audio=?,quality=?,region=? WHERE user_id=?",
               (values["auto_next"], values["subtitle"], values["audio"], values["quality"], region, key))
    return values


def watchlist(db, key):
    return [row[0] for row in db.execute("SELECT identifier FROM user_watchlist WHERE user_id=? AND saved=1 "
                                        "ORDER BY changed_at DESC,identifier", (key,))]


def set_saved(db, key, payload):
    form = fields(payload, "identifier saved")
    ident = checked_identifier(form["identifier"])
    if type(form["saved"]) is not bool:
        raise Invalid("Choose whether to save the title.")
    if db.execute("SELECT count(*) FROM user_watchlist WHERE user_id=?", (key,)).fetchone()[0] >= 2500 and not db.execute(
        "SELECT 1 FROM user_watchlist WHERE user_id=? AND identifier=?", (key, ident)
    ).fetchone():
        raise AccountError(409, "The watchlist has reached its capacity.")
    db.execute("INSERT INTO user_watchlist VALUES (?,?,?,?) ON CONFLICT(user_id,identifier) DO UPDATE "
               "SET saved=excluded.saved,changed_at=excluded.changed_at", (key, ident, form["saved"], milliseconds()))
    return watchlist(db, key)


def exact_coordinate(db, form):
    key = checked_identifier(form["identifier"])
    s, e = coordinates(form["season"], form["episode"])
    episode_id = None
    if key.startswith("local-"):
        local = catalog_key(key)
        if s >= 0:
            match = db.execute("SELECT id FROM episodes WHERE title_id=? AND season=? AND number=?", (local, s, e)).fetchone()
            if match is None:
                raise Invalid("That local episode does not exist.")
            episode_id = match[0]
        elif not db.execute("SELECT 1 FROM titles WHERE id=? AND NOT EXISTS (SELECT 1 FROM episodes WHERE title_id=?)",
                            (local, local)).fetchone():
            raise Invalid("Choose an exact local film or episode.")
    else:
        if not db.execute("SELECT 1 FROM media_targets WHERE identifier=? AND season=? AND episode=?", (key, s, e)).fetchone():
            raise Invalid("That playback identity is unavailable.")
        if s >= 0:
            episode_id = s * 100000 + e
    return key, s, e, episode_id


def public_progress(row):
    return {**{name: row[name] for name in ("identifier", "episode_id", "position", "duration", "watched_at", "revision")},
            "season": row["season"] if row["season"] >= 0 else None,
            "episode": row["episode"] if row["episode"] >= 0 else None,
            "completed": bool(row["completed"]), "hidden": bool(row["hidden"])}


def progress_rows(db, key):
    return [public_progress(row) for row in db.execute("SELECT * FROM user_progress WHERE user_id=? "
                                                      "ORDER BY watched_at DESC, revision DESC LIMIT 300", (key,))]


def recent_titles(rows, *, unfinished=False):
    results, encountered = [], set()
    for row in rows:
        if row["identifier"] in encountered:
            continue
        encountered.add(row["identifier"])
        if not unfinished or (not row["completed"] and not row["hidden"] and row["position"] >= 1):
            results.append(row)
    return results


def progress_values(db, form):
    ident, season, episode, episode_id = exact_coordinate(db, form)
    position, duration, complete = form["position"], form["duration"], form["completed"]
    if not all(type(n) in (int, float) and 0 <= n <= 604800 and math.isfinite(n) for n in (position, duration)):
        raise Invalid("Enter a valid playback position and duration.")
    if duration <= 0 or position > duration or type(complete) is not bool or (position < 1 and not complete):
        raise Invalid("Viewing progress requires actual playback.")
    if complete and position < duration * .98:
        raise Invalid("Completion requires reaching the end.")
    return ident, season, episode, episode_id, position, duration, int(complete)


def write_progress(db, user, payload):
    form = fields(payload, PROGRESS + " revision event_id")
    ident, season, episode, episode_id, position, duration, complete = progress_values(db, form)
    revision, event = form["revision"], event_id(form["event_id"])
    if type(revision) is not int or not 0 <= revision <= 2**31 - 1:
        raise Invalid("Use the current progress revision.")
    key = (user, ident, season, episode)
    sql = "SELECT * FROM user_progress WHERE user_id=? AND identifier=? AND season=? AND episode=?"
    existing = db.execute(sql, key).fetchone()
    if existing and existing["event_id"] == event:
        return 200, {"entry": public_progress(existing)}
    if revision != (existing["revision"] if existing else 0):
        return 409, {"error": "Viewing progress changed on another device.", "entry": public_progress(existing) if existing else None}
    at = milliseconds()
    if existing:
        db.execute("UPDATE user_progress SET episode_id=?,position=?,duration=?,completed=?,watched_at=?,revision=?,event_id=? "
                   "WHERE user_id=? AND identifier=? AND season=? AND episode=?",
                   (episode_id, position, duration, complete, at, revision + 1, event, *key))
    else:
        db.execute("INSERT INTO user_progress VALUES (?,?,?,?,?,?,?,?,0,?,?,?)",
                   (*key, episode_id, position, duration, complete, at, 1, event))
    return 200, {"entry": public_progress(db.execute(sql, key).fetchone())}


def hide_progress(db, user, payload):
    form = fields(payload, "identifier season episode hidden")
    key, s, e, _ = exact_coordinate(db, form)
    if type(form["hidden"]) is not bool:
        raise Invalid("Choose whether to hide the title from Continue watching.")
    db.execute("UPDATE user_progress SET hidden=? WHERE user_id=? AND identifier=? AND season=? AND episode=?",
               (form["hidden"], user, key, s, e))


def merge(db, user, payload):
    form = fields(payload, "watchlist progress")
    saved, played = form["watchlist"], form["progress"]
    if not isinstance(saved, list) or len(saved) > 500 or not isinstance(played, list) or len(played) > 300:
        raise Invalid("The device library is too large to import in one request.")
    counts = {"watchlist": 0, "progress": 0, "skipped": 0}
    room = max(0, 2500 - db.execute("SELECT count(*) FROM user_watchlist WHERE user_id=?", (user,)).fetchone()[0])
    now = milliseconds()
    for raw in saved:
        try:
            ident = checked_identifier(raw)
        except Invalid:
            counts["skipped"] += 1
            continue
        if counts["watchlist"] < room:
            counts["watchlist"] += db.execute("INSERT OR IGNORE INTO user_watchlist VALUES (?,?,1,?)", (user, ident, now)).rowcount
    for raw in played:
        try:
            entry = fields(raw, PROGRESS + " watched_at")
            ident, s, e, eid, pos, duration, completed = progress_values(db, entry)
            at = entry["watched_at"]
            if type(at) is not int or at < 0:
                raise Invalid("Invalid playback timestamp.")
        except Invalid:
            counts["skipped"] += 1
            continue
        counts["progress"] += db.execute("INSERT OR IGNORE INTO user_progress VALUES (?,?,?,?,?,?,?,?,0,?,1,'import')",
                                        (user, ident, s, e, eid, pos, duration, completed, min(at, now))).rowcount
    return counts


def requests(db, user):
    return [dict(row) for row in db.execute("SELECT request_id,identifier,season,episode,source_id,label,filename,artwork,requested_at "
                                          "FROM user_download_requests WHERE user_id=? ORDER BY requested_at DESC LIMIT 100", (user,))]


def add_request(db, resolver, user, payload):
    form = fields(payload, "request_id source_id subtitle")
    request = event_id(form["request_id"])
    key, subtitle = form["source_id"], form["subtitle"]
    if type(key) is not int or not 0 < key <= 2**31 - 1 or (subtitle is not None and (type(subtitle) is not int or not 0 <= subtitle < 20)):
        raise Invalid("Choose a verified download source.")
    if db.execute("SELECT 1 FROM user_download_requests WHERE user_id=? AND request_id=?", (user, request)).fetchone():
        return
    source = registered(db, source_id=key)
    if not source or download_state(source[0], resolver) != "ready":
        raise AccountError(404, "This download is currently unavailable.")
    row, item = source[0], describe(source[0])
    filename = item["filename"]
    if subtitle is not None:
        track = next((track for track in item["subtitles"] if urlsplit(track["url"]).query == f"subtitle={subtitle}"), None)
        if not track:
            raise Invalid("That subtitle is unavailable.")
        filename = filename.rsplit(".", 1)[0] + "." + track["language"] + ".vtt"
    meta = json.loads(row["metadata"])
    db.execute("INSERT INTO user_download_requests VALUES (?,?,?,?,?,?,?,?,?,?)",
               (user, request, row["identifier"], row["season"], row["episode"], key, meta.get("episode_name") or meta["name"],
                filename, meta.get("still_url") or meta.get("poster_url"), milliseconds()))
    db.execute("DELETE FROM user_download_requests WHERE user_id=? AND request_id NOT IN (SELECT request_id FROM user_download_requests "
               "WHERE user_id=? ORDER BY requested_at DESC LIMIT 100)", (user, user))


def snapshot(db, user):
    played = progress_rows(db, user)
    return {"watchlist": watchlist(db, user), "progress": played, "history": recent_titles(played),
            "continue_watching": recent_titles(played, unfinished=True), "downloads": requests(db, user),
            "preferences": preferences(db, user)}
