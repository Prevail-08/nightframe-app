"""Install optional, rights-cleared renditions from the original open-film publishers."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from .demo import MEDIA_HOST
from .media_sources import registered, source_configuration, source_insert
from .media_starters import LLAMA_ID, SPRING_ID, with_media
from .storage import connect

BLENDER_RENDITIONS = {
    10378: (("bf1f3fb5-b119-4f9f-9930-8e20e892b898", (360, 480, 720)),
            ("6402b77c-b61f-4a06-96ca-c8420a2becf4", (1080,))),
    9761: (("cccc3e60-0291-4ecc-aa56-39b2e2c7d0d5", (360, 480, 720)),),
    45745: (("0eb052d0-fd51-43e6-aa33-ecdbf77a5d40", (360, 480, 720, 818)),),
    133701: (("8533ea43-4271-4a57-9694-e9d0b35e1aa1", (360, 480, 720, 800)),),
    406956: (("23f3ef79-15dc-44c5-aa45-cf92e78a4509", (480, 720, 1080)),),
    SPRING_ID: (("3d95fb3d-c866-42c8-9db1-fe82f48ccb95", (360, 480, 720, 804)),),
}

COMMONS_RENDITIONS = {
    253774: ("8/8b", "Caminandes,_Gran_Dillama_-_Blender_Foundation.webm", (480, 1080)),
    LLAMA_ID: ("d/d0", "Caminandes-_Llama_Drama_-_Short_Movie.ogv", (480, 1080)),
}

# Optional media outside the application archive. The filename identifies the reviewed release.
LOCAL_RENDITIONS = {
    253774: ("hd/gran-1080.webm",),
    LLAMA_ID: ("hd/llama-1080.webm",),
    406956: ("hd/llamigos-720.mp4", "hd/llamigos-hls/master.m3u8"),
}
BASE_FILES = {
    10378: "films/bunny.mp4", 9761: "open/elephants.mp4", 45745: "open/sintel.mp4",
    133701: "open/tears.mp4", 253774: "open/gran-dillama.mp4", 406956: "open/llamigos.mp4",
    SPRING_ID: "open/spring.mp4", LLAMA_ID: "open/llama.mp4",
}


def assets(media_root, local_only):
    for key, locations in LOCAL_RENDITIONS.items():
        for location in locations:
            if with_media(media_root, location):
                yield key, location
    if local_only:
        return
    for key, bundles in BLENDER_RENDITIONS.items():
        for video, heights in bundles:
            for height in heights:
                yield key, f"{MEDIA_HOST}{video}-{height}.mp4"
    for key, (directory, name, heights) in COMMONS_RENDITIONS.items():
        for height in heights:
            yield key, f"https://upload.wikimedia.org/wikipedia/commons/transcoded/{directory}/{name}/{name}.{height}p.vp9.webm"


def candidate(resolver, parent, key, location):
    remote = "://" in location
    fmt = {".mp4": "mp4", ".webm": "webm", ".m3u8": "hls"}[Path(location).suffix]
    audio = [{"language": "en", "name": "English"}] if key in (9761, 45745, 133701) else [
        {"language": "zxx", "name": "No dialogue"},
    ]
    return source_configuration({
        "label": "Open film rendition", "location": location, "format": fmt, "stream_allowed": True,
        "download_allowed": fmt != "hls", "offline_allowed": fmt != "hls",
        "download_delivery": "cors" if remote else "local",
        "authorization": parent["authorization"], "license_url": parent["license_url"], "attribution": parent["attribution"],
        "audio_tracks": audio,
        "subtitle_tracks": [{"language": "en", "url": "open/bunny-intro.en.vtt"}]
        if key == 10378 and with_media(resolver.media_root, "open/bunny-intro.en.vtt") else [],
    }, resolver.origins)


def inspect_asset(resolver, request):
    key, source, targets = request
    result = resolver.inspect(source)
    if result["verification"] != "verified":
        return None, f'{key} {source["location"]}: {result.get("verification_error") or result["verification"]}'
    dims = result.get("dimensions")
    if source["format"] == "hls":
        source["label"] = "Adaptive HLS · " + " / ".join(str(row["height"]) + "p" for row in result["variants"])
    elif dims:
        source["width"], source["height"] = dims
        suffix = " · 60 fps remaster" if "6402b77c-b61f-4a06-96ca-c8420a2becf4" in source["location"] else ""
        source["label"] = f'{dims[1]}p · {source["format"].upper()} · {"CDN" if source["download_delivery"] == "cors" else "Local"}{suffix}'
    else:
        return None, f'{key} {source["location"]}: coded dimensions could not be verified'
    return (key, source, targets, result), None


def install_open_hd(database, resolver, *, local_only=False):
    count = 0
    with closing(connect(database)) as db:
        requests = []
        for key, location in assets(resolver.media_root, local_only):
            parents = [row for row in registered(db, f"tmdb-movie-{key}") if row["location"] == BASE_FILES[key]]
            if not parents:
                continue
            local = db.execute(
                "SELECT s.target_id FROM media_sources s JOIN media_targets t ON t.id=s.target_id "
                "WHERE t.local_title_id IS NOT NULL AND s.location=?", (BASE_FILES[key],),
            )
            targets = {parents[0]["target_id"], *(row[0] for row in local)}
            requests.append((key, candidate(resolver, parents[0], key, location), targets))

        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(lambda request: inspect_asset(resolver, request), requests))
        with db:
            for prepared, problem in outcomes:
                if problem:
                    print(problem)
                    continue
                key, source, targets, result = prepared
                for target in targets:
                    existing = db.execute("SELECT id, revision, authorization FROM media_sources WHERE target_id=? AND location=?",
                                          (target, source["location"])).fetchone()
                    if existing is None:
                        ident = source_insert(db, target, source)
                        resolver.apply_verification(db, registered(db, source_id=ident)[0], result)
                        count += 1
                    elif existing["revision"] == 0 and existing["authorization"] == source["authorization"]:
                        resolver.apply_verification(db, registered(db, source_id=existing["id"])[0], result)
                print(f'{key}: {source["label"]} ({result.get("size_bytes") or "segmented"}'
                      f'{"" if not result.get("size_bytes") else " bytes"})')
    print(f"{count} verified source mappings added.")
