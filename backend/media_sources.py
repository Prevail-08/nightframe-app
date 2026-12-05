"""Catalog identity, rights and media selection for web and native clients."""

import json
import os
import re
from datetime import datetime, timezone
from urllib.parse import urlencode

from .availability import annotate_local
from .catalog import Invalid, titles
from .discovery import REMOTE_ID, arguments, number
from .external_players import ExternalPlayers, external_provider, nexstream_location
from .media_probe import (
    ProbeError,
    fetch_prefix,
    media_origins,
    public_url,
    url_parts,
    validate_location,
    verify_source,
)

IDENTIFIER = re.compile(rf"(?:local-[1-9][0-9]{{0,9}}|{REMOTE_ID})")
FORMATS = {"mp4": "progressive", "webm": "progressive", "hls": "hls", "embed": "embed"}
PROTOCOLS = frozenset(FORMATS.values())
MIME = {"mp4": "video/mp4", "webm": "video/webm", "hls": "application/vnd.apple.mpegurl", "embed": "text/html"}
FIELDS = ("label", "location", "protocol", "format", "width", "height", "audio_tracks", "subtitle_tracks", "regions",
          "authorization", "license_url", "attribution", "stream_allowed", "download_allowed", "offline_allowed",
          "enabled", "expires_at", "download_delivery")
JSON_FIELDS = ("audio_tracks", "subtitle_tracks", "regions", "variants")
PLAYABLE = {"verified", "attested"}
HUMAN_KIND = {"movie": "Movies", "tv": "Series", "anime": "Anime", "cartoon": "Cartoons"}


def configured_origins(root):
    value = ""
    if (root / ".env").is_file():
        for line in (root / ".env").read_text(encoding="utf-8-sig").splitlines():
            key, sep, text = line.partition("=")
            if sep and key.strip() == "NIGHTFRAME_MEDIA_ORIGINS":
                value = text.strip().strip("'\"")
    return media_origins(os.environ.get("NIGHTFRAME_MEDIA_ORIGINS", value))


def identifier(value):
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        raise Invalid("Choose an exact catalogue identifier.")
    if re.fullmatch(r"[1-9][0-9]{0,9}", value):
        value = "local-" + value
    if not IDENTIFIER.fullmatch(value):
        raise Invalid("Choose an exact catalogue identifier.")
    return value


def catalog_key(key):
    return int(key[6:]) if key.startswith("local-") else key


def coordinates(season, episode):
    if season is None and episode is None:
        return -1, -1
    if type(season) is not int or type(episode) is not int or not 0 <= season <= 99999 or not 1 <= episode <= 99999:
        raise Invalid("Provide both a valid season and episode number.")
    return season, episode


def coordinates_query(options):
    season, episode = options.get("season"), options.get("episode")
    return coordinates(number(season, 99999, "season", 0) if season is not None else None,
                       number(episode, 99999, "episode") if episode is not None else None)


def remote_episodic(title):
    if title["id"].startswith("tmdb-movie-") or title.get("media_format") == "MOVIE":
        return False
    return title["provider"] in {"tmdb", "tvmaze", "anilist"}


def catalog_detail(db, discovery, key):
    if key.startswith("local-"):
        result = titles(db, key=catalog_key(key))
        if not result:
            raise Invalid("The local title does not exist.")
        return result[0]
    return discovery.read("title/" + key, "")


def exact_episode(discovery, title, key, season, episode):
    if season == -1:
        episodic = bool(title["episodes"]) if key.startswith("local-") else remote_episodic(title)
        if episodic:
            raise Invalid("Select an exact episode for this title.")
        return None
    if key.startswith("local-"):
        items = title["episodes"]
    elif not remote_episodic(title):
        raise Invalid("Use a title-level mapping for this film.")
    elif key.startswith("anilist-"):
        if season != 0:
            raise Invalid("AniList episodes use the original numbering with season 0.")
        next_number = (title.get("next_episode") or {}).get("number")
        available_count = next_number - 1 if next_number else title.get("episode_count") or 0
        if episode > available_count:
            raise Invalid("This episode number is outside the provider's known release range.")
        return {"id": None, "name": f"Episode {episode}", "number": episode}
    else:
        items = discovery.read(f"title/{key}/season/{season}", "")["items"]
    match = next((item for item in items if item.get("season") == season and item.get("number") == episode), None)
    if not match:
        raise Invalid("The exact season and episode do not exist in the selected catalogue.")
    return match


def snapshot(title, episode=None):
    local = isinstance(title["id"], int)
    release = title.get("release_date") or ""
    genres = title.get("genres", [])
    return {
        "name": title["name"], "description": title.get("synopsis") or title.get("description", ""),
        "year": title.get("year") or (int(release[:4]) if release[:4].isdigit() else None),
        "rating": title.get("rating"), "poster_url": title.get("poster_url") or "",
        "category": title["category"] if local else HUMAN_KIND[title["kind"]],
        "genres": genres if local else [{"id": -index - 1, "name": name} for index, name in enumerate(genres)],
        "episode_name": (episode or {}).get("name"), "still_url": (episode or {}).get("still_url"),
    }


def save_target(db, key, season, episode, metadata, *, provider_episode_id=None, local_title_id=None, local_episode_id=None):
    db.execute("INSERT INTO media_targets(identifier,season,episode,metadata,provider_episode_id,local_title_id,local_episode_id) "
               "VALUES (?,?,?,?,?,?,?) ON CONFLICT(identifier,season,episode) DO UPDATE SET metadata=excluded.metadata, "
               "provider_episode_id=excluded.provider_episode_id, local_episode_id=excluded.local_episode_id",
               (key, season, episode, json.dumps(metadata), provider_episode_id, local_title_id, local_episode_id))
    return db.execute("SELECT id FROM media_targets WHERE identifier=? AND season=? AND episode=?",
                      (key, season, episode)).fetchone()[0]


def bounded_text(value, name, limit, required=False):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()) or any(ord(c) < 32 for c in value):
        raise Invalid(f"Enter valid {name} of at most {limit} characters.")
    return value.strip()


def source_configuration(data, origins):
    if not isinstance(data, dict) or set(data) - set(FIELDS) - {"identifier", "season", "episode"}:
        raise Invalid("Invalid media source fields.")
    fmt = data.get("format")
    if not isinstance(fmt, str) or fmt not in FORMATS:
        raise Invalid("Choose MP4, WebM, HLS or an authorized embed.")
    protocol = FORMATS[fmt]
    if data.get("protocol", protocol) != protocol:
        raise Invalid("The protocol must match the selected format.")
    location = validate_location(data.get("location"), protocol, origins)
    if protocol == "hls" and not location.lower().endswith(".m3u8"):
        raise Invalid("Enter the HLS .m3u8 manifest path.")
    sizes = [data.get(field) for field in ("width", "height")]
    if sizes != [None, None] and not all(type(size) is int and 1 <= size <= 8192 for size in sizes):
        raise Invalid("Provide both the actual width and height, or leave both blank.")
    dimensions = dict(zip(("width", "height"), sizes, strict=True))
    regions = data.get("regions", [])
    if not isinstance(regions, list) or len(regions) > 249 or any(not isinstance(c, str) or not re.fullmatch(r"[A-Z]{2}", c) for c in regions):
        raise Invalid("Enter two-letter country codes, or leave regions empty for worldwide rights.")
    subtitle_tracks, audio_tracks = [], []
    for key, output in (("subtitle_tracks", subtitle_tracks), ("audio_tracks", audio_tracks)):
        entries = data.get(key, [])
        if not isinstance(entries, list) or len(entries) > 20:
            raise Invalid("Use at most twenty declared tracks of each type.")
        for track in entries:
            expected = {"language", "url"} if key == "subtitle_tracks" else {"language", "name"}
            if not isinstance(track, dict) or set(track) != expected or not isinstance(track["language"], str) or not re.fullmatch(
                r"[a-zA-Z]{2,3}(?:-[A-Za-z0-9]{2,8})*", track["language"]
            ):
                raise Invalid("Enter a valid language and track name or path.")
            if key == "subtitle_tracks":
                path = validate_location(track["url"], "progressive", origins)
                if not path.endswith(".vtt"):
                    raise Invalid("Subtitle files must use the WebVTT format.")
                output.append({"language": track["language"], "url": path})
            else:
                output.append({"language": track["language"], "name": bounded_text(track["name"], "track label", 80, True)})
    rights = {field: data.get(field, field == "enabled") for field in ("stream_allowed", "download_allowed", "offline_allowed", "enabled")}
    if any(type(value) is not bool for value in rights.values()) or (rights["offline_allowed"] and not rights["download_allowed"]):
        raise Invalid("Offline viewing requires separate download permission.")
    if protocol == "embed" and (rights["download_allowed"] or rights["offline_allowed"]):
        raise Invalid("Embedded sources cannot grant a Nightframe download.")
    delivery = data.get("download_delivery", "local")
    if delivery not in ("local", "cors"):
        raise Invalid("Choose a supported download delivery method.")
    if delivery == "cors" and (protocol != "progressive" or "://" not in location or not rights["download_allowed"]):
        raise Invalid("Direct CDN delivery requires an approved remote MP4 or WebM and download permission.")
    if location.casefold().startswith("downloads/") and (rights["stream_allowed"] or protocol != "progressive"):
        raise Invalid("The downloads folder is reserved for download-only MP4 and WebM assets.")
    expires = data.get("expires_at")
    if expires is not None:
        if not isinstance(expires, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", expires):
            raise Invalid("Use a UTC expiration such as 2028-01-01T00:00:00Z.")
        datetime.fromisoformat(expires.replace("Z", "+00:00"))
    license_url = bounded_text(data.get("license_url", ""), "license URL", 2048)
    if license_url:
        url_parts(license_url)
    return {"label": bounded_text(data.get("label"), "source label", 100, True), "location": location,
            "protocol": protocol, "format": fmt, **dimensions, "audio_tracks": audio_tracks, "subtitle_tracks": subtitle_tracks,
            "regions": sorted(set(regions)), "authorization": bounded_text(data.get("authorization"), "authorization", 750, True),
            "license_url": license_url, "attribution": bounded_text(data.get("attribution", ""), "attribution", 500),
            **rights, "expires_at": expires, "download_delivery": delivery}


def source_insert(db, target_id, source):
    values = [json.dumps(source[field]) if field in JSON_FIELDS else source[field] for field in FIELDS]
    return db.execute(f"INSERT INTO media_sources(target_id,{','.join(FIELDS)}) VALUES ({','.join('?' for _ in range(len(FIELDS)+1))})",
                      [target_id, *values]).lastrowid


def convert(row):
    obj = dict(row)
    for key in JSON_FIELDS:
        obj[key] = json.loads(obj[key])
    return obj


def registered(db, key=None, source_id=None):
    stmt = ("SELECT s.*,t.identifier,t.season,t.episode,t.provider_episode_id,t.metadata FROM media_sources s "
            "JOIN media_targets t ON t.id=s.target_id")
    if source_id is not None:
        return [convert(row) for row in db.execute(stmt + " WHERE s.id=?", (source_id,))]
    if key is not None:
        return [convert(row) for row in db.execute(stmt + " WHERE t.identifier=? ORDER BY t.season,t.episode,s.id", (key,))]
    return [convert(row) for row in db.execute(stmt + " ORDER BY s.id DESC LIMIT 500")]


def now_text():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def media_eligibility(source, region, media_root, origins, *, now=None):
    if not source["enabled"]:
        return "unavailable"
    if source["regions"] and region not in source["regions"]:
        return "restricted"
    if source["expires_at"] and source["expires_at"] <= (now or now_text()):
        return "expired"
    if source["verification"] not in PLAYABLE:
        return source["verification"]
    try:
        validate_location(source["location"], source["protocol"], origins)
    except Invalid:
        return "restricted"
    if "://" not in source["location"]:
        try:
            path = (media_root / source["location"]).resolve()
            if not path.is_relative_to(media_root) or not path.is_file() or not path.stat().st_size:
                return "missing"
        except (OSError, RuntimeError):
            return "temporary"
    return "ready"


def eligible(source, region, media_root, origins, *, now=None):
    return media_eligibility(source, region, media_root, origins, now=now) if source["stream_allowed"] else "unavailable"


def watch_url(key, season=-1, episode=-1, play=True):
    opts = {"play": 1} if play else {}
    if season != -1:
        opts.update(season=season, episode=episode)
    return f"/watch/{catalog_key(key)}" + ("?" + urlencode(opts) if opts else "")


class MediaResolver:
    def __init__(self, root, media_root, region):
        self.media_root, self.region, self.origins = media_root, region, configured_origins(root)
        self.external_players = ExternalPlayers(region, root)

    def state(self, source):
        if external_provider(source["location"]) and not self.external_players.allowed(source):
            return "restricted"
        return eligible(source, self.region, self.media_root, self.origins)

    def ready_targets(self, db, key):
        records = registered(db, key)
        ready = {(source["season"], source["episode"]) for source in records
                 if self.state(source) == "ready"}
        managed = {(source["season"], source["episode"]) for source in records
                   if external_provider(source["location"]) == "nexstream"}
        return ready | (self.external_players.nexstream_targets(key).keys() - managed)

    def resolve(self, db, key, season, episode, protocols=None, exclude=None, choice=None, quality=None):
        options = []
        problems = set()
        governed = False
        records = registered(db, key)
        for source in records:
            if (source["season"], source["episode"]) != (season, episode):
                continue
            governed = True
            if source["id"] == exclude:
                continue
            if protocols is not None and source["protocol"] not in protocols:
                problems.add("unsupported")
                continue
            status = self.state(source)
            if status == "ready":
                options.append(source)
            else:
                problems.add(status)
        expiry = self.external_players.nexstream_targets(key).get((season, episode))
        if expiry and exclude != 0 and (protocols is None or "embed" in protocols):
            location = nexstream_location(key, season, episode)
            if not any(source["location"] == location for source in records):
                options.append({
                    "id": 0, "label": "NexStream", "protocol": "embed", "format": "embed", "location": location,
                    "width": None, "height": None, "variants": [], "audio_tracks": [], "subtitle_tracks": [],
                    "expires_at": expiry.isoformat(), "size_bytes": None, "download_allowed": False, "offline_allowed": False,
                    "attribution": "NexStream", "license_url": None, "provider_episode_id": None,
                })
        if options:
            def preference(item):
                heights = [row["height"] for row in item["variants"]] or [item["height"] or 0]
                remaster = item["label"].endswith(" · 60 fps remaster")
                if quality:
                    height = max((height for height in heights if 0 < height <= quality), default=min(heights))
                    return (remaster, height == 0, height > quality, abs(height - quality), item["protocol"] != "hls", item["id"])
                height = max(heights)
                return (remaster, height < 720, {"hls": 0, "progressive": 1, "embed": 2}[item["protocol"]],
                        -height, "://" in item["location"], item["id"])

            options.sort(key=preference)
            sources = [{name: item[name] for name in ("id", "label", "height", "protocol")} for item in options]
            source = options[0] if choice is None else next((item for item in options if item["id"] == choice), None)
            if source is None:
                return {"status": "unavailable", "source": None, "alternatives": len(options), "sources": sources}
            playback = {name: source[name] for name in (
                "id", "label", "protocol", "format", "width", "height", "variants", "audio_tracks", "expires_at",
                "size_bytes", "download_allowed", "offline_allowed", "attribution", "license_url", "provider_episode_id")}
            playback.update(url=public_url(source["location"]), mime=MIME[source["format"]],
                            download_allowed=bool(source["download_allowed"]), offline_allowed=bool(source["offline_allowed"]),
                            subtitle_tracks=[{**track, "url": public_url(track["url"])} for track in source["subtitle_tracks"]])
            provider = external_provider(source["location"])
            if provider:
                playback["external_player"] = provider
            if provider == "nexstream":
                playback["url"] = self.external_players.playback_url(source)
            return {"status": "ready", "source": playback, "alternatives": len(options) - 1, "sources": sources}
        if choice is None and not governed and key.startswith("local-") and (protocols is None or "progressive" in protocols) and exclude != 0:
            result = titles(db, key=catalog_key(key))
            if result:
                title = annotate_local(result[0], self.media_root, include_tracks=True)
                row = next((item for item in title["episodes"] if (item["season"], item["number"]) == (season, episode)), None)
                row = row or (title if not title["episodes"] and season == -1 else None)
                if row and row.get("stream_state", title["availability"]["stream"]) == "available":
                    url = row["source"]
                    fmt = "webm" if url.lower().endswith(".webm") else "mp4"
                    return {"status": "ready", "source": {"id": 0, "label": "Local file", "protocol": "progressive",
                            "format": fmt, "mime": MIME[fmt], "url": url, "variants": [], "audio_tracks": [],
                            "subtitle_tracks": row.get("subtitle_tracks", []), "download_allowed": False,
                            "offline_allowed": False, "expires_at": None}, "alternatives": 0}
        return {"status": next((state for state in ("temporary", "expired", "restricted", "unsupported", "missing", "invalid", "pending")
                                if state in problems), "unavailable"), "source": None, "alternatives": 0}

    def annotate_discovery(self, db, payload, endpoint):
        match = re.fullmatch(rf"title/({REMOTE_ID})(?:/season/([0-9]+))?", endpoint)
        if match and match[2] is not None:
            key = match[1]
            playable = self.ready_targets(db, key)
            for item in payload.get("items", []):
                season, episode = int(match[2]), item.get("number")
                if (season, episode) in playable:
                    item["playback_url"] = watch_url(key, season, episode)
            return payload
        entries = payload.get("items", []) if "items" in payload else [payload]
        for title in entries:
            if not isinstance(title.get("id"), str) or not IDENTIFIER.fullmatch(title["id"]):
                continue
            keys = dict.fromkeys([match[1], title["id"]] if match else [title["id"]])
            for key in keys:
                playable = sorted(self.ready_targets(db, key))
                if playable and title["availability"]["release"] != "upcoming":
                    title.update(stream_available=True, playback_url=watch_url(key, *playable[0]), playback_identifier=key,
                                 playable_episodes=[{"season": s, "episode": e} for s, e in playable if s >= 0])
                    title["availability"]["stream"] = "available"
                    break
        return payload

    def annotate_local(self, db, row, *, include_tracks=False):
        title = annotate_local(row, self.media_root, include_tracks=include_tracks)
        if title["availability"]["release"] == "upcoming":
            return title
        sources = registered(db, identifier(title["id"]))
        mapped = {(source["season"], source["episode"]) for source in sources}
        ready = {(source["season"], source["episode"]) for source in sources if self.state(source) == "ready"}
        for episode in title["episodes"]:
            coordinate = (episode["season"], episode["number"])
            if coordinate in mapped:
                episode.update(source="", subtitle_tracks=[], managed_source=True,
                               stream_state="available" if coordinate in ready else "unavailable")
        if (-1, -1) in mapped:
            title.update(source="", subtitle_tracks=[], managed_source=True)
            title["availability"]["stream"] = "available" if (-1, -1) in ready else "unavailable"
        elif title["episodes"] and mapped:
            first = next((ep for ep in title["episodes"] if ep["stream_state"] == "available"), None)
            title["availability"]["stream"] = "available" if first else "unavailable"
            title["playback_episode_id"] = first["id"] if first else None
        return title

    def watch_title(self, db, key, discovery=None):
        items = list(db.execute("SELECT * FROM media_targets WHERE identifier=? ORDER BY season,episode", (key,)))
        automatic = self.external_players.nexstream_targets(key)
        coordinates = {(row["season"], row["episode"]): json.loads(row["metadata"]) for row in items}
        for coordinate in automatic:
            coordinates.setdefault(coordinate, {})
        if not items:
            if not automatic or discovery is None:
                return None
            status, title = discovery.route(f"title/{key}", "")
            if status != 200 or title["availability"]["release"] == "upcoming":
                return None
            meta = snapshot(title)
        else:
            meta = json.loads(items[0]["metadata"])
        playable = self.ready_targets(db, key)
        episodes = []
        for (s, e), info in sorted(coordinates.items()):
            if s < 0:
                continue
            episodes.append({"id": s * 100000 + e, "season": s, "number": e, "name": info.get("episode_name") or f"Episode {e}",
                             "still_url": info.get("still_url"), "source": "", "managed_source": True,
                             "stream_state": "available" if (s, e) in playable else "unavailable"})
        first = next((ep["id"] for ep in episodes if ep["stream_state"] == "available"), None)
        return {**meta, "id": key, "source": "", "managed_source": True, "episodes": episodes, "playback_episode_id": first,
                "availability": {"release": "released", "stream": "available" if playable else "unavailable", "trailer": False,
                                 "download": "unavailable"}}

    def read(self, db, key, options):
        season, episode = coordinates_query(options)
        protocols = options.get("protocols", "")
        protocols = frozenset(protocols.split(",")) if protocols else None
        if protocols is not None and not protocols <= PROTOCOLS:
            raise Invalid("Choose progressive, hls or embed playback protocols.")
        exclude = number(options["exclude"], 2**31-1, "excluded source", 0) if "exclude" in options else None
        choice = number(options["source"], 2**31-1, "selected source") if "source" in options else None
        quality = number(options["quality"], 2160, "preferred quality", 144) if "quality" in options else None
        if season == -1:
            if key.startswith("local-"):
                episodic = db.execute("SELECT 1 FROM episodes WHERE title_id=? LIMIT 1", (catalog_key(key),)).fetchone()
            else:
                episodic = db.execute("SELECT 1 FROM media_targets WHERE identifier=? AND season>=0 LIMIT 1", (key,)).fetchone()
            if episodic:
                raise Invalid("Select the exact season and episode to resolve playback.")
        return {"identifier": key, "season": None if season < 0 else season, "episode": None if episode < 0 else episode,
                "region": self.region, **self.resolve(db, key, season, episode, protocols, exclude, choice, quality)}

    def inspect(self, source, *, confirmed_embed=False, detailed=False):
        if external_provider(source["location"]) and not self.external_players.allowed(source):
            raise Invalid("An exact regional rights grant is required for this external player.")
        if source["protocol"] == "embed" and not confirmed_embed:
            raise Invalid("Confirm you tested this authorized full-length embed in a browser first.")
        try:
            result = verify_source(source, self.media_root, self.origins, detailed=detailed)
        except ProbeError as error:
            result = {"verification": error.state, "verification_error": str(error)}
        except OSError:
            result = {"verification": "temporary", "verification_error": "The media could not be read."}
        download_check = ""
        if result["verification"] == "verified" and source["download_delivery"] == "cors":
            try:
                fetch_prefix(source["location"], 32, partial=True, require_cors=True)
                download_check = "verified"
            except ProbeError as error:
                download_check = str(error)
        return {**result, "download_verification": download_check}

    def apply_verification(self, db, source, result):
        width, height = result.get("dimensions") or (source["width"], source["height"])
        cursor = db.execute("UPDATE media_sources SET verification=?,verification_error=?,verified_at=?,size_bytes=?,variants=?,"
                            "audio_tracks=?,download_verification=?,width=?,height=? WHERE id=? AND revision=?",
                            (result["verification"], result.get("verification_error", ""), now_text(), result.get("size_bytes"),
                             json.dumps(result.get("variants", [])), json.dumps(result.get("manifest_audio") or source["audio_tracks"]),
                             result["download_verification"], width, height, source["id"], source["revision"]))
        if not cursor.rowcount:
            raise Invalid("The source changed during verification. Verify the saved version again.")

    def verify(self, db, source, *, confirmed_embed=False):
        result = self.inspect(source, confirmed_embed=confirmed_embed)
        with db:
            self.apply_verification(db, source, result)
        return registered(db, source_id=source["id"])[0]

    def administer(self, db, discovery, route, method, query, payload):
        if route == "media-search" and method == "GET":
            opts = arguments(query, ("provider", "q"))
            text = bounded_text(opts.get("q", ""), "search text", 120, True)
            if len(text) < 2:
                raise Invalid("Enter at least two search characters.")
            provider = opts.get("provider")
            if provider == "local":
                items = titles(db, query=text)[:20]
            elif provider in {"tmdb", "anilist"}:
                items = discovery.read("feed", urlencode({"kind": "anime" if provider == "anilist" else "all", "mode": "search", "q": text}))["items"]
            elif provider == "tvmaze":
                rows = discovery.tvmaze.http.json("/search/shows", params={"q": text})
                items = [discovery.tvmaze.normalize(row["show"]).public() for row in rows[:20]]
            else:
                raise Invalid("Choose a supported catalogue provider.")
            return 200, {"items": [{"identifier": identifier(item["id"]), "name": item["name"],
                                    "year": item.get("year") or (item.get("release_date") or "")[:4]} for item in items]}
        if route == "media-target" and method == "GET":
            opts = arguments(query, ("identifier", "season"))
            key = identifier(opts.get("identifier"))
            title = catalog_detail(db, discovery, key)
            if key.startswith("local-"):
                return 200, {"identifier": key, "name": title["name"], "episodic": bool(title["episodes"]), "episodes": title["episodes"], "seasons": []}
            series = remote_episodic(title)
            items = []
            if series and opts.get("season") is not None and not key.startswith("anilist-"):
                season = number(opts["season"], 99999, "season", 0)
                items = discovery.read(f"title/{key}/season/{season}", "")["items"]
            next_number = (title.get("next_episode") or {}).get("number")
            return 200, {"identifier": key, "name": title["name"], "episodic": series, "seasons": title.get("seasons", []),
                         "episodes": items, "flat_episode_count": (next_number - 1 if next_number else title.get("episode_count"))
                         if key.startswith("anilist-") and series else None}
        if query:
            raise Invalid("Media source changes do not accept query parameters.")
        if route == "media-sources" and method == "GET":
            return 200, {"items": registered(db)}
        if route == "media-sources" and method == "POST":
            source = source_configuration(payload, self.origins)
            key = identifier(payload.get("identifier"))
            s, e = coordinates(payload.get("season"), payload.get("episode"))
            title = catalog_detail(db, discovery, key)
            episode = exact_episode(discovery, title, key, s, e)
            local = key.startswith("local-")
            with db:
                target = save_target(db, key, s, e, snapshot(title, episode), provider_episode_id=(episode or {}).get("id") if not local else None,
                                     local_title_id=title["id"] if local else None, local_episode_id=(episode or {}).get("id") if local else None)
                source_id = source_insert(db, target, source)
            return 201, {"source": registered(db, source_id=source_id)[0]}
        match = re.fullmatch(r"media-sources/([1-9][0-9]{0,9})(/verify)?", route)
        if not match:
            return 404, {"error": "Media administration route not found."}
        key = int(match[1])
        records = registered(db, source_id=key)
        if not records:
            return 404, {"error": "Media source not found."}
        if match[2] and method == "POST":
            return 200, {"source": self.verify(db, records[0], confirmed_embed=isinstance(payload, dict) and payload.get("confirmed_embed") is True)}
        if not match[2] and method == "PUT":
            if isinstance(payload, dict) and set(payload) == {"enabled"} and type(payload["enabled"]) is bool:
                with db:
                    db.execute("UPDATE media_sources SET enabled=?,revision=revision+1 WHERE id=?", (payload["enabled"], key))
            else:
                source = source_configuration(payload, self.origins)
                values = [json.dumps(source[field]) if field in JSON_FIELDS else source[field] for field in FIELDS]
                with db:
                    db.execute(f"UPDATE media_sources SET {','.join(field+'=?' for field in FIELDS)}, verification='pending', "
                               "verification_error='',verified_at=NULL,size_bytes=NULL,variants='[]',download_verification='',"
                               "revision=revision+1 WHERE id=?", (*values, key))
            return 200, {"source": registered(db, source_id=key)[0]}
        if not match[2] and method == "DELETE":
            with db:
                db.execute("DELETE FROM media_sources WHERE id=?", (key,))
            return 200, {"id": key}
        return 405, {"error": "Media administration method not supported."}
