"""Authorization and descriptors for downloadable progressive media."""

import json
import re
import unicodedata
from urllib.parse import quote

from .discovery import number
from .media_sources import MIME, catalog_key, media_eligibility, registered


def download_state(source, resolver):
    if not source["download_allowed"] or source["protocol"] != "progressive":
        return "unavailable"
    remote = "://" in source["location"]
    if remote and (source["download_delivery"] != "cors" or source["download_verification"] != "verified"):
        return "unsupported"
    if not remote and not source["location"].lower().endswith("." + source["format"]):
        return "invalid"
    state = media_eligibility(source, resolver.region, resolver.media_root, resolver.origins)
    if state == "ready" and not remote:
        try:
            if (resolver.media_root / source["location"]).stat().st_size != source["size_bytes"]:
                return "pending"
        except OSError:
            return "missing"
    return state


def safe_filename(source, meta):
    parts = [meta["name"]]
    if meta.get("year"):
        parts.append(f"({meta['year']})")
    if source["season"] >= 0:
        parts.append(f"S{source['season']:02d}E{source['episode']:02d}")
        if meta.get("episode_name"):
            parts.append(meta["episode_name"])
    if source["height"]:
        parts.append(f"{source['height']}p")
    tail = parts[1:]
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]+', " ", " ".join(parts))
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    if len(text) > 170:
        suffix = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]+', " ", " ".join(tail))[-75:]
        text = text[:90] + " " + suffix
    text = " ".join(text.split()).strip(". ") or "Nightframe"
    if re.match(r"(?i)^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", text):
        text = "Nightframe " + text
    return f"{text}.{source['format']}"


def disposition(filename):
    ascii_name = unicodedata.normalize("NFKD", filename).encode("ascii", "ignore").decode()
    ascii_name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]+', "_", ascii_name)
    return f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(filename, safe="")}'


def describe(source):
    meta = json.loads(source["metadata"])
    remote = source["download_delivery"] == "cors"
    return {
        "source_id": source["id"], "label": source["label"], "format": source["format"], "mime": MIME[source["format"]],
        "width": source["width"], "height": source["height"], "size_bytes": source["size_bytes"],
        "expires_at": source["expires_at"], "download_allowed": True, "offline_allowed": bool(source["offline_allowed"]),
        "audio_tracks": source["audio_tracks"], "filename": safe_filename(source, meta),
        "delivery": "cors" if remote else "attachment",
        "url": source["location"] if remote else f"/api/downloads/file/{source['id']}/{source['revision']}",
        "subtitles": [
            {"language": track["language"], "url": f"/api/downloads/file/{source['id']}/{source['revision']}?subtitle={index}"}
            for index, track in enumerate(source["subtitle_tracks"]) if "://" not in track["url"]
        ],
    }


def download_options(resolver, db, key, season=None, episode=None):
    groups = {}
    for source in registered(db, key):
        s, e = source["season"], source["episode"]
        if (season is not None and s != season) or (episode is not None and e != episode):
            continue
        if download_state(source, resolver) != "ready":
            continue
        meta = json.loads(source["metadata"])
        group = groups.setdefault((s, e), {
            "season": s if s >= 0 else None, "episode": e if e >= 0 else None,
            "name": meta["name"], "year": meta.get("year"), "episode_name": meta.get("episode_name"),
            "artwork": meta.get("still_url") or meta.get("poster_url"), "variants": [],
        })
        group["variants"].append(describe(source))
    for item in groups.values():
        item["variants"].sort(key=lambda variant: (-(variant["height"] or 0), variant["format"], variant["source_id"]))
    return {"identifier": key, "title_id": catalog_key(key), "items": list(groups.values())}


def delivery(resolver, db, source_id, revision, query):
    sources = registered(db, source_id=source_id)
    if not sources or sources[0]["revision"] != revision:
        return None
    source = sources[0]
    if download_state(source, resolver) != "ready":
        return None
    filename = safe_filename(source, json.loads(source["metadata"]))
    if "subtitle" in query:
        index = number(query["subtitle"], 19, "subtitle", 0)
        tracks = source["subtitle_tracks"]
        if index >= len(tracks) or "://" in tracks[index]["url"]:
            return None
        return tracks[index]["url"], filename.rsplit(".", 1)[0] + "." + tracks[index]["language"] + ".vtt"
    if source["download_delivery"] != "local" or "://" in source["location"]:
        return None
    return source["location"], filename
