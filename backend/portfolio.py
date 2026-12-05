"""Curated full films and archival episodes with source-level rights records."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass

from .catalog import save_title, titles
from .media_sources import (
    registered,
    save_target,
    snapshot,
    source_configuration,
    source_insert,
)
from .storage import connect

COMMONS = "https://upload.wikimedia.org/wikipedia/commons/"
PD = "https://creativecommons.org/publicdomain/mark/1.0/"
CC0 = "https://creativecommons.org/publicdomain/zero/1.0/"


@dataclass(frozen=True)
class Video:
    slug: str
    directory: str
    filename: str
    minimum_seconds: int
    heights: tuple[int, ...]
    rights: str
    license_url: str
    attribution: str
    audio: str = "English"
    episode: int = 0
    name: str = ""
    archive: str = ""
    local_feature: str = ""

    def locations(self, root, local_only):
        if self.local_feature and (root / self.local_feature).is_file():
            yield self.local_feature
        for height in self.heights:
            for extension in ("mp4", "webm"):
                local = f"portfolio/{self.slug}-{height}.{extension}"
                if (root / local).is_file():
                    yield local
                    break
            else:
                if local_only:
                    continue
                asset = f"{self.filename}.{height}p.vp9.webm"
                yield f"{COMMONS}transcoded/{self.directory}/{self.filename}/{asset}"
        if self.archive and not local_only and not (self.local_feature and (root / self.local_feature).is_file()):
            yield self.archive


@dataclass(frozen=True)
class CollectionTitle:
    name: str
    year: int
    category: str
    description: str
    genres: tuple[str, ...]
    video: tuple[Video, ...]

    @property
    def poster(self):
        return f"portfolio/artwork/{self.video[0].slug}.webp"


TITLES = (
    CollectionTitle("Sita Sings the Blues", 2008, "Movies",
                    "Nina Paley interweaves her own story with an animated retelling of the Ramayana, told through songs and several visual styles.",
                    ("Animation", "Comedy", "Drama"), (
        Video("sita", "e/e4", "Sita_Sings_the_Blues.webm", 4800, (480, 240),
              "Nina Paley's CC0 dedication of the feature, as documented at sitasingstheblues.com. Full feature from Wikimedia Commons.",
              CC0, "Nina Paley · Sita Sings the Blues.",
              archive="https://dn800305.us.archive.org/0/items/Sita_Sings_the_Blues/Sita_Sings_the_Blues_small.mp4",
              local_feature="portfolio/sita-feature.mp4"),
    )),
    CollectionTitle("The Memphis Belle: A Story of a Flying Fortress", 1944, "Movies",
                    "William Wyler's wartime documentary follows the crew of the Memphis Belle on its final scheduled mission.",
                    ("Documentary",), (
        Video("memphis-belle", "f/f2", "The_Memphis_Belle_-_A_Story_of_a_Flying_Fortress.webm", 2300, (1080, 480, 240),
              "Original U.S. Army Air Forces and Office of War Information production. Public domain in the United States.",
              PD, "William Wyler and the U.S. Army Air Forces. Courtesy of the National Archives and Records Administration."),
    )),
    CollectionTitle("The Big Picture", 1951, "Series",
                    "The U.S. Army television documentary series presented military life and history to audiences at home. This is a selection from the archive.",
                    ("Documentary", "History"), (
        Video("big-picture-547", "f/f1", "Big_Picture_-_Special_Forces.webm", 1650, (480, 240),
              "Episode 547. U.S. Army Audiovisual Center production, public domain in the United States. National Archives record 2569782.",
              PD, "U.S. Army Audiovisual Center. Courtesy of the National Archives and Records Administration.",
              episode=547, name="Special Forces",
              archive="https://dn600204.us.archive.org/0/items/gov.archives.arc.2569782/gov.archives.arc.2569782_512kb.mp4",
              local_feature="portfolio/big-picture-547.mp4"),
    )),
)

# Observed durations of the bundled editions and reviewed archival renditions.
EDITION_DETAILS = {
    "portfolio/artwork/sita.webp": ("Feature film", 4891, 0),
    "portfolio/artwork/big-picture-547.webp": ("Documentary episode", 1717, 1),
    "portfolio/artwork/flying-ace.webp": ("Feature film", 3946, 2),
    "portfolio/artwork/memphis-belle.webp": ("Documentary", 2411, 2),
    "films/bunny.webp": ("Short film", 596, 3),
    "films/elephants.webp": ("Short film", 654, 3),
    "films/sintel.webp": ("Short film", 888, 3),
    "films/tears.webp": ("Short film", 734, 3),
    "open/spring.png": ("Short film", 464, 3),
    "open/caminandes.png": ("Animated shorts", None, 3),
}


def edition_details(row):
    poster = (row.get("poster_url") or "").removeprefix("/media/")
    if not row.get("edition") and poster in EDITION_DETAILS:
        label, seconds, order = EDITION_DETAILS[poster]
        row["edition"] = {"label": label, "runtime_seconds": seconds, "order": order}
    edition = row.get("edition")
    if edition and len(row.get("episodes", [])) > 1:
        row["edition"] = {**edition, "runtime_seconds": None}
    return row


def verify(resolver, video, location):
    browser_download = not location.startswith("https:") or location.startswith(COMMONS)
    source = source_configuration({
        "label": "Complete archival release", "location": location, "format": location.rsplit(".", 1)[1],
        "stream_allowed": True, "download_allowed": browser_download, "offline_allowed": browser_download,
        "download_delivery": "cors" if location.startswith(COMMONS) else "local",
        "authorization": video.rights, "license_url": video.license_url, "attribution": video.attribution,
        "audio_tracks": [{"language": "zxx" if video.audio == "Silent" else "en", "name": video.audio}],
    }, resolver.origins)
    result = resolver.inspect(source)
    dimensions = result.get("dimensions")
    if result["verification"] != "verified" or not dimensions:
        print(f'{video.slug} ({location}): {result.get("verification_error") or "could not verify coded dimensions"}')
        return None
    duration = result.get("duration")
    if duration is None or duration < video.minimum_seconds:
        print(f"{video.slug} ({location}): Could not verify the expected full runtime.")
        return None
    source["width"], source["height"] = dimensions
    source["label"] = f'{dimensions[1]}p · {source["format"].upper()}'
    return source, result


def add_title(db, title):
    category = db.execute("SELECT id FROM categories WHERE name=?", (title.category,)).fetchone()
    if not category:
        raise ValueError(f"Create the {title.category} category before installing {title.name}.")
    genres = []
    for genre in title.genres:
        db.execute("INSERT OR IGNORE INTO genres(name) VALUES (?)", (genre,))
        genres.append(db.execute("SELECT id FROM genres WHERE name=?", (genre,)).fetchone()[0])
    return save_title(db, {
        "name": title.name, "year": title.year, "rating": 0, "category_id": category[0],
        "poster": title.poster, "source": "", "description": title.description, "genre_ids": genres,
        "episodes": [{"season": 1, "number": item.episode, "name": item.name, "source": ""}
                     for item in title.video if item.episode],
    })


def install_portfolio_media(database, resolver, *, local_only=False):
    candidates = [(title, video, location) for title in TITLES for video in title.video
                  for location in video.locations(resolver.media_root, local_only)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda candidate: verify(resolver, *candidate[1:]), candidates))
    verified_titles = set()
    with closing(connect(database)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        for (title, video, _), checked in zip(candidates, outcomes, strict=True):
            if not checked:
                continue
            source, result = checked
            existing = db.execute(
                "SELECT id FROM titles WHERE casefold(name)=? AND year=? ORDER BY id LIMIT 1",
                (title.name.casefold(), title.year),
            ).fetchone()
            local = existing["id"] if existing else add_title(db, title)
            row = titles(db, key=local)[0]
            episodes = [item for item in row["episodes"] if (item["season"], item["number"]) == (1, video.episode)]
            if video.episode and not episodes:
                # Preserve administrator edits to existing titles and episode numbering.
                continue
            episode = episodes[0] if episodes else None
            key = f"local-{local}"
            coords = (1, video.episode) if episode else (-1, -1)
            target = save_target(db, key, *coords, snapshot(row, episode), local_title_id=local,
                                 local_episode_id=episode["id"] if episode else None)
            current = db.execute("SELECT id, revision FROM media_sources WHERE target_id=? AND location=?",
                                 (target, source["location"])).fetchone()
            if current and current["revision"]:
                verified_titles.add(title.name)
                continue
            ident = current["id"] if current else source_insert(db, target, source)
            resolver.apply_verification(db, registered(db, source_id=ident)[0], result)
            db.execute("INSERT OR IGNORE INTO portfolio_titles(title_id) VALUES (?)", (local,))
            verified_titles.add(title.name)
            print(f'{title.name} · {source["label"]} · full archival release')
    print(f"{len(verified_titles)} portfolio titles had media verified.")
    return bool(verified_titles)
