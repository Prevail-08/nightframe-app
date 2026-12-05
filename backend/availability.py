"""Keep provider release metadata independent of configured video sources."""

import re
from datetime import date
from glob import escape
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

VIDEO_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".ogv": "video/ogg"}


def release_state(release_date=None, status=None, *, today=None):
    today = today or date.today()
    stage = (status or "").replace("_", " ").casefold()
    if stage in {"not yet released", "rumored", "planned", "in production", "post production", "pilot", "upcoming"}:
        return "upcoming"
    try:
        release = date.fromisoformat(release_date or "")
    except ValueError:
        release = None
    if release and release > today:
        return "upcoming"
    if stage in {"returning series", "releasing", "running", "airing"}:
        return "airing"
    if stage in {"ended", "finished", "completed", "canceled", "cancelled"}:
        return "completed"
    if release or stage == "released":
        return "released"
    return "unknown"


def availability(release, *, trailer=False, stream="unavailable", download="unavailable"):
    return {"release": release, "trailer": trailer, "stream": stream, "download": download}


def source_state(source, media_root: Path):
    if not source:
        return "unavailable"
    if urlsplit(source).scheme:
        # An administrator configured a source, but remote reachability is only known at playback.
        return "unknown"
    if not source.startswith("/media/"):
        return "unavailable"
    try:
        media = (media_root / unquote(source[7:])).resolve()
        if (media.is_relative_to(media_root) and media.suffix.lower() in VIDEO_TYPES
                and media.is_file() and media.stat().st_size > 0):
            return "available"
    except (OSError, RuntimeError, ValueError):
        return "unknown"
    return "unavailable"


def subtitle_tracks(source, media_root):
    if source_state(source, media_root) != "available":
        return []
    media = (media_root / unquote(source[7:])).resolve()
    tracks = []
    for candidate in sorted(media.parent.glob(escape(media.stem) + "*.vtt"))[:50]:
        language = candidate.stem[len(media.stem):]
        if language and not re.fullmatch(r"\.[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", language):
            continue
        path = candidate.resolve()
        if path.is_relative_to(media_root) and path.is_file():
            tracks.append({"language": language.lstrip(".") or "und",
                           "url": "/media/" + quote(path.relative_to(media_root).as_posix(), safe="/")})
    return tracks


def annotate_local(title, media_root, *, include_tracks=False):
    release = "upcoming" if title["year"] > date.today().year else "released"
    sources = title["episodes"] or [title]
    states = [source_state(item["source"], media_root) for item in sources]
    if release == "upcoming":
        states = ["unavailable"] * len(states)
    if title["episodes"]:
        for episode, state in zip(sources, states, strict=True):
            episode["stream_state"] = state
    if include_tracks:
        for item, state in zip(sources, states, strict=True):
            if state == "available":
                item["subtitle_tracks"] = subtitle_tracks(item["source"], media_root)
    if "available" in states:
        stream = "available"
    elif "unknown" in states:
        stream = "unknown"
    else:
        stream = "unavailable"
    title["availability"] = availability(release, stream=stream)
    title["playback_episode_id"] = next(
        (item["id"] for item in title["episodes"] if item["stream_state"] == stream and stream != "unavailable"), None
    )
    return title

