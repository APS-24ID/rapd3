"""The files that make up one NXmx dataset."""

from dataclasses import dataclass
from pathlib import Path

import h5py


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
