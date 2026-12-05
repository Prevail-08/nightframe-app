"""Read coded dimensions and duration from bounded progressive-container headers."""

import math
import struct


def mp4_boxes(data, start, end):
    while start + 8 <= end:
        size = int.from_bytes(data[start:start + 4], "big")
        kind = data[start + 4:start + 8]
        head = 8
        if size == 1 and start + 16 <= end:
            size, head = int.from_bytes(data[start + 8:start + 16], "big"), 16
        if size == 0:
            size = end - start
        if size < head:
            return
        yield kind, start + head, min(end, start + size)
        start += size


def mp4_dimensions(data):
    def lookup(start, end, kind):
        return next(((left, right) for box, left, right in mp4_boxes(data, start, end) if box == kind), (0, 0))

    start, end = lookup(0, len(data), b"moov")
    for box, left, right in mp4_boxes(data, start, end):
        if box != b"trak":
            continue
        mdia = lookup(left, right, b"mdia")
        handler, handler_end = lookup(*mdia, b"hdlr")
        if handler + 12 > handler_end or data[handler + 8:handler + 12] != b"vide":
            continue
        minf = lookup(*mdia, b"minf")
        stbl = lookup(*minf, b"stbl")
        start, end = lookup(*stbl, b"stsd")
        for _, entry, entry_end in mp4_boxes(data, start + 8, end):
            if entry + 28 <= entry_end:
                w = int.from_bytes(data[entry + 24:entry + 26], "big")
                h = int.from_bytes(data[entry + 26:entry + 28], "big")
                if 0 < w <= 8192 and 0 < h <= 8192:
                    return w, h
    return None


def ebml_number(data, position, end, keep_marker=False):
    if position >= end or not (first := data[position]):
        return None, position
    width = 9 - first.bit_length()
    after = position + width
    if after > end:
        return None, position
    value = int.from_bytes(data[position:after], "big")
    return (value if keep_marker else value ^ (1 << (7 * width))), after


def ebml_elements(data, start, end):
    while start < end:
        kind, mark = ebml_number(data, start, end, keep_marker=True)
        size, left = ebml_number(data, mark, end)
        if kind is None or size is None:
            return
        right = min(end, left + size)
        yield kind, left, right
        start = right


def ebml_blocks(data, start, end, kind):
    return [(left, right) for tag, left, right in ebml_elements(data, start, end) if tag == kind]


def webm_duration(data):
    for segment in ebml_blocks(data, 0, len(data), 0x18538067):
        for info in ebml_blocks(data, *segment, 0x1549A966):
            duration = None
            scale = 1_000_000
            for tag, left, right in ebml_elements(data, *info):
                size = right - left
                if tag == 0x2AD7B1 and 1 <= size <= 8:
                    scale = int.from_bytes(data[left:right], "big")
                if tag == 0x4489 and size in (4, 8):
                    duration = struct.unpack_from(">f" if size == 4 else ">d", data, left)[0]
            if duration is not None and math.isfinite(duration) and duration > 0 and scale > 0:
                return duration * scale / 1_000_000_000
    return None


def mp4_duration(data):
    for box, start, end in mp4_boxes(data, 0, len(data)):
        if box != b"moov":
            continue
        for inner, left, right in mp4_boxes(data, start, end):
            if inner != b"mvhd" or left >= right:
                continue
            version = data[left]
            if version not in (0, 1):
                continue
            scale_start, duration_width = (left + 12, 4) if version == 0 else (left + 20, 8)
            duration_start = scale_start + 4
            duration_end = duration_start + duration_width
            if duration_end > right:
                continue
            scale = int.from_bytes(data[scale_start:duration_start], "big")
            duration = int.from_bytes(data[duration_start:duration_end], "big")
            if scale and 0 < duration < (1 << (8 * duration_width)) - 1:
                return duration / scale
    return None


def webm_dimensions(data):
    def blocks(left, right, kind):
        return ebml_blocks(data, left, right, kind)

    for segment in blocks(0, len(data), 0x18538067):
        for tracks in blocks(*segment, 0x1654AE6B):
            for track in blocks(*tracks, 0xAE):
                for video in blocks(*track, 0xE0):
                    dimensions = {tag: int.from_bytes(data[left:right], "big") for tag, left, right in ebml_elements(data, *video)
                                  if tag in (0xB0, 0xBA) and 0 < right - left <= 4}
                    w, h = dimensions.get(0xB0, 0), dimensions.get(0xBA, 0)
                    if 0 < w <= 8192 and 0 < h <= 8192:
                        return w, h
    return None


def mp4_next_box(data):
    # A large mdat usually precedes moov in archival MP4 downloads.
    cursor = 0
    while cursor + 8 <= len(data):
        size = int.from_bytes(data[cursor:cursor + 4], "big")
        minimum = 8
        if size == 1 and cursor + 16 <= len(data):
            size = int.from_bytes(data[cursor + 8:cursor + 16], "big")
            minimum = 16
        if size < minimum:
            return None
        cursor += size
    return cursor if cursor >= len(data) else None


def mp4_video_codec(data):
    def child(start, end, kind):
        return next(((left, right) for box, left, right in mp4_boxes(data, start, end) if box == kind), (0, 0))

    for kind, left, right in mp4_boxes(data, *child(0, len(data), b"moov")):
        if kind != b"trak":
            continue
        mdia = child(left, right, b"mdia")
        handler, end = child(*mdia, b"hdlr")
        if handler + 12 > end or data[handler + 8:handler + 12] != b"vide":
            continue
        stbl = child(*child(*mdia, b"minf"), b"stbl")
        start, end = child(*stbl, b"stsd")
        for code, _, _ in mp4_boxes(data, start + 8, end):
            return code.decode("ascii", errors="replace")
    return None


def webm_video_codec(data):
    for segment in ebml_blocks(data, 0, len(data), 0x18538067):
        for tracks in ebml_blocks(data, *segment, 0x1654AE6B):
            for track in ebml_blocks(data, *tracks, 0xAE):
                if ebml_blocks(data, *track, 0xE0):
                    for left, right in ebml_blocks(data, *track, 0x86):
                        if 0 < right - left <= 24:
                            return data[left:right].decode("ascii", errors="replace")
    return None
