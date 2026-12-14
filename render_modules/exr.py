"""Structural validation for Blender's single-part scanline OpenEXR output."""
from io import BytesIO
import struct
import zlib


MAGIC = b"v/1\x01"
ROWS_PER_BLOCK = (1, 1, 1, 16, 32, 16, 32, 32, 32, 256, 256, 32)
MAX_HEADER = 1024 * 1024


def read_name(stream):
    name = bytearray()
    while len(name) < 256:
        byte = stream.read(1)
        if byte == b"\0":
            return bytes(name)
        if not byte:
            break
        name.extend(byte)
    raise ValueError("Invalid OpenEXR attribute name")


def read_header(stream):
    fields = {b"channels": b"chlist", b"compression": b"compression", b"dataWindow": b"box2i",
              b"displayWindow": b"box2i", b"lineOrder": b"lineOrder", b"pixelAspectRatio": b"float",
              b"screenWindowCenter": b"v2f", b"screenWindowWidth": b"float"}
    attributes = {}
    while stream.tell() < MAX_HEADER:
        name = read_name(stream)
        if not name:
            return attributes
        kind = read_name(stream)
        size = struct.unpack("<I", stream.read(4))[0]
        if stream.tell() + size > MAX_HEADER:
            break
        if name in fields:
            if kind != fields[name] or name in attributes:
                break
            attributes[name] = stream.read(size)
        else:
            stream.seek(size, 1)
    raise ValueError("Invalid OpenEXR header")


def channel_layout(encoded):
    stream = BytesIO(encoded)
    channels = {}
    while name := read_name(stream):
        pixel_type, linear, x_sampling, y_sampling = struct.unpack("<iB3xii", stream.read(16))
        if name in channels or pixel_type not in (0, 1, 2) or linear > 1 or min(x_sampling, y_sampling) < 1:
            return False
        channels[name] = (2 if pixel_type == 1 else 4, x_sampling, y_sampling)
    return list(channels.values()) if not stream.read(1) else []


def valid_zip_block(stream, length, expected):
    # OpenEXR stores raw data if compression would not make a block smaller.
    if length >= expected:
        return length == expected
    decoder = zlib.decompressobj()
    remaining = expected
    while length:
        data = stream.read(min(length, 65536))
        if not data:
            return False
        length -= len(data)
        while data:
            try:
                remaining -= len(decoder.decompress(data, min(65536, remaining + 1)))
            except zlib.error:
                return False
            if remaining < 0 or decoder.unused_data:
                return False
            data = decoder.unconsumed_tail
    return decoder.eof and remaining == 0


def valid_scanline_exr(path):
    try:
        with path.open("rb") as stream:
            if stream.read(4) != MAGIC:
                return False
            version = struct.unpack("<I", stream.read(4))[0]
            if (version & ~0x400) != 2:
                return False
            header = read_header(stream)
            channels = channel_layout(header[b"channels"])
            if (len(header) != 8 or not channels
                    or len(header[b"pixelAspectRatio"]) != 4 or len(header[b"screenWindowCenter"]) != 8
                    or len(header[b"screenWindowWidth"]) != 4 or header[b"lineOrder"] not in (b"\0", b"\x01", b"\x02")):
                return False
            x0, y0, x1, y1 = struct.unpack("<4i", header[b"dataWindow"])
            dx0, dy0, dx1, dy1 = struct.unpack("<4i", header[b"displayWindow"])
            if x1 < x0 or y1 < y0 or dx1 < dx0 or dy1 < dy0:
                return False
            compression = struct.unpack("B", header[b"compression"])[0]
            rows = ROWS_PER_BLOCK[compression]
            count = (y1 - y0 + rows) // rows
            minimum = stream.tell() + count * 8
            size = path.stat().st_size
            if count > 1_000_000 or minimum + count * 9 > size:
                return False
            offsets = [entry[0] for entry in struct.iter_unpack("<Q", stream.read(count * 8))]
            if len(offsets) != count:
                return False
            spans = []
            decoded = 0
            for block, offset in enumerate(offsets):
                if offset < minimum or offset + 8 > size:
                    return False
                stream.seek(offset)
                y, length = struct.unpack("<iI", stream.read(8))
                end = offset + 8 + length
                if y != y0 + block * rows or not length or end > size:
                    return False
                if compression in (0, 2, 3):
                    last = min(y1, y + rows - 1)
                    expected = sum(width * (x1 // xs - (x0 - 1) // xs) * (last // ys - (y - 1) // ys)
                                   for width, xs, ys in channels)
                    decoded += expected
                    if decoded > 2 * 1024**3:
                        return False
                    if compression == 0:
                        if length != expected:
                            return False
                    elif not valid_zip_block(stream, length, expected):
                        return False
                spans.append((offset, end))
            spans.sort()
            return all(first[1] <= second[0] for first, second in zip(spans, spans[1:]))
    except (ValueError, KeyError, IndexError, zlib.error, struct.error):
        return False
