"""Validation and orchestration for read-only public discovery routes."""
import re
from copy import copy
from datetime import date
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit

from .catalog import Invalid
from .provider_http import ProviderError, settings
from .providers import PLATFORMS, TMDB, AniList, TVmaze

REMOTE_ID = r"(?:tmdb-(?:movie|tv)|anilist|tvmaze)-[1-9][0-9]{0,9}"
KINDS = {"all", "movie", "tv", "cartoon", "cartoon-movie", "anime"}
MODES = {"search", "trending", "popular", "top", "upcoming", "seasonal"}


def arguments(query, allowed):
    values = parse_qs(query, keep_blank_values=True, max_num_fields=max(8, len(allowed)))
    if set(values) - set(allowed) or any(len(items) != 1 for items in values.values()):
        raise Invalid("Invalid discovery parameters.")
    return {key: items[0] for key, items in values.items()}


def number(value, limit, label, minimum=1):
    if not re.fullmatch(r"[0-9]{1,10}", value) or not minimum <= int(value) <= limit:
        raise Invalid(f"Invalid {label}.")
    return int(value)


class Discovery:
    def __init__(self, root):
        token, key, region = settings(root)
        self.tmdb = TMDB(token, key, region)
        self.anilist = AniList()
        self.tvmaze = TVmaze(region)

    def route(self, endpoint, query):
        try:
            pairs = parse_qsl(query, keep_blank_values=True, max_num_fields=8)
            requested = [value for key, value in pairs if key == "region"]
            if not requested:
                return 200, self.read(endpoint, query)
            if len(requested) != 1 or not re.fullmatch(r"[A-Z]{2}", requested[0]):
                raise Invalid("Use one two-letter catalogue region.")
            regional = copy(self)
            regional.tmdb, regional.tvmaze = copy(self.tmdb), copy(self.tvmaze)
            regional.tmdb.region = regional.tvmaze.region = requested[0]
            options = urlencode([(key, value) for key, value in pairs if key != "region"])
            return 200, regional.read(endpoint, options)
        except ProviderError as error:
            status = {"not_found": 404, "not_configured": 503, "rate_limited": 429}.get(error.code, 502)
            if error.retry_after and error.code == "rate_limited":
                return status, {"issue": error.public()}, {"Retry-After": str(error.retry_after)}
            return status, {"issue": error.public()}
        except (KeyError, TypeError, AttributeError, OverflowError):
            # Unexpected upstream schema changes should never leak provider responses or credentials.
            return 502, {"issue": {"code": "invalid_response"}}

    def read(self, endpoint, query):
        if endpoint == "feed":
            opts = arguments(query, ("kind", "mode", "page", "q", "genre"))
            kind = opts.get("kind", "movie")
            mode = opts.get("mode", "popular")
            page = number(opts.get("page", "1"), 100, "page")
            q = opts.get("q", "").strip()
            genre = opts.get("genre", "")
            if (kind not in KINDS or mode not in MODES or len(q) > 120 or "\x00" in q or
                    len(genre) > 50 or "\x00" in genre):
                raise Invalid("Invalid kind, list, or search.")
            if mode == "search" and len(q) < 2:
                raise Invalid("Enter at least two characters.")
            if kind == "anime":
                if mode not in {"seasonal", "popular", "top", "search", "trending"}:
                    raise Invalid("Choose a supported anime list.")
                return self.anilist.feed(mode, page, q if mode == "search" else "", genre)
            if mode == "seasonal" or (kind == "all" and mode != "search"):
                raise Invalid("Choose a supported catalog list.")
            if (mode == "trending" and kind not in {"movie", "tv"}) or (mode == "upcoming" and kind != "movie"):
                raise Invalid("Choose a supported catalog list.")
            filter_id = number(genre, 99999, "genre") if genre else None
            if filter_id and mode not in {"popular", "top"}:
                raise Invalid("Genre filters are available for Popular and Top rated.")
            return self.tmdb.feed(kind, mode, page, q, filter_id)
        watch_options = re.fullmatch(r"watch-options/(tmdb-(movie|tv)-([1-9][0-9]{0,9}))", endpoint)
        if watch_options:
            arguments(query, ())
            kind, key = watch_options[2], number(watch_options[3], 2**31 - 1, "title ID")
            data = self.tmdb.get(f"/{kind}/{key}/watch/providers", ttl=86400)
            local = data.get("results", {}).get(self.tmdb.region, {})
            listing = local.get("link") or ""
            parsed = urlsplit(listing)
            if parsed.scheme != "https" or parsed.netloc != "www.themoviedb.org":
                listing = ""
            names = list(dict.fromkeys(row["provider_name"] for option in ("flatrate", "free", "ads", "rent", "buy")
                                       for row in local.get(option, []) if isinstance(row.get("provider_name"), str)))
            return {"region": self.tmdb.region, "listing": listing, "providers": names[:20]}
        if endpoint == "platforms":
            arguments(query, ())
            return {"items": self.tmdb.regional_platforms(), "region": self.tmdb.region}
        if endpoint == "collection":
            opts = arguments(query, ("name", "platform"))
            name = opts.get("name")
            key = opts.get("platform")
            if name == "platform" and key in PLATFORMS:
                return self.tmdb.platform(key)
            if key is None and name == "current-tv":
                return self.tmdb.current_tv(date.today())
            if key is None and name == "recent":
                return self.tmdb.recent_movies(date.today())
            raise Invalid("Choose a supported collection or streaming platform.")
        if endpoint == "genres":
            opts = arguments(query, ("kind",))
            kind = opts.get("kind")
            if kind == "anime":
                return {"items": [{"id": value, "name": value} for value in self.anilist.genres()]}
            if kind not in KINDS - {"anime", "all"}:
                raise Invalid("Choose a catalog type.")
            media = "movie" if kind in {"movie", "cartoon-movie"} else "tv"
            return {"items": [{"id": key, "name": name} for key, name in self.tmdb.genres(media).items()]}
        if endpoint == "schedule":
            opts = arguments(query, ("kind", "date", "page"))
            day = date.today()
            if "date" in opts:
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", opts["date"]):
                    raise Invalid("Use a date in YYYY-MM-DD format.")
                try:
                    day = date.fromisoformat(opts["date"])
                except ValueError:
                    raise Invalid("Invalid schedule date.") from None
            if abs((day - date.today()).days) > 30:
                raise Invalid("Choose a date within 30 days of today.")
            page = number(opts.get("page", "1"), 100, "page")
            kind = opts.get("kind", "tv")
            if kind == "tv":
                return {**self.tvmaze.schedule(day, page), "region": self.tvmaze.region, "date": day.isoformat()}
            if kind == "anime":
                return {**self.anilist.schedule(day, page), "region": "UTC", "date": day.isoformat()}
            raise Invalid("Choose TV or anime.")
        match = re.fullmatch(rf"title/({REMOTE_ID})(?:/season/([0-9]{{1,5}}))?", endpoint)
        if not match:
            raise ProviderError("catalog", "not_found")
        arguments(query, ())
        prefix, key = match[1].rsplit("-", 1)
        key = number(key, 2**31 - 1, "title ID")
        if match[2] is not None:
            season = int(match[2])
            if prefix == "tmdb-tv":
                return {"items": self.tmdb.season(key, season)}
            if prefix == "tvmaze":
                return {"items": self.tvmaze.season(key, season)}
            raise ProviderError("catalog", "not_found")
        if prefix == "anilist":
            return self.anilist.details(key).public()
        if prefix == "tvmaze":
            title = self.tvmaze.details(key)
            if self.tmdb.configured:
                try:
                    tmdb_id = self.tmdb.find_tv(title.provider_ids)
                    if tmdb_id:
                        canonical = self.tmdb.details("tv", tmdb_id)
                        canonical.provider_ids.update(title.provider_ids)
                        canonical.next_episode = title.next_episode or canonical.next_episode
                        canonical.episode_attribution_url = title.attribution_url
                        return canonical.public()
                except ProviderError:
                    pass
            return title.public()
        title = self.tmdb.details(prefix.removeprefix("tmdb-"), key)
        if prefix == "tmdb-tv":
            try:
                match = self.tvmaze.lookup(title)
                if match:
                    tvmaze_id = match["id"]
                    title.provider_ids["tvmaze"] = tvmaze_id
                    title.episode_attribution_url = f"https://www.tvmaze.com/shows/{tvmaze_id}"
                    if not title.next_episode and match.get("status") != "Ended":
                        row = self.tvmaze.http.json(f"/shows/{tvmaze_id}", params={"embed": "nextepisode"}, ttl=600)
                        episode = (row.get("_embedded") or {}).get("nextepisode")
                        if episode:
                            title.next_episode = self.tvmaze.episode(episode)
            except ProviderError as error:
                title.schedule_status = error.code
        return title.public()

