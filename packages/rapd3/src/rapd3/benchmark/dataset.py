"""The files that make up one NXmx dataset."""

import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import h5py

# A beamline may say a run is complete before the detector has closed its files,
# and over NFS a file another machine has written may not be seen here for a few
# seconds. So a worker waits this long for them before it gives up.
WAIT_S = 120.0
# A file counts as written once its size and time have held still this long.
SETTLE_S = 5.0
POLL_S = 2.0


@dataclass(frozen=True)
class Dataset:
    master: Path
    files: tuple[Path, ...]
    images: int | None

    @property
    def bytes(self) -> int:
        return sum(f.stat().st_size for f in self.files)


def read_dataset(master: Path) -> Dataset:
    """The master file and every file it links to, external or virtual."""
    master = master.resolve()
    linked: set[str] = set()
    images = None
    with h5py.File(master, "r", locking=False) as f:
        _walk(f, linked)
        data = f.get("/entry/data/data")
        if isinstance(data, h5py.Dataset) and data.ndim == 3:
            images = int(data.shape[0])
    files = [master]
    for name in sorted(linked):
        path = (master.parent / name).resolve()
        if path != master and path not in files:
            files.append(path)
    missing = [p for p in files if not p.exists()]
    if missing:
        raise FileNotFoundError(f"{master.name} links to missing files: {missing}")
    return Dataset(master=master, files=tuple(files), images=images)


def _walk(group: h5py.Group, linked: set[str]) -> None:
    for key in group:
        link = group.get(key, getlink=True)
        if isinstance(link, h5py.ExternalLink):
            linked.add(link.filename)
            continue
        if isinstance(link, h5py.SoftLink):
            continue
        try:
            obj = group[key]
        except (KeyError, OSError):
            continue
        if isinstance(obj, h5py.Group):
            _walk(obj, linked)
        elif isinstance(obj, h5py.Dataset) and obj.is_virtual:
            for source in obj.virtual_sources():
                if source.file_name != ".":
                    linked.add(source.file_name)


def wait_for_dataset(
    master: Path,
    *,
    wait_s: float = WAIT_S,
    settle_s: float = SETTLE_S,
    poll_s: float = POLL_S,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], float] = time.time,
) -> Dataset:
    """`read_dataset(master)`, once the master file and every file it links to are
    there and none has changed for `settle_s`; files last changed longer ago than
    that are taken at once. Waits up to `wait_s`, then raises the last error, saying
    how long it waited."""
    deadline = clock() + wait_s
    seen: tuple | None = None
    while True:
        try:
            # Listing the folder makes an NFS client look again, rather than
            # trust its cached "no such file".
            os.listdir(master.parent)
            dataset = read_dataset(master)
            state = tuple((f, *_size_and_time(f)) for f in dataset.files)
            newest = max(mtime for _, _, mtime in state)
            if now() - newest >= settle_s or state == seen:
                return dataset
            seen = state
            error: OSError = OSError(f"{master.name}: its files were still being written")
        except OSError as e:  # FileNotFoundError included
            seen, error = None, e
        if clock() >= deadline:
            raise type(error)(f"{error} (waited {wait_s:.0f} s for it)") from None
        sleep(poll_s if seen is None else max(poll_s, settle_s))


def _size_and_time(path: Path) -> tuple[int, float]:
    stat = path.stat()
    return stat.st_size, stat.st_mtime
