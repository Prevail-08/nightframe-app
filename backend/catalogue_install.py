"""Replay the reviewed release manifest through the existing acquisition queue."""

import json
from contextlib import closing
from pathlib import Path

from .acquisition import Acquisition, browser_evidence, intake, note, probe_candidate, read, review_rights
from .catalog import Invalid, fields
from .media_sources import now_text
from .storage import connect

MANIFEST = Path(__file__).with_name("reviewed_catalogue.json")


def load_manifest():
    release = fields(json.loads(MANIFEST.read_text(encoding="utf-8")), "version editions")
    if release["version"] != 1 or not isinstance(release["editions"], list):
        raise Invalid("Unsupported reviewed catalogue manifest.")
    entries = [fields(row, "record category genres review browser inspection") for row in release["editions"]]
    ids = [(row["record"]["provider"], row["record"]["external_id"]) for row in entries]
    if len(ids) != len(set(ids)):
        raise Invalid("The reviewed catalogue has duplicate editions.")
    return entries


def map_series(db, form):
    """Link only to a series with the reviewed name, year and category."""
    if form["episode"] is None:
        return
    match = db.execute("SELECT id FROM titles WHERE name=? AND year=? AND category_id=?",
                       (form["series"], form["year"], form["category_id"])).fetchall()
    if len(match) > 1:
        raise Invalid("More than one local series has this exact identity.")
    if not match:
        return
    key = match[0][0]
    position = (key, form["season"], form["episode"])
    existing = db.execute("SELECT name FROM episodes WHERE title_id=? AND season=? AND number=?", position).fetchone()
    if existing and existing["name"] != form["episode_name"]:
        raise Invalid("The local episode at this coordinate has a different title.")
    if not existing:
        db.execute("INSERT INTO episodes(title_id,season,number,name,source) VALUES (?,?,?,?,'')",
                   (*position, form["episode_name"]))
    form["target"] = f"local-{key}"


def prepare(db, resolver, discovery, row, key):
    item = read(db, key)
    if item["status"] != "pending":
        raise Invalid(f"The candidate is {item['status']}. Use the administrator workspace to review it.")
    if item["record"] != row["record"]:
        raise Invalid("The local candidate differs from the reviewed provider snapshot.")
    form = {**row["review"], "revision": item["revision"], "target": ""}
    category = db.execute("SELECT id FROM categories WHERE name=?", (row["category"],)).fetchone()
    if not category:
        raise Invalid("The catalogue category is missing.")
    form["category_id"] = category[0]
    with db:
        for name in row["genres"]:
            db.execute("INSERT OR IGNORE INTO genres(name) VALUES (?)", (name,))
        form["genre_ids"] = [db.execute("SELECT id FROM genres WHERE name=?", (name,)).fetchone()[0]
                             for name in row["genres"]]
    approved = review_rights(db, resolver, discovery, item, form)
    actual = probe_candidate(resolver, approved)
    if actual["verification"] != "verified":
        raise Invalid(actual.get("verification_error") or "The media could not be reverified.")
    if any(json.dumps(actual.get(field)) != json.dumps(row["inspection"].get(field))
           for field in ("preview_url", "video_codec", "dimensions", "size_bytes")):
        raise Invalid("The current rendition differs from the reviewed URL, codec, dimensions or byte length.")
    browser_evidence(row["browser"], {"review": approved, "inspection": actual})
    with db:
        db.execute("BEGIN IMMEDIATE")
        if read(db, key)["revision"] != item["revision"]:
            raise Invalid("The candidate changed during installation.")
        map_series(db, form)
        approved = review_rights(db, resolver, discovery, item, form)
        approved["reviewed_at"] = row["inspection"]["checked_at"]
        db.execute("UPDATE acquisition_candidates SET review=?,inspection=?,location=?,revision=revision+1,updated_at=? WHERE id=?",
                   (json.dumps(approved), json.dumps(actual), actual["preview_url"], now_text(), key))
        note(db, key, "reviewed", f"Reviewed release manifest; evidence recorded {approved['reviewed_at']}.")
        note(db, key, "inspected", "Current bounded runtime, byte ranges and encoding match the reviewed rendition.")
    return {"id": key, "revision": item["revision"] + 1, "browser": row["browser"]}


def install(database, resolver, discovery, entries, *, allow_noncommercial=False, progress=None):
    service, outcomes = Acquisition(), []
    with closing(connect(database)) as db:
        pending = []
        series = set()

        def flush():
            if pending:
                _, response = service.route(db, resolver, discovery, "acquisition-batch", "POST", "", {"items": pending})
                for result in response["items"]:
                    outcomes.append(result)
                    if progress:
                        progress(result)
                pending.clear()
                series.clear()

        for row in entries:
            rights = row["review"]
            identity = row["record"]["external_id"]
            if "-nc" in rights["license_url"] and not allow_noncommercial:
                outcomes.append({"edition": identity, "skipped": "Requires a noncommercial installation."})
                continue
            if rights["regions"] and resolver.region not in rights["regions"]:
                outcomes.append({"edition": identity, "skipped": "Restricted to a different catalogue region."})
                continue
            if rights["series"] in series or len(pending) == 12:
                flush()
            match = db.execute("SELECT id,status FROM acquisition_candidates WHERE provider=? AND external_id=?",
                               (row["record"]["provider"], identity)).fetchone()
            if match and match["status"] == "published":
                outcomes.append({"id": match["id"], "already_installed": True})
                continue
            key = match["id"] if match else intake(db, [row["record"]])[0]
            try:
                pending.append(prepare(db, resolver, discovery, row, key))
                if rights["series"]:
                    series.add(rights["series"])
            except Invalid as error:
                result = {"id": key, "edition": identity, "error": str(error)}
                outcomes.append(result)
                if progress:
                    progress(result)
        flush()
    return outcomes
