"""Translate provider payloads into the same public title and episode models."""
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from itertools import zip_longest

from .availability import availability, release_state
from .descriptions import describe
from .provider_http import ProviderError, ProviderHTTP


def compact(*values):
    return list(dict.fromkeys(value for value in values if value))


def secure_image(value):
    return value if isinstance(value, str) and value.startswith("https://") else None


def tmdb_image(path, size):
    if path and re.fullmatch(r"/[A-Za-z0-9_.-]+", path):
        return f"https://image.tmdb.org/t/p/{size}{path}"
    return None


def youtube(key):
    if key and re.fullmatch(r"[A-Za-z0-9_-]{11}", key):
        return "https://www.youtube-nocookie.com/embed/" + key
    return None


PLATFORMS = {
    "netflix": ("Netflix", (8,)), "prime-video": ("Prime Video", (9,)),
    "disney-plus": ("Disney+", (337,)), "max": ("Max", (1899, 384)),
    "apple-tv": ("Apple TV", (350,)), "paramount-plus": ("Paramount+", (531, 2303, 2616)), "hulu": ("Hulu", (15,)),
}


def tv_release(row, today):
    first = row.get("first_air_date") or ""
    last = row.get("last_episode_to_air") or {}
    following = row.get("next_episode_to_air") or {}
    recent = (today - timedelta(days=7)).isoformat()
    future = (today + timedelta(days=14)).isoformat()
    now = today.isoformat()
    aired = last.get("air_date") or ""
    scheduled = following.get("air_date") or ""
    season = next((entry for entry in row.get("seasons", [])
                   if entry.get("season_number") == last.get("season_number")), {})
    premiere = season.get("air_date") or ""
    if now < first <= future:
        return {"kind": "coming_soon", "date": first}
    if (last.get("season_number") or 0) > 1 and recent <= premiere <= now:
        return {"kind": "new_season", "date": premiere, "season": last["season_number"]}
    if recent <= aired <= now:
        return {"kind": "new_episode", "date": aired, "season": last.get("season_number"),
                "episode": last.get("episode_number")}
    if now <= scheduled <= future:
        return {"kind": "coming_soon", "date": scheduled, "season": following.get("season_number"),
                "episode": following.get("episode_number")}
    return None


def title_logo(row):
    logos = [logo for logo in (row.get("images") or {}).get("logos", [])
             if logo.get("iso_639_1") in ("en", None) and tmdb_image(logo.get("file_path"), "w500")]
    if logos:
        best = max(logos, key=lambda logo: (logo.get("iso_639_1") == "en", logo.get("vote_average") or 0))
        return tmdb_image(best["file_path"], "w500")
    return None


@dataclass
class Episode:
    id: int
    provider: str
    season: int | None
    number: int | None
    name: str | None
    airs_at: str | None = None
    runtime: int | None = None
    description: str = ""
    still_url: str | None = None
    synopsis: str | None = None
    description_notes: list[str] = field(default_factory=list)


@dataclass
class Title:
    id: str
    provider: str
    provider_ids: dict[str, int | str]
    kind: str
    name: str
    description: str = ""
    alternative_titles: list[str] = field(default_factory=list)
    genres: list[str] = field(default_factory=list)
    poster_url: str | None = None
    backdrop_url: str | None = None
    release_date: str | None = None
    rating: float | None = None
    runtime: int | None = None
    status: str | None = None
    seasons: list[dict] = field(default_factory=list)
    episodes: list[Episode] = field(default_factory=list)
    episode_count: int | None = None
    next_episode: Episode | None = None
    cast: list[dict] = field(default_factory=list)
    crew: list[dict] = field(default_factory=list)
    recommendations: list[dict] = field(default_factory=list)
    trailer_url: str | None = None
    attribution_url: str = ""
    episode_attribution_url: str | None = None
    schedule_status: str | None = None
    local_id: int | None = None
    stream_available: bool = False
    download_available: bool = False
    logo_url: str | None = None
    age_rating: str | None = None
    synopsis: str | None = None
    description_notes: list[str] = field(default_factory=list)
    genre_ids: list[int] = field(default_factory=list)
    release_event: dict | None = None
    media_format: str | None = None

    def public(self):
        item = asdict(self)
        item["availability"] = availability(
            release_state(self.release_date, self.status),
            trailer=bool(self.trailer_url),
            stream="available" if self.stream_available else "unavailable",
            download="available" if self.download_available else "unavailable",
        )
        return item


def page_result(items, has_more=False):
    return {"items": [item.public() for item in items], "has_more": bool(has_more)}


class TMDB:
    name = "tmdb"

    def __init__(self, token, key, region):
        self.configured = bool(token or key)
        self.region = region
        self.http = ProviderHTTP(self.name, "https://api.themoviedb.org/3", token, key)

    def get(self, path, params=None, ttl=300):
        if not self.configured:
            raise ProviderError(self.name, "not_configured")
        result = self.http.json(path, params=params, ttl=ttl)
        if not isinstance(result, dict):
            raise ProviderError(self.name, "invalid_response")
        return result

    def genres(self, media):
        data = self.get(f"/genre/{media}/list", {"language": "en-US"}, ttl=86400)
        return {genre["id"]: genre["name"] for genre in data["genres"]}

    def normalize(self, row, media, genre_names=None):
        key = row["id"]
        kind = "movie" if media == "movie" else "tv"
        genre_ids = row.get("genre_ids", [])
        genres = [genre["name"] for genre in row.get("genres", [])]
        genres = genres or [(genre_names or {}).get(g) for g in genre_ids]
        if 16 in genre_ids or any(genre["id"] == 16 for genre in row.get("genres", [])):
            kind = "anime" if row.get("original_language") == "ja" else "cartoon"
        name = row.get("title") or row.get("name") or row.get("original_title") or row.get("original_name")
        key_name = f"tmdb-{media}-{key}"
        release = row.get("release_date") or row.get("first_air_date")
        rating = row.get("vote_average") if row.get("vote_count", 0) > 0 else None
        runtime = row.get("runtime") or next(iter(row.get("episode_run_time") or []), None)
        ids = {"tmdb": key, "tmdb_media": media}
        external = row.get("external_ids") or {}
        imdb = external.get("imdb_id") or row.get("imdb_id")
        if imdb:
            ids["imdb"] = imdb
        if external.get("tvdb_id"):
            ids["tvdb"] = external["tvdb_id"]
        return Title(key_name, self.name, ids, kind, name,
                     alternative_titles=compact(row.get("original_title"), row.get("original_name")),
                     genres=compact(*genres), poster_url=tmdb_image(row.get("poster_path"), "w500"),
                     backdrop_url=tmdb_image(row.get("backdrop_path"), "w1280"), release_date=release or None,
                     rating=rating, runtime=runtime, status=row.get("status"), genre_ids=genre_ids,
                     attribution_url=f"https://www.themoviedb.org/{media}/{key}", **describe(row.get("overview")))

    def feed(self, kind, mode, page, query, genre):
        media = "movie" if kind in {"movie", "cartoon-movie"} else "tv"
        animation = kind in {"cartoon", "cartoon-movie"}
        params = {"language": "en-US", "page": page}
        if mode == "search":
            endpoint = "multi" if kind == "all" else media
            data = self.get(f"/search/{endpoint}", {**params, "query": query, "include_adult": "false"})
        elif mode == "trending":
            data = self.get(f"/trending/{media}/week", params)
        elif mode == "upcoming":
            data = self.get("/discover/movie", {**params, "region": self.region,
                            "primary_release_date.gte": date.today().isoformat(),
                            "primary_release_date.lte": (date.today() + timedelta(days=120)).isoformat(),
                            "sort_by": "primary_release_date.asc", "include_adult": "false"})
        elif genre or animation:
            criteria = ([16] if animation and genre != 16 else []) + ([genre] if genre else [])
            data = self.get(f"/discover/{media}", {**params, "include_adult": "false",
                            "with_genres": ",".join(map(str, criteria)),
                            "sort_by": "vote_average.desc" if mode == "top" else "popularity.desc",
                            **({"vote_count.gte": 50} if mode == "top" else {})})
        else:
            endpoint = "top_rated" if mode == "top" else "popular"
            data = self.get(f"/{media}/{endpoint}", params)
        items = []
        seen = set()
        for row in data.get("results", []):
            actual = row.get("media_type", media)
            if actual not in ("movie", "tv") or row.get("adult"):
                continue
            title = self.normalize(row, actual)
            if title.name and title.id not in seen and (
                title.kind == "cartoon" if animation else title.kind != "anime"
            ):
                seen.add(title.id)
                items.append(title)
        return page_result(items, page < min(data.get("total_pages", 0), 100))

    def details(self, media, key):
        classification = "release_dates" if media == "movie" else "content_ratings"
        row = self.get(f"/{media}/{key}", {
            "language": "en-US",
            "append_to_response": "credits,videos,recommendations,external_ids,alternative_titles,images," + classification,
            "include_image_language": "en,null",
        }, ttl=600)
        if row.get("adult"):
            raise ProviderError(self.name, "not_found")
        title = self.normalize(row, media)
        country = next((item for item in (row.get(classification) or {}).get("results", [])
                        if item.get("iso_3166_1") == self.region), {})
        title.age_rating = country.get("rating") or next(
            (item["certification"] for item in country.get("release_dates", []) if item.get("certification")), None)
        title.logo_url = title_logo(row)
        aliases = row.get("alternative_titles", {})
        title.alternative_titles = compact(*title.alternative_titles, *(
            item.get("title") for item in aliases.get("titles", aliases.get("results", []))
        ))[:15]
        credits = row.get("credits", {})
        title.cast = [{"name": person["name"], "role": person.get("character")} for person in credits.get("cast", [])[:10]]
        title.crew = [{"name": person["name"], "role": person.get("job")} for person in credits.get("crew", [])
                      if person.get("job") in {"Director", "Writer", "Screenplay", "Executive Producer"}][:10]
        title.crew.extend({"name": person["name"], "role": "Creator"} for person in row.get("created_by", [])[:5])
        videos = [v for v in row.get("videos", {}).get("results", [])
                  if v.get("site") == "YouTube" and v.get("type") == "Trailer" and youtube(v.get("key"))]
        if videos:
            title.trailer_url = youtube(max(videos, key=lambda v: bool(v.get("official")))["key"])
        title.seasons = [{"number": s["season_number"], "name": s.get("name"), "episode_count": s.get("episode_count"),
                          "airs_at": s.get("air_date")} for s in row.get("seasons", [])]
        title.episode_count = row.get("number_of_episodes")
        next_episode = row.get("next_episode_to_air")
        if next_episode:
            title.next_episode = self.episode(next_episode)
        title.recommendations = [self.normalize(r, media).public() for r in row.get(
            "recommendations", {}).get("results", []) if not r.get("adult")][:12]
        return title

    @staticmethod
    def episode(row):
        return Episode(row["id"], "tmdb", row.get("season_number"), row.get("episode_number"),
                       row.get("name"), row.get("air_date"), row.get("runtime"),
                       still_url=tmdb_image(row.get("still_path"), "w300"), **describe(row.get("overview")))

    def season(self, key, number):
        data = self.get(f"/tv/{key}/season/{number}", {"language": "en-US"}, ttl=600)
        return [asdict(self.episode(row)) for row in data.get("episodes", [])]

    def find_tv(self, provider_ids):
        imdb = provider_ids.get("imdb")
        if not imdb or not re.fullmatch(r"tt[0-9]+", imdb):
            return None
        results = self.get(f"/find/{imdb}", {"external_source": "imdb_id"}, ttl=1800).get("tv_results", [])
        return results[0]["id"] if len(results) == 1 else None

    def regional_platforms(self):
        offers = {}
        for kind in ("movie", "tv"):
            rows = self.get(f"/watch/providers/{kind}", {"watch_region": self.region, "language": "en-US"}, ttl=86400)
            offers[kind] = {row["provider_id"]: row for row in rows.get("results", [])}
        options = []
        for key, (name, ids) in PLATFORMS.items():
            kinds = {kind: [ident for ident in ids if ident in rows] for kind, rows in offers.items()}
            picked = next((offers[kind][idents[0]] for kind, idents in kinds.items() if idents), None)
            if picked:
                options.append({"key": key, "name": name, "logo_url": tmdb_image(picked.get("logo_path"), "w92"),
                                "providers": {kind: idents for kind, idents in kinds.items() if idents}})
        return options

    def platform(self, key):
        option = next((item for item in self.regional_platforms() if item["key"] == key), None)
        if option is None:
            raise ProviderError(self.name, "not_found")
        groups = []
        for kind, idents in option["providers"].items():
            data = self.get(f"/discover/{kind}", {
                "language": "en-US", "watch_region": self.region, "with_watch_providers": "|".join(map(str, idents)),
                "with_watch_monetization_types": "flatrate", "include_adult": "false", "sort_by": "popularity.desc",
            }, ttl=900)
            groups.append([self.normalize(row, kind) for row in data.get("results", []) if not row.get("adult")][:12])
        items = [item for pair in zip_longest(*groups) for item in pair if item is not None]
        return {**page_result(items[:16]), "region": self.region}

    def recent_movies(self, today):
        start = (today - timedelta(days=45)).isoformat()
        end = today.isoformat()
        data = self.get("/discover/movie", {"language": "en-US", "include_adult": "false",
                        "primary_release_date.gte": start, "primary_release_date.lte": end,
                        "sort_by": "popularity.desc"}, ttl=900)
        items = []
        for row in data.get("results", []):
            release = row.get("release_date") or ""
            if not row.get("adult") and start <= release <= end:
                item = self.normalize(row, "movie")
                item.release_event = {"kind": "recently_released", "date": release}
                items.append(item)
        return page_result(items[:16])

    def current_tv(self, today):
        defaults = {"language": "en-US", "include_adult": "false", "sort_by": "popularity.desc"}
        end = (today + timedelta(days=14)).isoformat()
        data = self.get("/discover/tv", {**defaults, "air_date.gte": (today - timedelta(days=7)).isoformat(),
                       "air_date.lte": end}, ttl=900)
        upcoming = []
        try:
            premieres = self.get("/discover/tv", {**defaults, "first_air_date.gte": (today + timedelta(days=1)).isoformat(),
                                 "first_air_date.lte": end}, ttl=900)
            upcoming = [row for row in premieres.get("results", []) if today.isoformat() < (row.get("first_air_date") or "") <= end][:3]
        except ProviderError:
            pass
        items = []
        seen = set()
        schedule = data.get("results", [])
        for row in [*schedule[:2], *upcoming, *schedule[2:]]:
            if row.get("adult"):
                continue
            title = self.normalize(row, "tv")
            if title.kind == "anime" or title.id in seen:
                continue
            seen.add(title.id)
            title.release_event = tv_release(row, today)
            # Enrich the first visible cards without issuing a detail request for every result.
            if len(items) < 4:
                try:
                    info = self.get(f"/tv/{row['id']}", {"language": "en-US", "append_to_response": "images",
                                    "include_image_language": "en,null"}, ttl=900)
                    title.release_event = tv_release(info, today) or title.release_event
                    title.logo_url = title_logo(info)
                except ProviderError:
                    pass
            items.append(title)
            if len(items) >= 12:
                break
        return page_result(items)


ANIME_FIELDS = """
id idMal isAdult title { english romaji native } synonyms description(asHtml:false) genres
coverImage { large extraLarge } bannerImage startDate { year month day } averageScore
duration status format episodes season seasonYear
nextAiringEpisode { id episode airingAt }
"""


def fuzzy_date(value):
    if not value or not value.get("year"):
        return None
    result = str(value["year"])
    for field_name in ("month", "day"):
        if not value.get(field_name):
            break
        result += f"-{value[field_name]:02d}"
    return result


def anime_episode(row):
    return Episode(row["id"], "anilist", None, row["episode"], None,
                   datetime.fromtimestamp(row["airingAt"], timezone.utc).isoformat())


class AniList:
    def __init__(self):
        self.http = ProviderHTTP("anilist", "https://graphql.anilist.co")

    def query(self, query, variables, ttl=180):
        envelope = self.http.json(body={"query": query, "variables": variables}, ttl=ttl)
        if not isinstance(envelope, dict) or not envelope.get("data"):
            status = next((error.get("status") for error in envelope.get("errors", [])), None) if isinstance(envelope, dict) else None
            raise ProviderError("anilist", "not_found" if status == 404 else "offline")
        return envelope["data"]

    def normalize(self, row):
        names = row["title"]
        name = names.get("english") or names.get("romaji") or names.get("native")
        ids = {"anilist": row["id"]}
        if row.get("idMal"):
            ids["mal"] = row["idMal"]
        score = row.get("averageScore")
        return Title(f"anilist-{row['id']}", "anilist", ids, "anime", name,
                     alternative_titles=compact(names.get("romaji"), names.get("native"), *(row.get("synonyms") or []))[:15],
                     genres=row.get("genres") or [], poster_url=secure_image((row.get("coverImage") or {}).get("large")),
                     backdrop_url=secure_image(row.get("bannerImage") or (row.get("coverImage") or {}).get("extraLarge")),
                     release_date=fuzzy_date(row.get("startDate")), rating=score / 10 if score is not None else None,
                     runtime=row.get("duration"), status=row.get("status"), episode_count=row.get("episodes"), media_format=row.get("format"),
                     next_episode=anime_episode(row["nextAiringEpisode"]) if row.get("nextAiringEpisode") else None,
                     attribution_url=f"https://anilist.co/anime/{row['id']}", **describe(row.get("description")))

    def feed(self, mode, page, query, genre):
        today = date.today()
        variables = {"page": page, "perPage": 18}
        declarations = ["$page:Int!", "$perPage:Int!"]
        criteria = ["type:ANIME", "isAdult:false"]
        if query:
            variables["search"] = query
            declarations.append("$search:String!")
            criteria.append("search:$search")
        else:
            sorts = {"top": "SCORE_DESC", "trending": "TRENDING_DESC"}
            criteria.append("sort:[" + sorts.get(mode, "POPULARITY_DESC") + "]")
        if genre:
            variables["genre"] = genre
            declarations.append("$genre:String!")
            criteria.append("genre:$genre")
        if mode == "seasonal":
            season = ("WINTER", "SPRING", "SUMMER", "FALL")[(today.month - 1) // 3]
            variables.update(season=season, year=today.year)
            declarations.extend(("$season:MediaSeason!", "$year:Int!"))
            criteria.extend(("season:$season", "seasonYear:$year"))
        data = self.query("query (" + ",".join(declarations) + ") { Page(page:$page,perPage:$perPage) { "
                          "pageInfo { hasNextPage } media(" + ",".join(criteria) + ") { " + ANIME_FIELDS + " } } }",
                          variables)["Page"]
        return page_result([self.normalize(row) for row in data.get("media", []) if not row.get("isAdult")],
                           data.get("pageInfo", {}).get("hasNextPage"))

    def details(self, key):
        data = self.query("query($id:Int!) { Media(id:$id,type:ANIME,isAdult:false) { " + ANIME_FIELDS
                          + " trailer { id site } } }", {"id": key})
        row = data.get("Media")
        if not row or row.get("isAdult"):
            raise ProviderError("anilist", "not_found")
        title = self.normalize(row)
        trailer = row.get("trailer") or {}
        if trailer.get("site") == "youtube":
            title.trailer_url = youtube(trailer.get("id"))
        return title

    def genres(self):
        return self.query("{ GenreCollection }", {}, ttl=600)["GenreCollection"]

    def schedule(self, day, page):
        start = int(datetime.combine(day, datetime.min.time(), timezone.utc).timestamp())
        data = self.query("""
        query($page:Int!, $from:Int!, $to:Int!) {
          Page(page:$page,perPage:18) { pageInfo { hasNextPage }
            airingSchedules(airingAt_greater:$from,airingAt_lesser:$to,sort:TIME) {
              id episode airingAt media { """ + ANIME_FIELDS + """ }
            }
          }
        }""", {"page": page, "from": start - 1, "to": start + 86400})["Page"]
        entries = [{"title": self.normalize(row["media"]).public(), "episode": asdict(anime_episode(row))}
                   for row in data.get("airingSchedules", []) if row.get("media") and not row["media"].get("isAdult")]
        return {"items": entries, "has_more": data.get("pageInfo", {}).get("hasNextPage", False)}


class TVmaze:
    def __init__(self, region):
        self.region = region
        self.http = ProviderHTTP("tvmaze", "https://api.tvmaze.com")

    def normalize(self, row):
        key = row["id"]
        ids = {"tvmaze": key}
        for name, val in (row.get("externals") or {}).items():
            if val:
                ids["tvdb" if name == "thetvdb" else name] = val
        kind = "cartoon" if row.get("type") == "Animation" else "tv"
        image = row.get("image") or {}
        return Title(f"tvmaze-{key}", "tvmaze", ids, kind, row["name"],
                     genres=row.get("genres") or [], poster_url=secure_image(image.get("medium")),
                     backdrop_url=secure_image(image.get("original")), release_date=row.get("premiered"),
                     rating=(row.get("rating") or {}).get("average"), runtime=row.get("runtime") or row.get("averageRuntime"),
                     status=row.get("status"), attribution_url=f"https://www.tvmaze.com/shows/{key}",
                     **describe(row.get("summary")))

    @staticmethod
    def episode(row):
        return Episode(row["id"], "tvmaze", row.get("season"), row.get("number"), row.get("name"),
                       row.get("airstamp") or row.get("airdate"), row.get("runtime"),
                       still_url=secure_image((row.get("image") or {}).get("medium")), **describe(row.get("summary")))

    def lookup(self, title):
        ids = title.provider_ids
        if ids.get("imdb") and re.fullmatch(r"tt[0-9]+", ids["imdb"]):
            params = {"imdb": ids["imdb"]}
        elif type(ids.get("tvdb")) is int:
            params = {"thetvdb": ids["tvdb"]}
        else:
            return None
        try:
            return self.http.json("/lookup/shows", params=params, ttl=1800)
        except ProviderError as error:
            if error.code != "not_found":
                raise
            return None

    def details(self, key):
        row = self.http.json(f"/shows/{key}", params={"embed": "nextepisode"}, ttl=600)
        title = self.normalize(row)
        next_episode = (row.get("_embedded") or {}).get("nextepisode")
        if next_episode:
            title.next_episode = self.episode(next_episode)
        seasons = self.http.json(f"/shows/{key}/seasons", ttl=600)
        title.seasons = [{"number": season["number"], "name": season.get("name"),
                          "episode_count": season.get("episodeOrder"), "airs_at": season.get("premiereDate")}
                         for season in seasons]
        return title

    def season(self, key, number):
        seasons = self.http.json(f"/shows/{key}/seasons", ttl=600)
        season = next((season for season in seasons if season["number"] == number), None)
        if not season:
            return []
        rows = self.http.json(f"/seasons/{season['id']}/episodes", ttl=600)
        return [asdict(self.episode(row)) for row in rows]

    def schedule(self, day, page):
        rows = self.http.json("/schedule", params={"date": day.isoformat(), "country": self.region})
        start = 18 * (page - 1)
        return {"items": [{"title": self.normalize(row["show"]).public(), "episode": asdict(self.episode(row))}
                          for row in rows[start:start + 18]], "has_more": len(rows) > start + 18}

