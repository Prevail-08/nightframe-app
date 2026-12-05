"""Fetch and pin the two authorized files at build time for the temporary demo."""

import hashlib
import sys
from pathlib import Path
from time import monotonic, sleep
from urllib.request import Request, urlopen

ASSETS = (
    ("sita-feature.mp4", 223616052, "b145779633e3625b0ad31c7cdbd89fec5c25b982e4529961acfb93be452159cd",
     "https://dn800305.us.archive.org/0/items/Sita_Sings_the_Blues/Sita_Sings_the_Blues_small.mp4"),
    ("big-picture-547.mp4", 124069816, "562ef84fb5c4eff3842150c99ea03318a49b6eaacd8087bccc45ece51961922f",
     "https://dn600204.us.archive.org/0/items/gov.archives.arc.2569782/gov.archives.arc.2569782_512kb.mp4"),
)


def verified(path, size, checksum):
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as media:
        return hashlib.file_digest(media, "sha256").hexdigest() == checksum


def acquire(destination, size, checksum, url):
    if verified(destination, size, checksum):
        return
    partial = destination.with_suffix(".part")
    for attempt in range(4):
        start = partial.stat().st_size if partial.exists() else 0
        try:
            headers = {"User-Agent": "Nightframe-Portfolio-Release/1.0", "Range": f"bytes={start}-"}
            deadline = monotonic() + 420
            with urlopen(Request(url, headers=headers), timeout=25) as response:
                if (response.status == 206
                    and response.headers.get("Content-Range") == f"bytes {start}-{size-1}/{size}"):
                    mode = "ab"
                elif response.status == 200:
                    start, mode = 0, "wb"
                else:
                    raise OSError("Unexpected media range")
                with partial.open(mode) as target:
                    for chunk in iter(lambda: response.read1(1024 * 1024), b""):
                        start += len(chunk)
                        if monotonic() > deadline or start > size:
                            raise OSError("Archive transfer exceeded the size or time limit")
                        target.write(chunk)
        except OSError:
            pass
        if verified(partial, size, checksum):
            partial.replace(destination)
            return
        if partial.exists() and partial.stat().st_size >= size:
            partial.unlink()
        if attempt < 3:
            sleep(2 ** attempt)
    raise SystemExit(f"Unable to download and verify {destination.name} from its authorized archive.")


if __name__ == "__main__":
    target = Path(sys.argv[1])
    target.mkdir(parents=True, exist_ok=True)
    for name, size, checksum, url in ASSETS:
        acquire(target / name, size, checksum, url)
        print(f"Verified {name}")
