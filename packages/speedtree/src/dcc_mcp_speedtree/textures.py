"""Small procedural textures for stylized trees, written as PNG without dependencies."""

from __future__ import annotations

import math
import random
import struct
import zlib
from pathlib import Path

KINDS = ("streaks", "gradient")
MAX_SIZE = 2048


def _color(name, value):
    if (
        not isinstance(value, list)
        or len(value) != 3
        or any(type(c) not in (int, float) or not 0 <= c <= 1 for c in value)
    ):
        raise ValueError(f"{name} must be three numbers between 0 and 1")
    return tuple(float(c) for c in value)


def _png(path, width, height, rows):
    def chunk(kind, data):
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    payload = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"".join(b"\0" + row for row in rows), 6))
        + chunk(b"IEND", b"")
    )
    with Path(path).open("xb") as stream:
        stream.write(payload)


def _mix(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def _bytes(color):
    return bytes(max(0, min(255, round(c * 255))) for c in color)


def _streaks(width, height, base, dark, light, seed, density, waviness):
    """Painted bark: flowing vertical strokes in three flat tones, tiling both ways."""
    rng = random.Random(seed)
    waves = [(rng.randint(1, 3), rng.uniform(0, math.tau), rng.uniform(0.4, 1.0)) for _ in range(3)]
    bands = [
        (rng.randint(density, density * 3), rng.randint(0, 2), rng.uniform(0, math.tau))
        for _ in range(5)
    ]
    tones = [_bytes(dark), _bytes(base), _bytes(light)]
    rows = []
    for y in range(height):
        v = y / height
        shift = sum(a * math.sin(math.tau * f * v + p) for f, p, a in waves) * waviness
        row = bytearray()
        for x in range(width):
            u = x / width + shift
            n = sum(math.sin(math.tau * (fu * u + fv * v) + p) for fu, fv, p in bands) / len(bands)
            row += tones[0 if n < -0.22 else 2 if n > 0.34 else 1]
        rows.append(bytes(row))
    return rows


def _gradient(width, height, base, tip, vein, vein_width):
    """A leaf blade: one colour at the stem running to another at the tip, with a midrib.

    Image row 0 is the tip, matching the V axis of a mesh that grows along +Y.
    """
    rows = []
    for y in range(height):
        t = 1 - y / max(height - 1, 1)
        body = _mix(base, tip, t**0.8)
        row = bytearray()
        for x in range(width):
            distance = abs(x / max(width - 1, 1) - 0.5)
            ridge = max(0.0, 1 - distance / vein_width) if vein_width > 0 else 0.0
            row += _bytes(_mix(body, vein, ridge * 0.85))
        rows.append(bytes(row))
    return rows


def create_texture(
    output_path,
    kind,
    base,
    accent=None,
    highlight=None,
    width=256,
    height=512,
    seed=1,
    density=4,
    waviness=0.04,
    vein_width=0.03,
):
    """Write a new PNG.

    ``streaks`` paints bark from ``base`` with darker ``accent`` and lighter
    ``highlight`` strokes. ``gradient`` paints a leaf from ``base`` (stem) to
    ``accent`` (tip) with a ``highlight`` midrib.
    """
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {list(KINDS)}")
    output = Path(output_path).expanduser().resolve()
    if output.suffix.lower() != ".png":
        raise ValueError("The texture path must end in .png")
    for name, value in (("width", width), ("height", height)):
        if type(value) is not int or not 8 <= value <= MAX_SIZE:
            raise ValueError(f"{name} must be an integer between 8 and {MAX_SIZE}")
    if type(seed) is not int or type(density) is not int or not 1 <= density <= 32:
        raise ValueError("seed must be an integer and density an integer between 1 and 32")
    for name, value, high in (("waviness", waviness, 0.5), ("vein_width", vein_width, 0.5)):
        if type(value) not in (int, float) or not 0 <= value <= high:
            raise ValueError(f"{name} must be between 0 and {high}")
    base = _color("base", base)
    if kind == "streaks":
        dark = _color("accent", accent) if accent is not None else _mix(base, (0, 0, 0), 0.35)
        light = (
            _color("highlight", highlight) if highlight is not None else _mix(base, (1, 1, 1), 0.2)
        )
        rows = _streaks(width, height, base, dark, light, seed, density, waviness)
    else:
        tip = _color("accent", accent) if accent is not None else _mix(base, (1, 1, 1), 0.3)
        vein = _color("highlight", highlight) if highlight is not None else tip
        rows = _gradient(width, height, base, tip, vein, vein_width)
    _png(output, width, height, rows)
    return {"path": str(output), "kind": kind, "width": width, "height": height}
