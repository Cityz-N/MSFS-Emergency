"""The companion's icon: the panel's six-armed star, white on red.   python tools/make_icon.py"""
import math
import struct
import zlib
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "companion" / "web"


def star(x, y):
    """Six arms around (32, 32), 64 units wide."""
    for a in (0, 60, 120):
        s, c = math.sin(math.radians(a)), math.cos(math.radians(a))
        along, across = (x - 32) * s - (y - 32) * c, (x - 32) * c + (y - 32) * s
        if abs(along) <= 20.5 and abs(across) <= 5.6:
            return True
    return False


def inside(x, y, r=15):
    cx, cy = min(max(x, r), 64 - r), min(max(y, r), 64 - r)
    return math.hypot(x - cx, y - cy) <= r


def render(size):
    ss = 4 if size < 100 else 3
    top, bottom, rows = (255, 94, 84), (196, 22, 40), []
    for py in range(size):
        row = bytearray([0])
        for px in range(size):
            c = [0.0] * 4
            for sy in range(ss):
                for sx in range(ss):
                    x, y = (px + (sx + .5) / ss) * 64 / size, (py + (sy + .5) / ss) * 64 / size
                    if inside(x, y):
                        t = y / 64
                        col = (255, 255, 255) if star(x, y) else [top[i] + (bottom[i] - top[i]) * t for i in range(3)]
                        for i in range(3):
                            c[i] += col[i]
                        c[3] += 1
            row += bytes([int(c[i] / c[3]) for i in range(3)] + [int(255 * c[3] / ss / ss)]) if c[3] else bytes(4)
        rows.append(bytes(row))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b"")


WEB.mkdir(exist_ok=True)
sizes = (16, 20, 24, 32, 48, 64, 256)
png = [render(s) for s in sizes]
head, at = struct.pack("<HHH", 0, 1, len(png)), 6 + 16 * len(png)
for s, p in zip(sizes, png):
    head += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(p), at)
    at += len(p)
(WEB / "app.ico").write_bytes(head + b"".join(png))
(WEB / "app.png").write_bytes(png[-1])
print("icon written to", WEB)
