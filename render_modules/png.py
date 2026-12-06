"""Verify the structure and checksums of a rendered PNG without loading it into memory."""

import struct
import zlib


SIGNATURE = b"\x89PNG\r\n\x1a\n"
DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
ADAM7 = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
         (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))


def pixel_bytes(width, height, bits, interlace):
    total = 0
    for x, y, dx, dy in ADAM7 if interlace else ((0, 0, 1, 1),):
        if width > x and height > y:
            columns = (width - x + dx - 1) // dx
            rows = (height - y + dy - 1) // dy
            total += ((columns * bits + 7) // 8 + 1) * rows
    return total


def valid_png(path):
    with path.open("rb") as stream:
        if stream.read(8) != SIGNATURE:
            return False
        if stream.read(8) != b"\0\0\0\rIHDR":
            return False
        header = stream.read(13)
        if len(header) != 13 or stream.read(4) != struct.pack(">I", zlib.crc32(b"IHDR" + header)):
            return False
        width, height, depth, color, compression, filtering, interlace = struct.unpack(">IIBBBBB", header)
        if (not 0 < width < 2**31 or not 0 < height < 2**31 or depth not in DEPTHS.get(color, ())
                or compression != 0 or filtering != 0 or interlace not in (0, 1)):
            return False
        pixels = zlib.decompressobj()
        remaining_pixels = pixel_bytes(width, height, CHANNELS[color] * depth, interlace)
        while chunk := stream.read(8):
            if len(chunk) != 8:
                return False
            length, kind = struct.unpack(">I4s", chunk)
            if length >= 2**31 or kind == b"IHDR":
                return False
            crc = zlib.crc32(kind)
            remaining = length
            while remaining:
                block = stream.read(min(remaining, 65536))
                if not block:
                    return False
                crc = zlib.crc32(block, crc)
                remaining -= len(block)
                if kind == b"IDAT":
                    while block:
                        try:
                            decoded = pixels.decompress(block, min(65536, remaining_pixels + 1))
                        except zlib.error:
                            return False
                        remaining_pixels -= len(decoded)
                        if remaining_pixels < 0 or pixels.unused_data:
                            return False
                        block = pixels.unconsumed_tail
            if stream.read(4) != struct.pack(">I", crc):
                return False
            if kind == b"IEND":
                return length == 0 and pixels.eof and remaining_pixels == 0 and not stream.read(1)
        return False
