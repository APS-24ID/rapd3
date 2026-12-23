"""Writing a result's folder in a user's process directory, and nowhere else.

A result gets a folder of its own. It is filled under a hidden name and renamed when
every file in it is checked, so it appears whole or not at all, and no file in it is
ever written over. Folders are opened one at a time from the storage's root, each from
the one before and none through a symbolic link, so neither `..` nor a link, even one
made while the copier works, can lead outside.

The copier makes no session's folder: if the results folder is not there, the storage
may not be mounted, and writing would fill the mount point instead. It changes no
owner or mode afterwards: a new folder takes its group from the one it is in.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from fnmatch import fnmatchcase

from rapd3.hub.files import NAME
from rapd3_necat.copier.config import Storage

SUMS, ABOUT = "SHA256SUMS", "rapd3.json"
FOLDER_MODE, FILE_MODE = 0o750, 0o640
_OPEN_FOLDER = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_NEW_FILE = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
# Faults that trying again does not mend.
_FINAL = {errno.ELOOP, errno.ENOTDIR, errno.ENAMETOOLONG}


class Refused(Exception):
    """This result is not to be copied; trying again would not change it."""


class NotYet(Exception):
    """This result cannot be copied now; it is worth trying again."""


@dataclass(frozen=True)
class Place:
    """Where a result goes, under a storage's root."""

    storage: Storage
    session: tuple[str, ...]  # the session's results folder, which must be there
    below: tuple[str, ...]  # the folders the copier may make in it
    run: str
    name: str  # the result's own folder

    def path(self, name: str | None = None) -> str:
        return str(self.storage.root.joinpath(*self.session, *self.below, name or self.name))


def place(storage: Storage, key: str, under: tuple[str, ...], pipeline: str, at: str) -> Place:
    """Where the results of the dataset whose master file is `key` go: the data's path
    with the results folder in place of the data folder, then a folder for the run."""
    parts = tuple(key.split("/"))
    if any(p in ("", ".", "..") or _CONTROL.search(p) for p in parts):
        raise Refused(f"the dataset's path {key!r} is not a plain path under its storage")
    depth = len(storage.data)
    if len(parts) <= depth or not all(map(fnmatchcase, parts, storage.data)):
        raise Refused(f"the dataset's path {key!r} is not in {'/'.join(storage.data)}")
    if not NAME.match(pipeline):
        raise Refused(f"the pipeline's name {pipeline!r} cannot name a folder")
    run = parts[-1].rpartition(".")[0] or parts[-1]
    run = run.removesuffix("_master") or run
    ended = datetime.fromisoformat(at).astimezone(UTC)
    return Place(
        storage=storage,
        session=(*parts[: depth - 1], storage.results),
        below=(*parts[depth:-1], run, *under),
        run=run,
        name=f"{pipeline}_{ended:%Y%m%d-%H%M%S}",
    )


def file_names(run: str, files: list[dict]) -> dict[str, str]:
    """Each file's name in the user's folder, by its name in the result: with the run's
    name in front, so that files gathered from several runs can be told apart."""
    out = {}
    for f in files:
        if not NAME.match(f["name"]):
            raise Refused(f"{f['name']!r} is not a file name rapd3 accepts")
        if f["name"] in out:
            raise Refused(f"the result names {f['name']} twice")
        out[f["name"]] = f"{run}_{f['name']}"
    return out


@contextmanager
def _faults() -> Iterator[None]:
    try:
        yield
    except OSError as error:
        kind = Refused if error.errno in _FINAL else NotYet
        raise kind(f"{error.strerror}: {error.filename}") from error


def _open_folder(name: str, parent: int) -> int:
    try:
        return os.open(name, _OPEN_FOLDER, dir_fd=parent)
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENOTDIR):
            raise Refused(f"{name!r} on the way is a link or a file, not a folder") from None
        raise


def _walk(parent: int, parts: Iterable[str], *, make: bool) -> int:
    """The folder `parts` leads to from `parent`; the caller closes it."""
    here = os.dup(parent)
    try:
        for part in parts:
            try:
                below = _open_folder(part, here)
            except FileNotFoundError:
                if not make:
                    raise
                with suppress(FileExistsError):
                    os.mkdir(part, FOLDER_MODE, dir_fd=here)
                below = _open_folder(part, here)
            os.close(here)
            here = below
    except BaseException:
        os.close(here)
        raise
    return here


@contextmanager
def _session(where: Place) -> Iterator[int]:
    """The session's results folder, open."""
    root = os.open(where.storage.root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        try:
            folder = _walk(root, where.session, make=False)
        except FileNotFoundError:
            missing = where.storage.root.joinpath(*where.session)
            raise NotYet(f"{missing} is not there; is the storage mounted?") from None
    finally:
        os.close(root)
    try:
        yield folder
    finally:
        os.close(folder)


def _result_in(parent: int, name: str) -> str | None:
    """The id of the result a folder holds, by the copier's own file in it."""
    try:
        folder = os.open(name, _OPEN_FOLDER, dir_fd=parent)
    except OSError:
        return None
    try:
        about = os.open(ABOUT, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
        with open(about, "rb") as f:
            return json.loads(f.read(1_000_000)).get("result_id")
    except (OSError, ValueError, AttributeError):
        return None
    finally:
        os.close(folder)


def _exists(parent: int, name: str) -> bool:
    try:
        os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return True


def _choose(parent: int, where: Place, result_id: str) -> tuple[str, bool]:
    """The folder's name, and whether this result is in it already. A name something
    else has is left alone, and the result's id is added to tell the two apart."""
    names = (where.name, f"{where.name}_{result_id}")
    for name in names:
        if _result_in(parent, name) == result_id:
            return name, True
    for name in names:
        if not _exists(parent, name):
            return name, False
    raise Refused(f"{where.path(names[1])} is there already, and is not the copier's")


def look(where: Place, result_id: str) -> tuple[str, bool]:
    """What `write` would do, writing nothing: the folder's path, and whether it is
    there already."""
    with _faults(), _session(where) as session:
        try:
            parent = _walk(session, where.below, make=False)
        except FileNotFoundError:
            return where.path(), False
        try:
            name, there = _choose(parent, where, result_id)
        finally:
            os.close(parent)
    return where.path(name), there


def write(
    where: Place, about: dict, files: list[dict], fetch: Callable[[str], Iterable[bytes]]
) -> tuple[str, bool]:
    """Put a result's files in its folder: the folder's path, and whether it was there
    already. `files` are the result's own references; `fetch(name)` gives one's bytes."""
    result_id = about["result_id"]
    names = file_names(where.run, files)
    with _faults(), _session(where) as session:
        parent = _walk(session, where.below, make=True)
        try:
            name, there = _choose(parent, where, result_id)
            if there:
                return where.path(name), True
            partial = f".rapd3-{result_id}.partial"
            ours = [*names.values(), SUMS, ABOUT]
            _clear(parent, partial, ours)  # what a crash left
            os.mkdir(partial, FOLDER_MODE, dir_fd=parent)
            try:
                _fill(parent, partial, about, files, names, fetch)
                if _exists(parent, name):
                    raise NotYet(f"{where.path(name)} appeared while its files were fetched")
                os.rename(partial, name, src_dir_fd=parent, dst_dir_fd=parent)
            except BaseException:
                with suppress(OSError, Refused):
                    _clear(parent, partial, ours)
                raise
            os.fsync(parent)
        finally:
            os.close(parent)
    return where.path(name), False


def _fill(parent: int, partial: str, about: dict, files, names, fetch) -> None:
    folder = _open_folder(partial, parent)
    try:
        sums = []
        for f in files:
            _write_checked(folder, names[f["name"]], fetch(f["name"]), f["sha256"], f["size"])
            sums.append((f["sha256"], names[f["name"]]))
        listed = [
            {"name": names[f["name"]], **{k: f[k] for k in ("role", "sha256", "size")}}
            for f in files
        ]
        text = (json.dumps(about | {"files": listed}, indent=2) + "\n").encode()
        sums.append((hashlib.sha256(text).hexdigest(), ABOUT))
        _write(folder, ABOUT, [text])
        _write(folder, SUMS, ["".join(f"{sha}  {name}\n" for sha, name in sums).encode()])
        os.fsync(folder)
    finally:
        os.close(folder)


def _write(folder: int, name: str, chunks: Iterable[bytes]) -> None:
    with open(os.open(name, _NEW_FILE, FILE_MODE, dir_fd=folder), "wb") as out:
        for chunk in chunks:
            out.write(chunk)
        out.flush()
        os.fsync(out.fileno())


def _write_checked(folder: int, name: str, chunks: Iterable[bytes], sha256: str, size: int):
    """Write a file as it arrives, and fail unless it is the one that was recorded."""
    digest, got = hashlib.sha256(), 0

    def checked() -> Iterator[bytes]:
        nonlocal got
        for chunk in chunks:
            got += len(chunk)
            if got > size:
                raise NotYet(f"{name} is longer than the {size} bytes recorded")
            digest.update(chunk)
            yield chunk

    _write(folder, name, checked())
    if got != size or digest.hexdigest() != sha256:
        raise NotYet(f"{name} does not match its recorded size and sha256")


def _clear(parent: int, partial: str, ours: list[str]) -> None:
    """Remove an unfinished folder of this result's: only the names the copier gives,
    and the folder only if that leaves it empty."""
    try:
        if not stat.S_ISDIR(os.stat(partial, dir_fd=parent, follow_symlinks=False).st_mode):
            raise Refused(f"{partial} is there and is not a folder")
        folder = _open_folder(partial, parent)
    except FileNotFoundError:
        return
    try:
        for name in ours:
            with suppress(FileNotFoundError):
                os.unlink(name, dir_fd=folder)
    finally:
        os.close(folder)
    os.rmdir(partial, dir_fd=parent)
