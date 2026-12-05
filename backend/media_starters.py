"""Register the authorized media distributed with the optional open-film catalogue."""

import json
from contextlib import closing

from .catalog import save_title, titles
from .demo import DEMO_FILMS
from .media_probe import ProbeError, verify_source
from .media_sources import (
    now_text,
    save_target,
    snapshot,
    source_configuration,
    source_insert,
)
from .storage import connect

BY_30 = "https://creativecommons.org/licenses/by/3.0/"
BY_40 = "https://creativecommons.org/licenses/by/4.0/"
SPRING_ID = 593048
LLAMA_ID = 253777
MOVIES = (
    (10378, "films/bunny.mp4", (320, 180), BY_30, "Blender Foundation"),
    (9761, "open/elephants.mp4", (426, 240), "https://creativecommons.org/licenses/by/2.5/", "Blender Foundation and Netherlands Media Art Institute"),
    (45745, "open/sintel.mp4", (562, 240), BY_30, "Blender Foundation"),
    (133701, "open/tears.mp4", (576, 240), BY_30, "Blender Foundation"),
)
SHORTS = (
    (2, 253774, 2013, "Gran Dillama", "open/gran-dillama.mp4", "https://creativecommons.org/licenses/by-sa/3.0/"),
    (3, 406956, 2016, "Llamigos", "open/llamigos.mp4", BY_30),
)


def with_media(root, location):
    media = root / location
    return media.is_file() and media.stat().st_size > 0


def register(db, resolver, source, identity, metadata, *, local_id=None, episode=None):
    season, number = (episode["season"], episode["number"]) if episode else (-1, -1)
    target_id = save_target(db, identity, season, number, metadata, local_title_id=local_id,
                            local_episode_id=episode["id"] if episode else None)
    source_id = source_insert(db, target_id, source)
    try:
        checked = verify_source(source, resolver.media_root, resolver.origins)
    except ProbeError as error:
        checked = {"verification": error.state, "verification_error": str(error)}
    width, height = checked.get("dimensions") or (source["width"], source["height"])
    db.execute(
        "UPDATE media_sources SET verification=?,verification_error=?,verified_at=?,size_bytes=?,variants=?,audio_tracks=?,"
        "width=?,height=? WHERE id=?",
        (checked["verification"], checked.get("verification_error", ""), now_text(),
         checked.get("size_bytes"), json.dumps(checked.get("variants", [])),
         json.dumps(checked.get("manifest_audio") or source["audio_tracks"]), width, height, source_id),
    )


def starter_source(resolver, name, label, location, license_url, creator, *, dimensions=None, subtitles=(), audio=()):
    width, height = dimensions or (None, None)
    return source_configuration({
        "label": label, "location": location, "format": "hls" if location.endswith(".m3u8") else "mp4",
        "authorization": f"Creator's Creative Commons release of the complete film {name}.",
        "license_url": license_url, "attribution": f"{name} © {creator}. Nightframe playback encode.",
        "stream_allowed": True, "download_allowed": True, "offline_allowed": True,
        "subtitle_tracks": list(subtitles), "audio_tracks": list(audio), "width": width, "height": height,
    }, resolver.origins)


def installed(db, marker):
    return db.execute("SELECT 1 FROM settings WHERE name=?", (marker,)).fetchone() is not None


def seed_movies(db, resolver):
    root = resolver.media_root
    for (name, _, year, art, legacy, _), (provider_id, media, size, license_url, creator) in zip(DEMO_FILMS, MOVIES, strict=True):
        marker = f"media-starter:tmdb-movie-{provider_id}"
        row = db.execute("SELECT id FROM titles WHERE name=? AND year=? AND poster=? AND source=?",
                         (name, year, f"films/{art}.webp", legacy)).fetchone()
        if not row or installed(db, marker) or not with_media(root, media):
            continue
        title = titles(db, key=row["id"])[0]
        sources = [starter_source(resolver, name, "Full film · MP4", media, license_url, creator, dimensions=size)]
        master = "open/bunny-hls/master.m3u8"
        subtitle = "open/bunny-intro.en.vtt"
        if art == "bunny" and with_media(root, master):
            tracks = [{"language": "en", "url": subtitle}] if with_media(root, subtitle) else []
            sources.append(starter_source(resolver, name, "Full film · Adaptive HLS", master, license_url, creator, subtitles=tracks))
        for source in sources:
            register(db, resolver, source, f"local-{row['id']}", snapshot(title), local_id=row["id"])
            register(db, resolver, source, f"tmdb-movie-{provider_id}", snapshot(title))
        db.execute("INSERT INTO settings VALUES (?)", (marker,))


def seed_shorts(db, resolver):
    marker = "media-starter:caminandes"
    root, poster = resolver.media_root, "open/caminandes.png"
    if installed(db, marker) or not with_media(root, poster) or not all(with_media(root, item[4]) for item in SHORTS):
        return
    category = db.execute("SELECT id FROM categories WHERE name='Cartoons' AND episodic=1").fetchone()
    if not category or db.execute("SELECT 1 FROM titles WHERE casefold(name)='caminandes'").fetchone():
        return
    genres = [row[0] for row in db.execute("SELECT id FROM genres WHERE name IN ('Adventure','Comedy')")]
    descriptions = {
        2: "A guanaco in Patagonia takes on an electric fence to reach the greener grass on the other side.",
        3: "Koro the guanaco and a hungry penguin compete for the last berry during a Patagonian winter.",
    }
    local_id = save_title(db, {
        "name": "Caminandes", "year": 2013, "rating": 0, "category_id": category[0], "poster": poster, "source": "",
        "description": "Blender Studio’s animated shorts follow Koro, a guanaco getting into trouble in Patagonia.",
        "genre_ids": genres,
        "episodes": [{"season": 1, "number": number, "name": name, "source": location}
                     for number, _, _, name, location, _ in SHORTS],
    })
    title = titles(db, key=local_id)[0]
    for number, provider_id, year, name, location, license_url in SHORTS:
        episode = next(item for item in title["episodes"] if item["number"] == number)
        full_name = f"Caminandes: {name}"
        source = starter_source(resolver, full_name, "Full short · MP4", location, license_url, "Blender Institute", dimensions=(640, 360))
        register(db, resolver, source, f"local-{local_id}", snapshot(title, episode), local_id=local_id, episode=episode)
        metadata = dict(snapshot(title), name=full_name, description=descriptions[number], year=year, category="Movies")
        register(db, resolver, source, f"tmdb-movie-{provider_id}", metadata)
    db.execute("INSERT INTO settings VALUES (?)", (marker,))


def seed_open_media(database, resolver):
    with closing(connect(database)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        seed_movies(db, resolver)
        seed_shorts(db, resolver)
        seed_expansion(db, resolver)


def seed_expansion(db, resolver):
    root = resolver.media_root
    if not installed(db, "media-starter:spring") and with_media(root, "open/spring.mp4") and with_media(root, "open/spring.png"):
        category = db.execute("SELECT id FROM categories WHERE name='Movies' AND episodic=0").fetchone()
        if category and not db.execute("SELECT 1 FROM titles WHERE casefold(name)='spring' AND year=2019").fetchone():
            genres = [row[0] for row in db.execute("SELECT id FROM genres WHERE name IN ('Adventure','Fantasy')")]
            local = save_title(db, {"name": "Spring", "year": 2019, "rating": 0, "category_id": category[0],
                                    "description": "A shepherd girl and her dog face ancient spirits to bring spring back to their valley.",
                                    "poster": "open/spring.png", "source": "open/spring.mp4", "genre_ids": genres, "episodes": []})
            meta = snapshot(titles(db, key=local)[0])
            source = starter_source(resolver, "Spring", "Full film · MP4", "open/spring.mp4", BY_40, "Blender Foundation",
                                    audio=({"language": "zxx", "name": "No dialogue"},))
            register(db, resolver, source, f"local-{local}", meta, local_id=local)
            register(db, resolver, source, f"tmdb-movie-{SPRING_ID}", meta)
            db.execute("INSERT INTO settings VALUES ('media-starter:spring')")
    if installed(db, "media-starter:llama-drama") or not with_media(root, "open/llama.mp4"):
        return
    row = db.execute("SELECT id FROM titles WHERE name='Caminandes' AND poster='open/caminandes.png' AND year=2013").fetchone()
    if not row or not installed(db, "media-starter:caminandes"):
        return
    local = row["id"]
    if db.execute("SELECT 1 FROM episodes WHERE title_id=? AND season=1 AND number=1", (local,)).fetchone():
        return
    db.execute("INSERT INTO episodes(title_id,season,number,name,source) VALUES (?,1,1,'Llama Drama','open/llama.mp4')", (local,))
    title = titles(db, key=local)[0]
    episode = next(item for item in title["episodes"] if (item["season"], item["number"]) == (1, 1))
    meta = dict(snapshot(title, episode), still_url="/media/open/llama.png")
    name = "Caminandes: Llama Drama"
    source = starter_source(resolver, name, "Full short · MP4", "open/llama.mp4", BY_30, "Pablo Vázquez, Beorn Leonard and Francesco Siddi",
                            audio=({"language": "zxx", "name": "No dialogue"},))
    register(db, resolver, source, f"local-{local}", meta, local_id=local, episode=episode)
    register(db, resolver, source, f"tmdb-movie-{LLAMA_ID}",
             dict(meta, name=name, poster_url=meta["still_url"], category="Movies",
                  description="Koro has to contend with a surprisingly busy road in Patagonia."))
    db.execute("INSERT INTO settings VALUES ('media-starter:llama-drama')")
