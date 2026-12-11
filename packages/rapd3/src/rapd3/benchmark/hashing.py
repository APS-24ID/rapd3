"""sha256 of every file of a dataset, timed (decision 33)."""

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path

CHUNK = 8 * 1024 * 1024


@dataclass(frozen=True)
class HashResult:
    seconds: float
    bytes: int
    digests: dict[str, str]

    @property
    def mb_per_s(self) -> float:
        return self.bytes / 1e6 / self.seconds if self.seconds else 0.0


def hash_files(files: list[Path] | tuple[Path, ...]) -> HashResult:
    start = time.perf_counter()
    digests = {}
    total = 0
    for path in files:
        h = hashlib.sha256()
        with path.open("rb") as f:
            while chunk := f.read(CHUNK):
                h.update(chunk)
                total += len(chunk)
        digests[path.name] = h.hexdigest()
    return HashResult(time.perf_counter() - start, total, digests)
