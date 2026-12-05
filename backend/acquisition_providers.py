"""Read-only metadata adapters for content acquisition. Provider claims are advisory."""

import json
import os
import re
from html import unescape
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

from .catalog import Invalid
from .provider_http import ProviderError, ProviderHTTP


def clean(value, limit=1500):
    if isinstance(value, list):
        value = " · ".join(v for v in value if isinstance(v, str))
    return unescape(re.sub(r"<[^>]*>", "", str(value or ""))).strip()[:limit]


def values(value):
    if isinstance(value, list):
        return value
    return [value] if value else []


def whole(value):
    return int(value) if str(value or "").isdigit() and len(str(value)) < 16 else None


def year(value):
    found = re.search(r"\b(18|19|20)\d{2}\b", clean(value))
    return int(found[0]) if found else None


def seconds(value):
    value = str(value or "")
    iso = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value)
    if iso:
        h, m, s = (int(v or 0) for v in iso.groups())
        return 3600 * h + 60 * m + s
    if re.fullmatch(r"\d+(?::\d{1,2}){1,2}", value):
        return sum(int(v) * 60 ** i for i, v in enumerate(reversed(value.split(":"))))
    if re.fullmatch(r"\d+(\.\d+)?", value):
        return round(float(value))
    match = re.search(r"(\d+)\s*(?:minutes?|min\.)", value, re.IGNORECASE)
    return int(match[1]) * 60 if match else None


def https(value):
    if isinstance(value, str) and len(value) <= 2048 and not any(ord(c) <= 32 for c in value):
        try:
            url = urlsplit(value)
            if url.scheme == "https" and url.hostname and url.username is None:
                return value
        except ValueError:
            pass
    return ""


def plausible_sources(sources):
    seen = set()
    for source in sources:
        if source["url"] and source["url"] not in seen:
            seen.add(source["url"])
            yield source


def rendition(url, *, mime="", width=None, height=None, size=None, runtime=None, audio="", subtitles=()):
    path = urlsplit(url).path.lower()
    fmt = "embed" if mime == "embed" else path.rsplit(".", 1)[-1]
    fmt = "hls" if fmt == "m3u8" else fmt
    if fmt not in ("mp4", "webm", "hls", "embed"):
        url = ""
    return {"url": url, "format": fmt, "width": whole(width), "height": whole(height), "size_bytes": whole(size),
            "runtime": runtime, "audio": clean(audio, 150), "subtitles": list(subtitles), "mime": clean(mime, 100)}


def candidate(provider, key, title, page, *, date=None, creator="", summary="", artwork="", runtime=None,
              genres=(), license_url="", rights="", attribution="", language="", sources=(), **extra):
    return {"provider": provider, "external_id": key, "name": clean(title, 160), "original_title": "",
            "year": year(date), "creator": clean(creator, 250), "description": clean(summary), "artwork": https(artwork),
            "runtime": runtime, "genres": list(dict.fromkeys(clean(g, 72) for g in values(genres) if clean(g, 72)))[:20],
            "license_url": https(license_url), "rights": clean(rights), "attribution": clean(attribution, 500),
            "language": clean(language, 64), "regions": [], "identifiers": {}, "page": https(page),
            "sources": list(plausible_sources(sources))[:24], **extra}


class InternetArchive:
    def __init__(self):
        self.http = ProviderHTTP("archive", "https://archive.org", request_interval=0.5)

    def search(self, query):
        # Quote the user's terms so they cannot alter the movie constraint.
        terms = re.sub(r'[^\w\s.-]', " ", query)
        if not terms.strip():
            raise Invalid("Enter searchable words.")
        data = self.http.json("/advancedsearch.php", params={
            "q": f'mediatype:movies AND title:"{terms}"', "fl[]": "identifier", "rows": 8, "output": "json",
        }, ttl=900)
        return [row.get("identifier") for row in data.get("response", {}).get("docs", [])][:8]

    def detail(self, key):
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,180}", key) or key in (".", ".."):
            raise Invalid("Enter an Internet Archive item identifier.")
        data = self.http.json("/metadata/" + key, ttl=1800)
        meta = data.get("metadata", {})
        if not meta:
            raise ProviderError("archive", "not_found")
        if meta.get("mediatype") != "movies":
            raise Invalid("This Internet Archive item has no movie record.")
        server, folder = data.get("d1", ""), data.get("dir", "")
        files = data.get("files", [])[:200]
        tracks = []
        sources = []
        if re.fullmatch(r"[a-z0-9]+\.(?:us|eu)\.archive\.org", server) and re.fullmatch(r"/\d+/items/[A-Za-z0-9_.-]+", folder):
            base = "https://" + server + folder + "/"
            tracks = [base + quote(f["name"], safe="()") for f in files
                      if f.get("name", "").endswith((".vtt", ".srt")) and "/" not in f["name"]][:12]
            for f in files:
                filename = f.get("name", "")
                if not filename or "/" in filename:
                    continue
                sources.append(rendition(base + quote(filename, safe="()"), width=f.get("width"), height=f.get("height"),
                                         size=f.get("size"), runtime=seconds(f.get("length")), audio=f.get("audio_codec"),
                                         subtitles=tracks))
        runtime = seconds(meta.get("runtime")) or max((s["runtime"] or 0 for s in sources if s["url"]), default=0) or None
        return candidate("archive", key, meta.get("title"), "https://archive.org/details/" + key,
                         date=meta.get("date") or meta.get("year"), creator=meta.get("creator"), summary=meta.get("description"),
                         artwork="https://archive.org/services/img/" + key, genres=meta.get("subject", []),
                         runtime=runtime, license_url=meta.get("licenseurl"), rights=meta.get("rights"),
                         attribution=meta.get("creator"), language=meta.get("language"), sources=sources,
                         identifiers=external_ids(meta))


def external_ids(data):
    ids = {}
    for field, pattern in (("imdb", r"tt\d{5,12}"), ("tmdb", r"(?:movie|tv)-\d+"),
                           ("anilist", r"\d+"), ("tvmaze", r"\d+")):
        for item in values(data.get(field)):
            found = re.fullmatch(pattern, clean(item))
            if found:
                ids[field] = found[0]
                break
    return ids


class Commons:
    def __init__(self):
        self.http = ProviderHTTP("commons", "https://commons.wikimedia.org", request_interval=0.5)

    def api(self, **options):
        return self.http.json("/w/api.php", params={"action": "query", "format": "json", "formatversion": 2, **options}, ttl=1200)

    def search(self, query):
        simple = re.sub(r'[^\w\s.-]', " ", query)
        if not simple.strip():
            raise Invalid("Enter searchable words.")
        return [str(row["pageid"]) for row in self.api(list="search", srnamespace=6, srlimit=8,
                                                       srsearch=f'"{simple}" filetype:video').get("query", {}).get("search", [])]

    def detail(self, key):
        if not re.fullmatch(r"[1-9][0-9]{0,11}", key):
            raise Invalid("Enter a Wikimedia Commons file page ID.")
        pages = self.api(pageids=key, prop="videoinfo", viprop="url|size|mime|derivatives|extmetadata", viurlwidth=640).get("query", {}).get("pages", [])
        page = pages[0] if pages else {}
        if "missing" in page:
            raise ProviderError("commons", "not_found")
        info = (page.get("videoinfo") or [{}])[0]
        if not info.get("mime", "").startswith("video/"):
            raise Invalid("The Commons record is not a video.")
        meta = {field: cell.get("value") for field, cell in info.get("extmetadata", {}).items() if isinstance(cell, dict)}
        runtime = seconds(info.get("duration"))
        original = urlsplit(https(info.get("url")))
        location = urlunsplit((original.scheme, original.netloc, original.path, "", ""))
        src = rendition(location, mime=info.get("mime"), width=info.get("width"), height=info.get("height"),
                        size=info.get("size"), runtime=runtime)
        alternatives = [rendition(https(row.get("src")), mime=row.get("type"), width=row.get("width"),
                                  height=row.get("height"), runtime=runtime) for row in info.get("derivatives", [])
                        if row.get("transcodekey")]
        name = page.get("title", "").removeprefix("File:").rsplit(".", 1)[0]
        return candidate("commons", key, meta.get("ObjectName") or name, f"https://commons.wikimedia.org/?curid={key}",
                         date=year(name) or meta.get("DateTimeOriginal"), creator=meta.get("Artist"), summary=meta.get("ImageDescription"),
                         artwork=info.get("thumburl"), runtime=runtime, license_url=meta.get("LicenseUrl"),
                         rights=meta.get("UsageTerms") or meta.get("Restrictions"), attribution=meta.get("Attribution") or meta.get("Artist"),
                         sources=[src, *alternatives])


class LibraryOfCongress:
    def __init__(self):
        self.http = ProviderHTTP("loc", "https://www.loc.gov", request_interval=0.5)
        self.published_editions = json.loads(Path(__file__).with_name("acquisition_loc_editions.json").read_text(encoding="utf-8"))

    def search(self, query):
        try:
            data = self.http.json("/collections/national-screening-room/", params={"fo": "json", "q": query, "c": 8}, ttl=1200)
        except ProviderError as error:
            hits = [key for key, item in self.published_editions.items() if query.casefold() in item["name"].casefold()]
            if error.code in {"offline", "rate_limited"} and hits:
                return hits
            raise
        output = []
        for row in data.get("results", []):
            match = re.search(r"/item/([A-Za-z0-9_-]+)/?$", row.get("id", ""))
            if match:
                output.append(match[1])
        return output[:8]

    def detail(self, key):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", key):
            raise Invalid("Enter a Library of Congress item ID.")
        try:
            data = self.http.json(f"/item/{key}/", params={"fo": "json"}, ttl=1800)
        except ProviderError as error:
            if error.code not in {"offline", "rate_limited"} or key not in self.published_editions:
                raise
            row = self.published_editions[key]
            asset = row["digital_id"]
            url = f"https://tile.loc.gov/storage-services/service/mbrs/ntscrm/{asset}/{asset}.mp4"
            return candidate("loc", key, row["name"], f"https://www.loc.gov/item/{key}/",
                             date=row["date"], creator=row["creator"], summary=row["description"], genres=row["genres"],
                             runtime=row["runtime"], rights=row["rights"], artwork=row["artwork"],
                             attribution="Library of Congress, Motion Picture, Broadcasting and Recorded Sound Division",
                             metadata_origin="Reviewed Library of Congress record cache",
                             sources=[rendition(url, mime="video/mp4")])
        item = data.get("item", {})
        if not item.get("title"):
            raise Invalid("This Library of Congress item has no catalogue record.")
        sources = []
        for resource in data.get("resources", []):
            for group in resource.get("files", []):
                for f in values(group):
                    if isinstance(f, dict):
                        sources.append(rendition(https(f.get("url")), mime=f.get("mimetype"), width=f.get("width"),
                                                 height=f.get("height"), size=f.get("size"), runtime=seconds(f.get("duration"))))
        notes = clean(item.get("notes"))
        original = re.search(r"originally released[^.]{0,180}?\b((?:18|19|20)\d{2})", notes, re.IGNORECASE)
        runtime = seconds(item.get("duration")) or seconds(clean(item.get("medium")))
        return candidate("loc", key, item["title"], f"https://www.loc.gov/item/{key}/",
                         date=original[1] if original else item.get("date"), creator=item.get("contributors") or item.get("contributor"),
                         summary=item.get("summary") or item.get("description"), artwork=next(iter(values(item.get("image_url"))), ""),
                         runtime=runtime, genres=item.get("genre", []), rights=item.get("rights_advisory") or item.get("rights"),
                         attribution=item.get("credit_line") or "Library of Congress", language=item.get("language"),
                         sources=sources)


class YouTube:
    def __init__(self):
        self.key = os.environ.get("NIGHTFRAME_YOUTUBE_API_KEY", "")
        self.http = ProviderHTTP("youtube", "https://www.googleapis.com", request_interval=0.5)
        self.oembed = ProviderHTTP("youtube", "https://www.youtube.com", request_interval=0.5)

    def search(self, query):
        if not self.key:
            raise Invalid("YouTube text search requires NIGHTFRAME_YOUTUBE_API_KEY. Enter an exact video ID for a lookup.")
        data = self.http.json("/youtube/v3/search", params={"key": self.key, "part": "snippet", "q": query, "type": "video", "maxResults": 5,
                                                            "videoDuration": "long", "videoEmbeddable": "true"}, ttl=3600)
        return [item.get("id", {}).get("videoId") for item in data.get("items", [])]

    def detail(self, key):
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", key):
            raise Invalid("Enter an exact YouTube video ID.")
        page = "https://www.youtube.com/watch?v=" + key
        if self.key:
            data = self.http.json("/youtube/v3/videos", params={"key": self.key, "id": key, "part": "snippet,status,contentDetails"}, ttl=1800)
            record = next(iter(data.get("items", [])), {})
            snippet = record.get("snippet", {})
            if not snippet:
                raise ProviderError("youtube", "not_found")
            if not record.get("status", {}).get("embeddable"):
                raise ProviderError("youtube", "withdrawn")
            runtime = seconds(record.get("contentDetails", {}).get("duration"))
            limits = record.get("contentDetails", {}).get("regionRestriction", {})
            return candidate("youtube", key, snippet.get("title"), page, creator=snippet.get("channelTitle"),
                             summary=snippet.get("description"), artwork=snippet.get("thumbnails", {}).get("high", {}).get("url"),
                             rights="Official player only. Review the uploader and territorial policy.",
                             runtime=runtime, sources=[rendition("https://www.youtube-nocookie.com/embed/" + key, mime="embed")],
                             uploader_url="https://www.youtube.com/channel/" + snippet.get("channelId", ""),
                             region_claim=limits)
        data = self.oembed.json("/oembed", params={"url": page, "format": "json"}, ttl=1800)
        return candidate("youtube", key, data.get("title"), page, creator=data.get("author_name"), artwork=data.get("thumbnail_url"),
                         rights="Official player only. Confirm this is a complete work from an authorized channel.",
                         sources=[rendition("https://www.youtube-nocookie.com/embed/" + key, mime="embed")],
                         uploader_url=https(data.get("author_url")))


class Providers:
    def __init__(self):
        self.adapters = {"archive": InternetArchive(), "commons": Commons(), "loc": LibraryOfCongress(), "youtube": YouTube()}

    def adapter(self, name):
        if name not in self.adapters:
            raise Invalid("Choose an acquisition provider.")
        return self.adapters[name]
