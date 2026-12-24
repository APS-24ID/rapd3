"""The picture of a crystal, as a sender sends it and the hub takes it (ADR 0024).

A sender reads the file and puts its bytes in a `signal.picture`; the hub looks at
them again before it keeps them. Neither trusts the file's name for what it is.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import math
from dataclasses import dataclass

SIGNAL_TYPE = "signal.picture"
MOST_BYTES = 2_000_000  # the beamline's are some 20 to 50 KB
MOST_PIXELS = 10_000  # along either side

# Numbers a picture may come with: how many each holds
NUMBERS = {
    "omega": 1,  # degrees
    "kappa": 1,
    "phi": 1,
    "zoom": 1,
    "um_per_px": 2,  # across, down
    "beam_px": 2,  # from the top left, in the file's own pixels
    "sample_um": 3,  # where the sample stood: x, y, z
}
WORDS = ("beamline", "action", "kind", "session_id", "sample_id", "series_unique_id", "name")
MOST_LETTERS = 300


class NotAPicture(ValueError):
    """What was given is not a picture rapd3 takes, and why."""


@dataclass(frozen=True)
class Looked:
    media_type: str
    width: int
    height: int


def look(data: bytes) -> Looked:
    """What picture these bytes are: a whole JPEG or PNG, by its own headers."""
    if len(data) > MOST_BYTES:
        raise NotAPicture(f"larger than {MOST_BYTES:,} bytes")
    if data.startswith(b"\xff\xd8\xff"):
        found = Looked("image/jpeg", *_jpeg_size(data))
        whole = b"\xff\xd9" in data[-64:]
    elif data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR" and len(data) > 24:
        size = int.from_bytes(data[16:20]), int.from_bytes(data[20:24])
        found = Looked("image/png", *size)
        whole = b"IEND" in data[-64:]
    else:
        raise NotAPicture("neither a JPEG nor a PNG" if data else "empty")
    if not whole:
        raise NotAPicture("cut short")
    if not (0 < found.width <= MOST_PIXELS and 0 < found.height <= MOST_PIXELS):
        raise NotAPicture(f"{found.width} by {found.height} pixels")
    return found


def _jpeg_size(data: bytes) -> tuple[int, int]:
    """Width and height from a JPEG's frame header."""
    at = 2
    while at + 9 <= len(data) and data[at] == 0xFF:
        marker = data[at + 1]
        if marker == 0xFF:  # padding
            at += 1
            continue
        # A start of frame; C4, C8 and CC in the same range are not
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(data[at + 7 : at + 9]), int.from_bytes(data[at + 5 : at + 7])
        if marker == 0xDA:  # the image itself, with no frame before it
            break
        at += 2 + int.from_bytes(data[at + 2 : at + 4])
    raise NotAPicture("a JPEG with no size")


def carried(data: bytes) -> dict:
    """A picture's bytes as a message carries them."""
    return {"content": base64.b64encode(data).decode(), "sha256": hashlib.sha256(data).hexdigest()}


def content_of(body: dict) -> bytes:
    """The picture's bytes out of a message, whole."""
    text = body.get("content")
    if not isinstance(text, str) or not text:
        raise NotAPicture("no picture in it")
    if len(text) > MOST_BYTES * 4 // 3 + 4:
        raise NotAPicture(f"larger than {MOST_BYTES:,} bytes")
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise NotAPicture("its bytes cannot be read") from None
    if body.get("sha256") not in (None, hashlib.sha256(data).hexdigest()):
        raise NotAPicture("its bytes are not those that were sent")
    return data


def number(value) -> float | None:
    try:
        found = float(value)
    except (TypeError, ValueError):
        return None
    return found if math.isfinite(found) else None


def said_of(body: dict) -> dict:
    """What a signal says of its picture, each value of the kind it should be; one that
    is not is left out, since a picture without it is still worth having."""
    out: dict = {}
    for name in WORDS:
        value = body.get(name)
        if isinstance(value, str) and 0 < len(value) <= MOST_LETTERS:
            out[name] = value
    for name, n in NUMBERS.items():
        value = body.get(name)
        given = value if isinstance(value, list) else [value]
        numbers = [number(v) for v in given]
        if len(numbers) != n or None in numbers:
            continue
        if name == "um_per_px" and min(numbers) <= 0:
            continue
        out[name] = numbers if n > 1 else numbers[0]
    for name in ("mount_seq", "point"):
        value = number(body.get(name))
        if value is not None and value == int(value) and abs(value) < 2**53:
            out[name] = int(value)
    if isinstance(body.get("dark"), bool):
        out["dark"] = body["dark"]
    return out
