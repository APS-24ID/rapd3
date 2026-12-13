"""Record ids: MongoDB object ids, the same in every system that keeps them (ADR 0001).

Twelve bytes as 24 hex digits: the creation time in seconds, five random bytes
fixed for the process, and a counter. Made here so the core needs no MongoDB
client.
"""

import itertools
import os
import re
import threading
import time

_RANDOM = os.urandom(5)
_COUNTER = itertools.count(int.from_bytes(os.urandom(3), "big"))
_LOCK = threading.Lock()
PATTERN = re.compile(r"^[0-9a-f]{24}$")


def new_id() -> str:
    with _LOCK:
        count = next(_COUNTER) % 0x1000000
    return (int(time.time()).to_bytes(4, "big") + _RANDOM + count.to_bytes(3, "big")).hex()


def is_id(value: str) -> bool:
    return bool(PATTERN.match(value))
