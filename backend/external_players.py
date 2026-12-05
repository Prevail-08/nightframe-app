"""Rights-scoped third-party player routes. No provider catalogue is enabled by default."""

import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

from .provider_http import environment_values

VIDY_ORIGIN = "https://www.vidy.st"
VIDY_PATH = r"/(?:movie/[1-9][0-9]{0,9}|tv/[1-9][0-9]{0,9}/(?:0|[1-9][0-9]{0,4})/[1-9][0-9]{0,4}|anime/[1-9][0-9]{0,9}/[1-9][0-9]{0,4})"
IDENTITY = re.compile(r"(tmdb-movie|tmdb-tv|anilist)-([1-9][0-9]{0,9})")
NEXSTREAM_ORIGIN = "https://api.codespecters.com"
NEXSTREAM_PATH = r"/embed/(?:movie/[1-9][0-9]{0,9}|tv/[1-9][0-9]{0,9}/(?:0|[1-9][0-9]{0,4})/[1-9][0-9]{0,4})"


def vidy_location(identifier, season, episode):
    match = IDENTITY.fullmatch(identifier) if isinstance(identifier, str) else None
    if not match:
        return None
    provider, number = match.groups()
    if (season, episode) == (-1, -1):
        if provider == "tmdb-movie":
            return f"{VIDY_ORIGIN}/movie/{number}"
        return f"{VIDY_ORIGIN}/anime/{number}/1" if provider == "anilist" else None
    if type(season) is not int or type(episode) is not int or not 0 <= season <= 99999 or not 1 <= episode <= 99999:
        return None
    if provider == "tmdb-tv":
        return f"{VIDY_ORIGIN}/tv/{number}/{season}/{episode}"
    if provider == "anilist" and season == 0:
        return f"{VIDY_ORIGIN}/anime/{number}/{episode}"
    return None


def vidy_candidate(location):
    return isinstance(location, str) and location.startswith(VIDY_ORIGIN + "/")


def external_provider(location):
    if vidy_candidate(location):
        return "vidy"
    if isinstance(location, str) and location.startswith(NEXSTREAM_ORIGIN + "/"):
        return "nexstream"
    return None


def nexstream_location(identifier, season, episode):
    if isinstance(identifier, str) and identifier.startswith(("tmdb-movie-", "tmdb-tv-")):
        location = vidy_location(identifier, season, episode)
        if location:
            return NEXSTREAM_ORIGIN + "/embed" + location.removeprefix(VIDY_ORIGIN)
    return None


def read_grants(path, provider="vidy"):
    location_for = nexstream_location if provider == "nexstream" else vidy_location
    with Path(path).open("rb") as handle:
        content = handle.read(524289)
    if len(content) > 524288:
        raise ValueError("Rights manifest too large.")
    manifest = json.loads(content)
    # Compact NexStream format: one agreement shared by explicit editions.
    if provider == "nexstream" and isinstance(manifest, dict) and manifest.get("version") == 2:
        if set(manifest) != {"version", "provider", "agreement", "titles"} or type(manifest["version"]) is not int or manifest["provider"] != provider:
            raise ValueError("Invalid compact rights manifest.")
        agreement, titles = manifest["agreement"], manifest["titles"]
        if not isinstance(agreement, dict) or set(agreement) != {"regions", "expires_at", "approval_reference"} or not isinstance(titles, list) or len(titles) > 1000:
            raise ValueError("Invalid compact agreement or titles.")
        rows = []
        for title in titles:
            if not isinstance(title, dict) or set(title) != {"identifier", "season", "episode"}:
                raise ValueError("Explicit edition coordinates are required.")
            rows.append({**agreement, **title})
        manifest = {"version": 1, "provider": provider, "grants": rows}
    if not isinstance(manifest, dict) or set(manifest) != {"version", "provider", "grants"} or (
        type(manifest["version"]) is not int or manifest["version"] != 1 or manifest["provider"] != provider
        or not isinstance(manifest["grants"], list) or len(manifest["grants"]) > 1000
    ):
        raise ValueError("Invalid rights manifest.")
    grants = {}
    for row in manifest["grants"]:
        if not isinstance(row, dict) or set(row) != {"identifier", "season", "episode", "regions", "expires_at", "approval_reference"}:
            raise ValueError("Invalid rights grant.")
        key = (row["identifier"], -1 if row["season"] is None else row["season"],
               -1 if row["episode"] is None else row["episode"])
        if type(key[1]) is not int or type(key[2]) is not int or not location_for(*key) or key in grants:
            raise ValueError("Invalid or duplicate edition coordinates.")
        regions, expiry, approval = row["regions"], row["expires_at"], row["approval_reference"]
        if not isinstance(regions, list) or not 1 <= len(regions) <= 249 or any(
            not isinstance(region, str) or not re.fullmatch(r"[A-Z]{2}", region) for region in regions
        ):
            raise ValueError("Explicit territories are required.")
        if not isinstance(expiry, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", expiry):
            raise ValueError("UTC rights expiry is required.")
        if not isinstance(approval, str) or not approval.strip() or len(approval) > 500:
            raise ValueError("A private rights approval reference is required.")
        grants[key] = (frozenset(regions), datetime.fromisoformat(expiry.replace("Z", "+00:00")))
    return grants


class ExternalPlayers:
    def __init__(self, region, root=None):
        self.region = region
        self.grants = {}
        path = os.environ.get("NIGHTFRAME_VIDY_RIGHTS_FILE")
        if path:
            try:
                self.grants = read_grants(path)
            except (OSError, UnicodeError, ValueError, RecursionError):
                logging.getLogger(__name__).warning("Vidy is disabled because its rights manifest is invalid or unreadable.")

        self.nexstream_grants = {}
        names = {"NEXSTREAM_API_KEY", "NIGHTFRAME_NEXSTREAM_RIGHTS_FILE"}
        settings = environment_values(root, names) if root is not None else os.environ
        key = settings.get("NEXSTREAM_API_KEY", "")
        self.nexstream_key = key if re.fullmatch(r"[A-Za-z0-9_-]{1,256}", key) else ""
        path = settings.get("NIGHTFRAME_NEXSTREAM_RIGHTS_FILE")
        if path and self.nexstream_key:
            try:
                self.nexstream_grants = read_grants(path, "nexstream")
            except (OSError, UnicodeError, ValueError, RecursionError):
                logging.getLogger(__name__).warning("NexStream rights manifest is invalid or unreadable.")

    def frame_origins(self):
        now = datetime.now(timezone.utc)
        return tuple(origin for origin, grants in (
            (VIDY_ORIGIN, self.grants), (NEXSTREAM_ORIGIN, self.nexstream_grants)
        ) if any(self.region in regions and expiry > now for regions, expiry in grants.values()))

    def playback_url(self, source):
        return source["location"] + "?" + urlencode({"apikey": self.nexstream_key})

    def nexstream_targets(self, identifier):
        now = datetime.now(timezone.utc)
        return {(season, episode): expiry for (key, season, episode), (regions, expiry)
                in self.nexstream_grants.items()
                if key == identifier and self.region in regions and expiry > now}

    def allowed(self, source):
        key = (source.get("identifier"), source.get("season"), source.get("episode"))
        nexstream = external_provider(source["location"]) == "nexstream"
        location_for = nexstream_location if nexstream else vidy_location
        if location_for(*key) != source["location"] or source["protocol"] != "embed":
            return False
        grant = (self.nexstream_grants if nexstream else self.grants).get(key)
        return bool(grant and self.region in grant[0] and grant[1] > datetime.now(timezone.utc))
