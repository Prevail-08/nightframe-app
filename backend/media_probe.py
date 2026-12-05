"""Bounded checks for registered media. Public playback never fetches a remote source server-side."""

import http.client
import ipaddress
import re
import socket
import ssl
from pathlib import PurePosixPath
from time import monotonic
from urllib.parse import quote, urljoin, urlsplit

from .catalog import Invalid
from .external_players import NEXSTREAM_ORIGIN, NEXSTREAM_PATH, VIDY_ORIGIN, VIDY_PATH
from .media_dimensions import (
    mp4_dimensions,
    mp4_duration,
    mp4_next_box,
    mp4_video_codec,
    webm_dimensions,
    webm_duration,
    webm_video_codec,
)

DEFAULT_ORIGINS = frozenset({
    "https://video.blender.org", "https://download.blender.org", "https://upload.wikimedia.org",
    "https://dn800305.us.archive.org", "https://dn600204.us.archive.org", "https://dn800204.us.archive.org",
    "https://tile.loc.gov", "https://media.loc.gov",
    # Exact Internet Archive hosts for the reviewed release manifest.
    "https://dn600201.us.archive.org", "https://dn600202.us.archive.org", "https://dn600203.us.archive.org",
    "https://dn600206.us.archive.org", "https://dn600207.us.archive.org", "https://dn600308.us.archive.org",
    "https://dn601200.us.archive.org", "https://dn601203.us.archive.org", "https://dn800201.us.archive.org",
    "https://dn800300.us.archive.org", "https://dn800302.us.archive.org", "https://dn800303.us.archive.org",
    "https://dn800304.us.archive.org", "https://dn800306.us.archive.org", "https://dn801201.us.archive.org",
    "https://dn801208.us.archive.org", "https://ia600100.us.archive.org", "https://ia600105.us.archive.org",
    "https://ia600408.us.archive.org", "https://ia601001.us.archive.org", "https://ia601006.us.archive.org",
    "https://ia601504.us.archive.org",
})
EMBEDS = {"https://www.youtube-nocookie.com": r"/embed/[A-Za-z0-9_-]{11}",
          "https://player.vimeo.com": r"/video/[0-9]+", VIDY_ORIGIN: VIDY_PATH,
          NEXSTREAM_ORIGIN: NEXSTREAM_PATH}
SEGMENTS = {".ts", ".m4s", ".mp4", ".m4a", ".aac", ".vtt"}
MAX_MANIFEST = 256 * 1024


class ProbeError(Exception):
    def __init__(self, state, message):
        super().__init__(message)
        self.state = state


def url_parts(value):
    if not isinstance(value, str) or len(value) > 2048 or any(ord(c) <= 32 or ord(c) >= 127 for c in value):
        raise Invalid("Use a valid HTTPS source URL.")
    try:
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.port is not None
                or parsed.netloc != parsed.hostname or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", parsed.hostname)
                or parsed.query or parsed.fragment or "\\" in parsed.path or re.search(r"%(?!20|21|26|27|28|29|2c)", parsed.path, re.IGNORECASE)
                or any(piece in (".", "..") for piece in parsed.path.split("/"))):
            raise ValueError
    except ValueError:
        raise Invalid("Use a plain HTTPS URL without credentials, query parameters or fragments.") from None
    return parsed


def media_origins(config):
    origins = set(DEFAULT_ORIGINS)
    for value in config.split(","):
        if value.strip():
            parsed = url_parts(value.strip().rstrip("/"))
            if parsed.path:
                raise Invalid("Media origins must contain only a host, such as https://media.example.com.")
            origins.add(f"https://{parsed.netloc}")
    return frozenset(origins)


def validate_location(value, protocol, origins):
    if not isinstance(value, str) or not 0 < len(value) <= 2048:
        raise Invalid("Enter a media path or HTTPS source URL.")
    if "://" in value or protocol == "embed":
        parsed = url_parts(value)
        origin = f"https://{parsed.netloc}"
        if protocol == "embed":
            pattern = EMBEDS.get(origin)
            if not pattern or not re.fullmatch(pattern, parsed.path):
                raise Invalid("Use a canonical URL for a supported external player.")
        elif origin not in origins:
            raise Invalid("The source host must be in NIGHTFRAME_MEDIA_ORIGINS.")
    elif (not re.fullmatch(r"[a-zA-Z0-9_. /()-]+", value) or value.startswith("/")
          or any(piece in ("", ".", "..") for piece in value.split("/"))):
        raise Invalid("Use a relative path inside the media directory.")
    return value


def public_url(location):
    return location if "://" in location else "/media/" + quote(location, safe="/")


def public_ip(host):
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    except OSError:
        raise ProbeError("temporary", "The approved origin could not be resolved.") from None
    parsed = [ipaddress.ip_address(ip) for ip in addresses]
    if not parsed or any(not ip.is_global or ip.is_multicast or ip.is_reserved for ip in parsed):
        raise ProbeError("invalid", "The origin must resolve only to public IP addresses.")
    return min(addresses, key=lambda ip: (":" in ip, ip))


class PinnedConnection(http.client.HTTPSConnection):
    def __init__(self, hostname, address):
        super().__init__(hostname, port=443, timeout=4, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        raw = socket.create_connection((self.address, 443), timeout=self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except Exception:
            raw.close()
            raise


def fetch_prefix(location, limit, *, partial=False, require_cors=False, start=0, mime=None):
    parsed = url_parts(location)
    address = public_ip(parsed.hostname)
    connection = PinnedConnection(parsed.hostname, address)
    headers = {"Accept-Encoding": "identity", "User-Agent": "Nightframe-Media-Verification/1.0"}
    deadline = monotonic() + 8
    if partial:
        headers["Range"] = f"bytes={start}-{start + limit - 1}"
    if require_cors:
        headers["Origin"] = "https://nightframe.invalid"
    try:
        connection.request("GET", parsed.path or "/", headers=headers)
        response = connection.getresponse()
        if response.status in (404, 410):
            raise ProbeError("missing", "The media file was not found at the approved origin.")
        if response.status in (408, 429) or response.status >= 500:
            raise ProbeError("temporary", "The approved origin temporarily failed to respond.")
        if 300 <= response.status < 400:
            raise ProbeError("invalid", "Verification requires a direct media URL without redirects.")
        if response.status not in (200, 206) or (partial and response.status != 206):
            raise ProbeError("invalid", "The origin did not return the expected media or byte range.")
        if mime and response.getheader("Content-Type", "").partition(";")[0].strip().lower() not in mime:
            raise ProbeError("invalid", "The media host returned an unexpected content type.")
        if require_cors and response.getheader("Access-Control-Allow-Origin") != "*":
            raise ProbeError("restricted", "The CDN must allow credential-free cross-origin download access.")
        if partial:
            match = re.fullmatch(rf"bytes {start}-([0-9]+)/([0-9]+)", response.getheader("Content-Range", ""))
            if not match or not start <= int(match[1]) < min(start + limit, int(match[2])):
                raise ProbeError("invalid", "The origin did not provide a valid byte range.")
        cap = limit if partial else limit + 1
        body = bytearray()
        while len(body) < cap:
            if monotonic() >= deadline:
                raise ProbeError("temporary", "The origin exceeded the media verification time limit.")
            chunk = response.read1(min(16384, cap - len(body)))
            if not chunk:
                break
            body.extend(chunk)
        if partial and len(body) != int(match[1]) - start + 1:
            raise ProbeError("temporary", "The media origin interrupted the byte range.")
        if len(body) > limit:
            raise ProbeError("invalid", "The manifest exceeds the verification size limit.")
        return bytes(body), int(match[2]) if partial else None
    except (OSError, http.client.HTTPException):
        raise ProbeError("temporary", "The media origin could not be reached securely.") from None
    finally:
        connection.close()


def read_media(location, media_root, limit, *, partial=False):
    if "://" in location:
        return fetch_prefix(location, limit, partial=partial)
    path = (media_root / location).resolve()
    if not path.is_relative_to(media_root) or not path.is_file():
        raise ProbeError("missing", "The media file is missing from the configured directory.")
    size = path.stat().st_size
    if not partial and size > limit:
        raise ProbeError("invalid", "The manifest exceeds the verification size limit.")
    with path.open("rb") as handle:
        return handle.read(limit), size


def reference(location, value):
    folder = PurePosixPath(location).parent
    if not value or value.startswith("/") or ":" in value or "?" in value or "#" in value or "\\" in value:
        raise ProbeError("invalid", "HLS media must use relative references in the same package.")
    if any(piece in ("", ".", "..") for piece in value.split("/")) or not re.fullmatch(r"[A-Za-z0-9_./-]+", value):
        raise ProbeError("invalid", "An HLS reference escapes the verified package.")
    return urljoin(location, value) if "://" in location else str(folder / value)


def verify_hls(location, media_root):
    seen = set()
    renditions = []
    tracks = {"AUDIO": [], "SUBTITLES": []}

    def playlist(path, depth=0):
        if path in seen:
            return
        if depth > 2 or len(seen) >= 13:
            raise ProbeError("invalid", "The HLS package has too many nested manifests.")
        seen.add(path)
        raw, _ = read_media(path, media_root, MAX_MANIFEST)
        try:
            lines = [line.strip() for line in raw.decode("utf-8-sig").splitlines() if line.strip()]
        except UnicodeDecodeError:
            raise ProbeError("invalid", "The HLS manifest is not UTF-8 text.") from None
        if not lines or lines[0] != "#EXTM3U":
            raise ProbeError("invalid", "This file is not an HLS manifest.")
        streams = []
        files = []
        for index, line in enumerate(lines):
            if line.startswith(("#EXT-X-KEY:", "#EXT-X-SESSION-KEY:", "#EXT-X-DEFINE:", "#EXT-X-CONTENT-STEERING:")):
                raise ProbeError("invalid", "Only unencrypted, self-contained HLS packages are supported.")
            if line.startswith("#EXT-X-STREAM-INF:"):
                if index + 1 == len(lines) or lines[index + 1].startswith("#"):
                    raise ProbeError("invalid", "A rendition is missing its playlist.")
                dims = re.search(r"(?:^|,)RESOLUTION=([0-9]+)x([0-9]+)", line.partition(":")[2])
                rate = re.search(r"(?:^|,)BANDWIDTH=([0-9]+)", line.partition(":")[2])
                if dims:
                    renditions.append({"width": int(dims[1]), "height": int(dims[2]),
                                       "bandwidth": int(rate[1]) if rate else None})
            refs = [line] if not line.startswith("#") else re.findall(r'(?:[:,])(?:URI|SERVER-URI)="([^"]+)"', line)
            for value in refs:
                target = reference(path, value)
                suffix = PurePosixPath(value).suffix.lower()
                if suffix == ".m3u8":
                    streams.append(target)
                elif suffix in SEGMENTS:
                    files.append(target)
                else:
                    raise ProbeError("invalid", "The HLS package contains an unsupported resource type.")
            if line.startswith("#EXT-X-MEDIA:"):
                data = {
                    key: quoted or bare for key, quoted, bare in re.findall(r'([A-Z-]+)=(?:"([^"]*)"|([^,]+))', line.partition(":")[2])}
                if data.get("TYPE") in tracks:
                    tracks[data["TYPE"]].append({"name": data.get("NAME"), "language": data.get("LANGUAGE")})
        if not streams and (not files or "#EXT-X-ENDLIST" not in lines):
            raise ProbeError("invalid", "A finite, complete HLS media playlist is required.")
        for child in dict.fromkeys(streams):
            playlist(child, depth + 1)
        if files:
            for first in files[:2]:
                if not read_media(first, media_root, 32, partial=True)[0]:
                    raise ProbeError("missing", "An HLS segment is empty.")

    playlist(location)
    return renditions, tracks["AUDIO"], tracks["SUBTITLES"]


def verify_source(source, media_root, origins, *, detailed=False):
    location = validate_location(source["location"], source["protocol"], origins)
    if source["protocol"] == "embed":
        return {"verification": "attested", "verification_error": "Playback is controlled by the authorized embed host."}
    for track in source.get("subtitle_tracks", []):
        path = validate_location(track["url"], "progressive", origins)
        content, _ = read_media(path, media_root, 32, partial=True)
        if not content.removeprefix(b"\xef\xbb\xbf").startswith(b"WEBVTT"):
            raise ProbeError("invalid", "A configured subtitle file is not valid WebVTT.")
    if source["protocol"] == "hls":
        variants, audio, subtitles = verify_hls(location, media_root)
        return {"verification": "verified", "variants": variants, "manifest_audio": audio, "manifest_subtitles": subtitles}
    remote = "://" in location
    if detailed and remote:
        mimes = {"mp4": {"video/mp4", "application/mp4", "application/octet-stream"},
                 "webm": {"video/webm", "application/octet-stream"}}
        content, size = fetch_prefix(location, 128 * 1024, partial=True, mime=mimes[source["format"]])
        if size > len(content):
            fetch_prefix(location, 32, partial=True, start=size // 2)
    else:
        content, size = read_media(location, media_root, 128 * 1024, partial=True)
    valid = content.startswith(b"\x1a\x45\xdf\xa3") if source["format"] == "webm" else content[4:8] in (b"ftyp", b"moov", b"mdat")
    if not valid:
        raise ProbeError("invalid", "The file does not match its declared video format.")
    if source["format"] == "webm":
        dimensions, duration = webm_dimensions(content), webm_duration(content)
        codec = webm_video_codec(content) if detailed else None
    else:
        if detailed and not mp4_duration(content) and size > len(content):
            offset = mp4_next_box(content)
            if offset is None or offset >= size:
                offset = max(0, size - 512 * 1024)
            tail_length = min(size - offset, 512 * 1024)
            if remote:
                tail, _ = fetch_prefix(location, tail_length, partial=True, start=offset)
            else:
                with (media_root / location).open("rb") as handle:
                    handle.seek(offset)
                    tail = handle.read(tail_length)
            for match in re.finditer(b"moov", tail):
                begin = match.start() - 4
                if begin >= 0 and (duration := mp4_duration(tail[begin:])):
                    content = tail[begin:]
                    break
        dimensions, duration = mp4_dimensions(content), mp4_duration(content)
        codec = mp4_video_codec(content) if detailed else None
    if detailed and codec and codec not in {"avc1", "avc3", "vp08", "vp09", "av01", "V_VP8", "V_VP9", "V_AV1"}:
        raise ProbeError("invalid", "The encoded video codec is outside Nightframe's supported acquisition profile.")
    return {"verification": "verified", "size_bytes": size, "dimensions": dimensions, "duration": duration,
            "video_codec": codec}
