"""Candidate intake, evidence review, verification, publication and source maintenance."""

import json
import re
import unicodedata
from contextlib import closing
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from .acquisition_providers import Providers, clean, https, whole
from .catalog import Invalid, asset, fields, integer, record, save_title, titles
from .discovery import arguments
from .media_probe import public_url
from .media_sources import (
    bounded_text,
    catalog_detail,
    catalog_key,
    coordinates,
    exact_episode,
    identifier,
    now_text,
    registered,
    save_target,
    snapshot,
    source_configuration,
    source_insert,
)
from .provider_http import ProviderError
from .storage import connect

REVIEW_AGE = timedelta(hours=24)
ACTIVE = ("pending", "rejected", "published", "withdrawn")
BASIS = {"public_domain", "creative_commons", "permission", "official_embed"}
LABELS = {"feature": "Feature film", "documentary": "Documentary", "episode": "Episode",
          "animation": "Animated film", "animated_short": "Animated short", "anime": "Anime", "cartoon": "Cartoon"}
GENERIC = {"archive.org", "commons.wikimedia.org", "youtube.com", "www.youtube.com", "wikimedia.org"}


def normalized(value):
    value = unicodedata.normalize("NFKD", str(value or "").casefold())
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in value if not unicodedata.combining(c))))


def title_key(name, year):
    if year:
        name = re.split(rf"\s*[(\[]\s*{year}\b", name, maxsplit=1)[0]
    return normalized(name)


def valid_links(value, name, minimum=1):
    if not isinstance(value, list) or not minimum <= len(value) <= 8 or any(not https(url) for url in value):
        raise Invalid(f"Provide {minimum}–8 HTTPS links for {name}.")
    links = list(dict.fromkeys(value))
    if len(links) < minimum:
        raise Invalid(f"Provide distinct links for {name}.")
    return links


def note(db, key, event, detail):
    db.execute("INSERT INTO acquisition_events(candidate_id,event,detail,created_at) VALUES (?,?,?,?)",
               (key, event, clean(detail, 900), now_text()))


def read(db, key):
    row = db.execute("SELECT * FROM acquisition_candidates WHERE id=?", (key,)).fetchone()
    if not row:
        raise Invalid("Choose an existing acquisition candidate.")
    item = dict(row)
    for name in ("record", "review", "inspection"):
        item[name] = json.loads(item[name]) if item[name] else None
    return item


def lock(db, key, expected, statuses=("pending",)):
    if type(expected) is not int:
        raise Invalid("Provide the current candidate revision.")
    item = read(db, key)
    if item["revision"] != expected or item["status"] not in statuses:
        raise Invalid("This candidate changed or is closed. Refresh before continuing.")
    return item


def intake(db, entries):
    ids = []
    with db:
        db.execute("BEGIN IMMEDIATE")
        for entry in entries:
            if not entry["name"] or not entry["page"]:
                continue
            now = now_text()
            result = db.execute("INSERT OR IGNORE INTO acquisition_candidates(provider,external_id,record,discovered_at,updated_at)"
                                " VALUES (?,?,?,?,?)", (entry["provider"], entry["external_id"], json.dumps(entry), now, now))
            item = db.execute("SELECT id FROM acquisition_candidates WHERE provider=? AND external_id=?",
                              (entry["provider"], entry["external_id"])).fetchone()[0]
            if result.rowcount:
                note(db, item, "discovered", entry["page"])
            ids.append(item)
    return list(dict.fromkeys(ids))


def public_list(db, options):
    status = options.get("status", "")
    if status and status not in ACTIVE:
        raise Invalid("Choose a valid candidate status.")
    provider = options.get("provider", "")
    if provider and provider not in {"archive", "commons", "loc", "youtube"}:
        raise Invalid("Choose an acquisition provider.")
    try:
        minimum = int(options.get("minutes", 0) or 0) * 60
        height = int(options.get("height", 0) or 0)
        requested_year = int(options.get("year", 0) or 0)
        page = int(options.get("page", 1) or 1)
        if minimum not in range(604801) or height not in range(8193) or requested_year not in range(2201) or not 1 <= page <= 10000:
            raise ValueError
    except ValueError:
        raise Invalid("Enter valid numeric filters.") from None
    q, genre, license_name = [normalized(bounded_text(options.get(field, ""), field, 120)) for field in ("q", "genre", "license")]
    output = []
    # Read only metadata until assembling the requested page.
    rows = db.execute("SELECT id,record FROM acquisition_candidates WHERE (?='' OR provider=?) AND (?='' OR status=?) ORDER BY id DESC",
                      (provider, provider, status, status))
    for key, stored in rows:
        entry = json.loads(stored)
        if (q not in normalized(entry["name"] + " " + entry["description"])
            or genre not in normalized(" ".join(entry["genres"]))
            or license_name not in normalized(entry["license_url"] + " " + entry["rights"])
            or minimum and (entry["runtime"] or 0) < minimum
            or requested_year and requested_year != entry["year"]
            or height and max((f["height"] or 0 for f in entry["sources"]), default=0) < height):
            continue
        output.append(key)
    offset = (page - 1) * 20
    return {"items": [read(db, key) for key in output[offset:offset + 20]], "total": len(output), "page": page}


def history(db, key):
    return [dict(row) for row in db.execute("SELECT event,detail,created_at FROM acquisition_events WHERE candidate_id=? "
                                           "ORDER BY id DESC LIMIT 80", (key,))]


def inspect_row(db, key):
    item = read(db, key)
    item["history"] = history(db, key)
    item["registered_sources"] = [
        registered(db, source_id=row[0])[0] for row in db.execute("SELECT source_id FROM acquisition_sources WHERE candidate_id=?", (key,))
    ]
    item["duplicates"] = duplicate_hints(db, item)
    return item


def duplicate_hints(db, item):
    entry = item["record"]
    matches = []
    for other in db.execute("SELECT id,record,status FROM acquisition_candidates WHERE id<>?", (item["id"],)):
        row = json.loads(other["record"])
        shared = any(row["identifiers"].get(k) == value for k, value in entry["identifiers"].items())
        same_title = row["year"] == entry["year"] and (
            title_key(row["name"], row["year"]) == title_key(entry["name"], entry["year"])
        )
        if shared or same_title:
            matches.append({"candidate_id": other["id"], "status": other["status"], "reason": "external identifier" if shared else "title and year"})
    return matches[:20]


def target_match(db, discovery, entry, target_id, season, episode):
    key = identifier(target_id)
    target = catalog_detail(db, discovery, key)
    matched_episode = exact_episode(discovery, target, key, season, episode)
    for k, value in entry["identifiers"].items():
        if (key in (f"{k}-{value}", f"tmdb-{value}" if k == "tmdb" else "")
            or str((target.get("provider_ids") or {}).get(k, "")) == value):
            return key, target, matched_episode, {"level": "identifier", "signals": [k]}
    signals = []
    if normalized(entry["name"]) in {normalized(target.get("name")), normalized(target.get("original_title"))}:
        signals.append("title")
    target_year = target.get("year") or whole((target.get("release_date") or "")[:4])
    if target_year and target_year == entry["year"]:
        signals.append("year")
    if target.get("runtime") and entry["runtime"] and abs(target["runtime"] * 60 - entry["runtime"]) < 420:
        signals.append("runtime")
    names = [member.get("name") for member in target.get("crew", []) if isinstance(member, dict)]
    if entry["creator"] and any(normalized(entry["creator"]) == normalized(name) for name in names):
        signals.append("creator")
    language = normalized(target.get("original_language"))
    if language and language == normalized(entry["language"]):
        signals.append("language")
    return key, target, matched_episode, {"level": "likely" if len(signals) >= 3 else "uncertain", "signals": signals}


def review_rights(db, resolver, discovery, item, payload):
    form = fields(payload, "revision source_index subtitle_tracks basis evidence rights_note license_url attribution regions worldwide "
                  "download offline conditions expiry verified target identity_evidence title year description artwork "
                  "category_id genre_ids kind season episode series episode_name minimum_seconds")
    entry = item["record"]
    index = integer(form["source_index"], "Source option", 0, len(entry["sources"]) - 1)
    chosen = entry["sources"][index]
    basis = form["basis"]
    if not isinstance(basis, str) or basis not in BASIS or form["verified"] is not True:
        raise Invalid("Confirm you reviewed the source edition, rights holder, and permitted use.")
    evidence = valid_links(form["evidence"], "rights evidence", 2 if basis in {"public_domain", "official_embed"} else 1)
    if all(urlsplit(url).hostname in GENERIC for url in evidence):
        raise Invalid("Include an independent rights record or an official creator or archive source.")
    notes = bounded_text(form["rights_note"], "rights assessment", 460, True)
    conditions = bounded_text(form["conditions"], "distribution and modification conditions", 180, True)
    attribution = bounded_text(form["attribution"], "attribution", 400, True)
    license_url = bounded_text(form["license_url"], "licence URL", 2048)
    if basis == "creative_commons" and not re.fullmatch(
        r"https://creativecommons\.org/(?:publicdomain/zero/1\.0|licenses/by(?:-nc)?(?:-sa|-nd)?/[1-4]\.[05](?:/[a-z]{2})?)/?",
        license_url,
    ):
        raise Invalid("Use the canonical Creative Commons licence or CC0 link.")
    if basis == "creative_commons" and "-nc" in license_url and not re.search(r"non.?commercial", conditions, re.IGNORECASE):
        raise Invalid("Record the noncommercial restriction and the scope of permitted use.")
    if basis == "creative_commons" and "-nd" in license_url and not re.search(r"unmodified|no derivatives", conditions, re.IGNORECASE):
        raise Invalid("Record the no-derivatives condition for the exact unmodified edition.")
    if type(form["worldwide"]) is not bool or not isinstance(form["regions"], list):
        raise Invalid("Set the territorial scope explicitly.")
    regions = form["regions"]
    if bool(regions) == form["worldwide"] or basis == "public_domain" and not regions:
        raise Invalid("List the cleared territories for a public-domain finding. Otherwise choose worldwide or list territories.")
    if any(not isinstance(region, str) or not re.fullmatch(r"[A-Z]{2}", region) for region in regions):
        raise Invalid("Enter two-letter territory codes.")
    claims = entry.get("region_claim") or {}
    if claims and (form["worldwide"] or any(c in claims.get("blocked", []) for c in regions)
                   or "allowed" in claims and not set(regions) <= set(claims["allowed"])):
        raise Invalid("The requested territory conflicts with the publisher's restrictions.")
    embedded = chosen["format"] == "embed"
    download, offline = form["download"], form["offline"]
    if type(download) is not bool or type(offline) is not bool or offline and not download:
        raise Invalid("Confirm download and offline permissions separately.")
    if embedded != (basis == "official_embed") or embedded and (entry["provider"] != "youtube" or download or offline):
        raise Invalid("Official embeds require embed authorization and only stream through their own player.")
    kind = bounded_text(form["kind"], "edition type", 20, True)
    brief_animation = kind == "animated_short" or kind in {"anime", "cartoon"} and form["episode"] is not None
    minimum = integer(form["minimum_seconds"], "Complete edition minimum runtime", 60 if brief_animation else 900, 86400)
    if kind not in LABELS or kind in {"feature", "animation", "anime"} and form["episode"] is None and minimum < 3600:
        raise Invalid("A feature-length edition must be at least 60 minutes.")
    season, episode = coordinates(form["season"], form["episode"])
    if (kind == "episode" and episode < 0) or (episode >= 0 and kind not in {"episode", "anime", "cartoon"}):
        raise Invalid("Select the correct format and explicit season and episode coordinates.")
    source = source_configuration({
        "label": "Reviewed archive edition", "location": chosen["url"], "format": chosen["format"],
        "authorization": f"{basis} · {notes} · {conditions}",
        "license_url": license_url, "attribution": attribution, "regions": regions,
        "stream_allowed": True, "download_allowed": download, "offline_allowed": offline,
        "expires_at": form["expiry"] or None, "download_delivery": "cors" if download and "://" in chosen["url"] else "local",
        "subtitle_tracks": form["subtitle_tracks"], "audio_tracks": [],
    }, resolver.origins)
    if source["expires_at"] and source["expires_at"] <= now_text():
        raise Invalid("The licence has already expired.")
    if form["target"]:
        key, _, _, match = target_match(db, discovery, entry, form["target"], season, episode)
        identity_evidence = valid_links(form["identity_evidence"], "catalogue match evidence")
    else:
        key, match, identity_evidence = None, {"level": "new", "signals": []}, []
    metadata = {
        "name": bounded_text(form["series"] if episode >= 0 else form["title"], "catalogue title", 160, True),
        "description": bounded_text(form["description"], "description", 5000, True),
        "year": integer(form["year"], "original release year", 1888, datetime.now().year + 1),
        "rating": 0, "category_id": integer(form["category_id"], "category", 1, 2**31 - 1),
        "poster": asset(form["artwork"], "reviewed artwork", optional=True), "source": "", "genre_ids": form["genre_ids"],
        "episodes": [] if episode < 0 else [{"season": max(1, season), "number": episode,
                                            "name": bounded_text(form["episode_name"], "episode title", 160, True), "source": ""}],
    }
    if metadata["poster"].startswith("http:"):
        raise Invalid("Remote artwork must use HTTPS.")
    category = record(db, "categories", metadata["category_id"])
    if not category or episode >= 0 and not category["episodic"]:
        raise Invalid("Choose a catalogue category that supports this edition.")
    if not isinstance(form["genre_ids"], list) or any(type(g) is not int or not record(db, "genres", g) for g in form["genre_ids"]):
        raise Invalid("Choose existing genres.")
    return {"basis": basis, "evidence": evidence, "identity_evidence": identity_evidence, "match": match, "target": key,
            "source": source, "metadata": metadata, "kind": kind, "season": season, "episode": episode,
            "reviewed_at": now_text(), "minimum": minimum}


def probe_candidate(resolver, review):
    source = review["source"]
    checked = resolver.inspect(source, confirmed_embed=source["protocol"] == "embed", detailed=True)
    if checked["verification"] == "verified" and source["protocol"] == "progressive":
        if not checked.get("dimensions") or not checked.get("video_codec"):
            checked.update(verification="invalid", verification_error="Could not verify the encoded dimensions and codec.")
        elif (checked.get("duration") or 0) < review["minimum"]:
            checked.update(verification="invalid", verification_error="The file is shorter than the reviewed full edition.")
    return {**checked, "checked_at": now_text(), "preview_url": public_url(source["location"])}


def browser_evidence(payload, row):
    form = fields(payload, "started seeked duration width height")
    review, inspection = row["review"], row["inspection"]
    if form["started"] is not True or form["seeked"] is not True:
        raise Invalid("Confirm real browser playback and a successful seek in the reviewed edition.")
    duration = integer(form["duration"], "observed duration in seconds", review["minimum"], 86400)
    dims = None
    if review["source"]["protocol"] != "embed":
        dims = tuple(integer(form[key], "decoded dimension", 1, 8192) for key in ("width", "height"))
    if inspection.get("duration") and abs(duration - inspection["duration"]) > 10:
        raise Invalid("Observed runtime does not match the inspected rendition.")
    return {"duration": duration, "dimensions": dims, "attested_at": now_text()}


def approved_inspection(item):
    review, checked = item["review"], item["inspection"]
    if not review or not checked or checked["verification"] not in {"verified", "attested"}:
        raise Invalid("Save a rights review and pass source verification first.")
    recent = (datetime.now(timezone.utc) - REVIEW_AGE).strftime("%Y-%m-%dT%H:%M:%SZ")
    if checked["checked_at"] < recent:
        raise Invalid("Run a fresh media inspection before publication.")
    if review["source"]["expires_at"] and review["source"]["expires_at"] <= now_text():
        raise Invalid("The approved licence period has expired.")
    return review, checked


def install_source(db, resolver, item, review, checked, key, coords, title, episode, actual):
    local = key.startswith("local-")
    meta = snapshot(title, episode)
    meta["edition"] = {"label": LABELS[review["kind"]], "runtime_seconds": actual["duration"],
                       "order": 3 if review["kind"] == "animated_short" else 2}
    target = save_target(db, key, *coords, meta, local_title_id=title["id"] if local else None,
                         local_episode_id=(episode or {}).get("id") if local else None,
                         provider_episode_id=(episode or {}).get("id") if not local else None)
    source = {**review["source"]}
    dimensions = checked.get("dimensions") or actual["dimensions"]
    if dimensions:
        source["width"], source["height"] = dimensions
        source["label"] = f"{source['height']}p · {source['format'].upper()}"
    if source["format"] == "embed":
        source["label"] = "Official YouTube player"
    new_id = source_insert(db, target, source)
    resolver.apply_verification(db, registered(db, source_id=new_id)[0], checked)
    db.execute("INSERT INTO acquisition_sources VALUES (?,?)", (item["id"], new_id))
    return new_id


def publish(db, resolver, discovery, key, revision, browser):
    item = lock(db, key, revision)
    review, checked = approved_inspection(item)
    actual = browser_evidence(browser, item)
    external = review["target"]
    remote = None
    coords = (review["season"], review["episode"])
    if external and not external.startswith("local-"):
        remote = catalog_detail(db, discovery, external)
        remote_ep = exact_episode(discovery, remote, external, *coords)
    with db:
        db.execute("BEGIN IMMEDIATE")
        item = lock(db, key, revision)
        approved_inspection(item)
        if db.execute("SELECT 1 FROM media_sources WHERE location=?", (review["source"]["location"],)).fetchone():
            raise Invalid("This exact media source is already registered. Review the existing mapping.")
        if any(row["reason"] == "external identifier" and row["status"] == "published" for row in duplicate_hints(db, item)):
            raise Invalid("An acquired title with this external identifier is already published.")
        metadata = review["metadata"]
        coords_local = (max(1, coords[0]), coords[1]) if coords[0] >= 0 else coords
        if external and external.startswith("local-"):
            local = catalog_key(external)
            local_row = catalog_detail(db, discovery, external)
            local_ep = exact_episode(discovery, local_row, external, *coords_local)
        else:
            if db.execute("SELECT 1 FROM titles WHERE casefold(name)=? AND year=?",
                          (metadata["name"].casefold(), metadata["year"])).fetchone():
                raise Invalid("A local title has this name and year. Review and explicitly match its local ID.")
            local = save_title(db, metadata)
            local_row = titles(db, key=local)[0]
            local_ep = local_row["episodes"][0] if local_row["episodes"] else None
        source_id = install_source(db, resolver, item, review, checked, f"local-{local}", coords_local, local_row, local_ep, actual)
        if remote:
            install_source(db, resolver, item, review, checked, external, coords, remote, remote_ep, actual)
        db.execute("INSERT OR IGNORE INTO portfolio_titles(title_id) VALUES (?)", (local,))
        db.execute("UPDATE acquisition_candidates SET status='published', inspection=?, revision=revision+1, updated_at=? WHERE id=?",
                   (json.dumps({**checked, "browser": actual}), now_text(), key))
        note(db, key, "published", f"Local title {local}; verified source {source_id}")
    return {"id": key, "title_id": local, "source_id": source_id}


def withdraw(db, key, revision, reason):
    with db:
        db.execute("BEGIN IMMEDIATE")
        item = lock(db, key, revision, ("pending", "published", "rejected"))
        state = "withdrawn" if item["status"] == "published" else "rejected"
        if state == "withdrawn":
            db.execute("UPDATE media_sources SET enabled=0, revision=revision+1 WHERE id IN "
                       "(SELECT source_id FROM acquisition_sources WHERE candidate_id=?)", (key,))
        db.execute("UPDATE acquisition_candidates SET status=?,revision=revision+1,updated_at=? WHERE id=?",
                   (state, now_text(), key))
        note(db, key, state, reason)
    return inspect_row(db, key)


def recheck(db, resolver, key, providers=None):
    item = read(db, key)
    if item["status"] != "published":
        raise Invalid("Recheck only published candidates.")
    sources = inspect_row(db, key)["registered_sources"]
    if not sources:
        return withdraw(db, key, item["revision"], "All registered sources were removed.")
    src = sources[0]
    if src["expires_at"] and src["expires_at"] <= now_text():
        return withdraw(db, key, item["revision"], "Recorded rights expired.")
    if providers:
        try:
            providers.adapter(item["provider"]).detail(item["external_id"])
        except ProviderError as error:
            if error.code in {"not_found", "withdrawn"}:
                return withdraw(db, key, item["revision"], "The provider removed the item or withdrew embedding.")
            with db:
                note(db, key, "provider check delayed", error.code)
        except Invalid:
            with db:
                note(db, key, "provider changed", "The provider returned a changed record. Review the edition and rights manually.")
    if src["protocol"] == "embed":
        with db:
            note(db, key, "recheck", "Official player requires manual playback and channel policy recheck.")
        return inspect_row(db, key)
    checked = resolver.inspect(src, detailed=True)
    previous = item["inspection"]
    if checked["verification"] == "missing":
        return withdraw(db, key, item["revision"], checked.get("verification_error", "Source disappeared."))
    if checked["verification"] == "verified" and previous.get("size_bytes") != checked.get("size_bytes"):
        return withdraw(db, key, item["revision"], "The media size changed. Review the replacement edition.")
    if checked["verification"] == "invalid":
        return withdraw(db, key, item["revision"], checked.get("verification_error", "Source no longer validates."))
    with db:
        db.execute("BEGIN IMMEDIATE")
        lock(db, key, item["revision"], ("published",))
        for current in sources:
            resolver.apply_verification(db, current, checked)
        db.execute("UPDATE acquisition_candidates SET updated_at=?,revision=revision+1 WHERE id=?", (now_text(), key))
        note(db, key, "rechecked", checked.get("verification_error") or checked["verification"])
    return inspect_row(db, key)


class Acquisition:
    def __init__(self):
        self.providers = Providers()

    def discover(self, db, provider, query, exact=False):
        adapter = self.providers.adapter(provider)
        query = bounded_text(query, "query or source ID", 180, True)
        if not exact and len(query) < 2:
            raise Invalid("Enter at least two search characters.")
        ids = [query] if exact else adapter.search(query)
        entries, errors = [], []
        for key in list(dict.fromkeys(k for k in ids if isinstance(k, str)))[:8]:
            try:
                entries.append(adapter.detail(key))
            except (Invalid, ProviderError) as error:
                if exact:
                    raise
                errors.append({"external_id": key, "reason": error.code if isinstance(error, ProviderError) else str(error)})
                if isinstance(error, ProviderError) and error.code == "rate_limited":
                    break
        return {"items": [inspect_row(db, key) for key in intake(db, entries)], "issues": errors}

    def route(self, db, resolver, discovery, route, method, query, payload):
        if route == "acquisition-candidates" and method == "GET":
            return 200, public_list(db, arguments(query, ("provider", "status", "q", "genre", "license", "minutes", "height", "year", "page")))
        if query:
            raise Invalid("This acquisition action does not accept URL parameters.")
        if route == "acquisition-candidates" and method == "POST":
            form = fields(payload, "provider query exact")
            if type(form["exact"]) is not bool or not isinstance(form["provider"], str):
                raise Invalid("Choose a provider and search mode.")
            return 200, self.discover(db, form["provider"], form["query"], form["exact"])
        if route == "acquisition-batch" and method == "POST":
            form = fields(payload, "items")
            if not isinstance(form["items"], list) or not 1 <= len(form["items"]) <= 12:
                raise Invalid("Select 1–12 independently tested candidates.")
            entries = [fields(row, "id revision browser") for row in form["items"]]
            keys = [integer(data["id"], "candidate", 1, 2**31 - 1) for data in entries]
            if len(set(keys)) != len(keys):
                raise Invalid("List each candidate only once per batch.")
            results = []
            for key, data in zip(keys, entries, strict=True):
                try:
                    results.append(publish(db, resolver, discovery, key, data["revision"], data["browser"]))
                except Invalid as error:
                    results.append({"id": key, "error": str(error)})
                except ProviderError as error:
                    results.append({"id": key, "error": "Catalogue verification failed. Try again later.", "issue": error.public()})
            return 200, {"items": results}
        match = re.fullmatch(r"acquisition-candidates/([1-9][0-9]{0,9})(?:/(review|probe|approve|reject|recheck|match))?", route)
        if not match:
            return 404, {"error": "Acquisition endpoint not found."}
        key, action = int(match[1]), match[2]
        if not action and method == "GET":
            return 200, inspect_row(db, key)
        if method != "POST":
            return 405, {"error": "Use the supported acquisition method."}
        if action == "review":
            item = read(db, key)
            review = review_rights(db, resolver, discovery, item, payload)
            with db:
                db.execute("BEGIN IMMEDIATE")
                lock(db, key, payload.get("revision"), ("pending", "rejected"))
                db.execute("UPDATE acquisition_candidates SET review=?,location=?,inspection=NULL,status='pending', "
                           "revision=revision+1,updated_at=? WHERE id=?", (json.dumps(review), review["source"]["location"], now_text(), key))
                note(db, key, "reviewed", review["basis"])
        elif action == "probe":
            form = fields(payload, "revision")
            item = lock(db, key, form["revision"])
            if not item["review"]:
                raise Invalid("Save a rights review before inspecting media.")
            checked = probe_candidate(resolver, item["review"])
            with db:
                db.execute("BEGIN IMMEDIATE")
                lock(db, key, form["revision"])
                db.execute("UPDATE acquisition_candidates SET inspection=?,revision=revision+1,updated_at=? WHERE id=?",
                           (json.dumps(checked), now_text(), key))
                note(db, key, "inspected", checked.get("verification_error") or checked["verification"])
        elif action == "match":
            form = fields(payload, "target season episode")
            season, episode = coordinates(form["season"], form["episode"])
            target, title, selected, evidence = target_match(db, discovery, read(db, key)["record"], form["target"], season, episode)
            return 200, {"target": target, "title": title["name"], "episode": (selected or {}).get("name"), **evidence}
        elif action == "approve":
            form = fields(payload, "revision browser")
            return 201, publish(db, resolver, discovery, key, form["revision"], form["browser"])
        elif action == "reject":
            form = fields(payload, "revision reason")
            return 200, withdraw(db, key, form["revision"], bounded_text(form["reason"], "reason", 750, True))
        elif action == "recheck":
            fields(payload, "")
            return 200, recheck(db, resolver, key, self.providers)
        else:
            return 404, {"error": "Acquisition action not found."}
        return 200, inspect_row(db, key)


def maintenance(database, resolver, *, limit=8, include_existing=False):
    with closing(connect(database)) as db:
        ids = [row[0] for row in db.execute("SELECT id FROM acquisition_candidates WHERE status='published' ORDER BY updated_at,id LIMIT ?", (limit,))]
        providers = Providers()
        results = [recheck(db, resolver, key, providers) for key in ids]
        if include_existing:
            sources = db.execute("SELECT id FROM media_sources WHERE enabled=1 AND protocol<>'embed' AND "
                                 "id NOT IN (SELECT source_id FROM acquisition_sources) "
                                 "ORDER BY verified_at,id LIMIT ?", (limit,)).fetchall()
            for row in sources:
                src = registered(db, source_id=row["id"])[0]
                checked = resolver.inspect(src)
                with db:
                    resolver.apply_verification(db, src, checked)
                results.append({"id": src["id"], "status": checked["verification"],
                                "history": [{"detail": checked.get("verification_error", ""), "event": "legacy source"}]})
        return results
