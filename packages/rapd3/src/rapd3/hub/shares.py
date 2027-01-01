"""Share links: one result, opened by someone with no account (ADR 0023).

A link names a share and carries a long random token, of which only the hash is kept.
It opens its one result, to look at (`view`) or also to take the processed data
(`download`), until it expires or is ended, and only while whoever made it may still
see the result themselves.

`shown` builds what the link's reader is given. It takes each field by name from the
result, so that a field added later is not shared until it is named here. It leaves out
who and what the result belongs to, where it ran, its settings and paths, and whatever
a program said in its own words, since that may hold any of them.
"""

import hashlib
import hmac
import re
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import PurePath
from typing import TYPE_CHECKING, Any

from pymongo import DESCENDING

from rapd3.hub.errors import BadSettings, NotFound
from rapd3.hub.models import Dataset, Result, Share
from rapd3.hub.store import Tx
from rapd3.ids import new_id

if TYPE_CHECKING:
    from rapd3.hub.hub import Hub

VIEW, DOWNLOAD = "view", "download"
DAYS = (7, 30, 90, 365)
DEFAULT_DAYS = 30
# The processed data. Never the images, a log or a report: those name folders and machines.
SHARED_ROLES = ("merged", "unmerged", "model", "map_coefficients")


class NoShare(NotFound):
    """The link does not work. Why is never said: unknown, ended, expired and wrong
    all look the same."""

    def __init__(self) -> None:
        super().__init__("this link does not work")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Shares:
    def __init__(self, hub: "Hub"):
        self.hub = hub

    def make(self, result_id: str, mode: str, days: int, *, by: dict) -> tuple[Share, str]:
        """A new link, and its token: given only here."""
        if mode not in (VIEW, DOWNLOAD):
            raise BadSettings(f"a link's mode is {VIEW} or {DOWNLOAD}, not {mode!r}")
        if days not in DAYS:
            raise BadSettings(f"a link lasts {', '.join(map(str, DAYS))} days, not {days}")
        token = secrets.token_urlsafe(32)
        made = self.hub.clock()
        share = Share(
            id=new_id(),
            result_id=result_id,
            mode=mode,
            token_hash=_hash(token),
            by=by,
            made=made,
            expires=(datetime.fromisoformat(made) + timedelta(days=days)).isoformat(
                timespec="milliseconds"
            ),
        )

        def body(tx: Tx) -> None:
            tx.add(share)
            self._event(tx, "share.made", share, by=by, mode=mode, expires=share.expires)

        self.hub._write(body)
        return share, token

    def of(self, result_id: str) -> list[Share]:
        """Every link made to the result, newest first."""

        def body(tx: Tx) -> list[Share]:
            self._result(tx, result_id)
            return tx.find(Share, {"result_id": result_id}, sort=[("id", DESCENDING)])

        return self.hub._read(body)

    def end(self, result_id: str, share_id: str, *, by: dict) -> Share:
        """The link stops working at once. Ending it again changes nothing."""

        def body(tx: Tx) -> Share:
            share = tx.get(Share, share_id)
            if share is None or share.result_id != result_id:
                raise NotFound(f"result {result_id} has no link {share_id}")
            if share.ended is None:
                share.ended, share.ended_by = self.hub.clock(), by
                self._event(tx, "share.ended", share, by=by)
            return share

        return self.hub._write(body)

    # For whoever holds a link

    def current(self, share: Share) -> bool:
        """Whether it is neither ended nor expired."""
        now = datetime.fromisoformat(self.hub.clock())
        return share.ended is None and now < datetime.fromisoformat(share.expires)

    def opened_by(self, share_id: str, token: str, may_see: Callable[[Share], bool]) -> Share:
        """The share this token opens. `may_see` says whether its maker still may."""
        share = self.hub._read(lambda tx: tx.get(Share, share_id))
        known = share.token_hash if share else _hash("")
        right = hmac.compare_digest(_hash(token), known) and bool(token)
        if share is None or not right or not self.current(share) or not may_see(share):
            raise NoShare
        return share

    def used(self, share: Share, what: str, **more) -> None:
        """Write down a use: `opened` or `downloaded`."""

        def body(tx: Tx) -> None:
            found = tx.get(Share, share.id)
            if found is None or not self.current(found):  # ended since it was looked up
                raise NoShare
            setattr(found, what, getattr(found, what) + 1)
            found.last_used = self.hub.clock()
            self._event(tx, f"share.{what}", found, **more)

        self.hub._write(body)

    def read(self, share: Share) -> dict:
        """What the link shows."""
        got = self.hub.result_context(share.result_id)
        document = self.hub.result(share.result_id)
        return shown(
            document,
            outcome=got["result"].outcome,
            superseded=got["superseded_by"] is not None,
            mode=share.mode,
            private=_private(document, got["dataset"]),
        ) | {"expires": share.expires}

    def file(self, share: Share, name: str) -> dict:
        """One of the files the link gives, as the result refers to it."""
        for ref in shared_files(self.hub.result(share.result_id), share.mode):
            if ref["name"] == name:
                return ref
        raise NotFound("this link gives no such file")

    def _result(self, tx: Tx, result_id: str) -> Result:
        result = tx.get(Result, result_id)
        if result is None:
            raise NotFound(f"no result {result_id}")
        return result

    def _event(self, tx: Tx, kind: str, share: Share, *, by: dict | None = None, **more) -> None:
        dataset_id = self._result(tx, share.result_id).dataset_id
        if by:
            more["by"] = {k: by[k] for k in ("kind", "id")}
        self.hub._event(
            tx, kind, dataset_id=dataset_id, share_id=share.id, result_id=share.result_id, **more
        )


# What a reader is given

FIGURE = object()  # a number, or yes or no, and lists of them; words are left out
WORD = object()  # a figure or a word the contract or the pipeline chose, such as a symbol

_CELL = {k: {"value": FIGURE, "su": FIGURE} for k in ("a", "b", "c", "alpha", "beta", "gamma")}
_SHELL = {
    k: FIGURE
    for k in (
        "d_res_low",
        "d_res_high",
        "number_obs",
        "number_unique",
        "percent_possible",
        "multiplicity",
        "mean_i_over_sigma",
        "r_merge",
        "r_meas",
        "r_pim",
        "cc_half",
        "anom_percent_possible",
        "anom_multiplicity",
        "cc_anom",
        "anom_slope",
    )
}
_GROUP = {"number": FIGURE, "symbol": WORD}
_REFINED = {"refined": FIGURE, "header": FIGURE}
_BEFORE_AFTER = {"before": FIGURE, "after": FIGURE}
_LATTICE = {"lattice": WORD, "cell": _CELL, "distortion": FIGURE}
_COMMON = {"negative": {"reason": WORD}, "extras": {"*": FIGURE}}

# Each summary's fields that are shared; "*" is every name in it. A summary version
# that is not here is shared by its display blocks alone.
SHOWN: dict[str, dict] = {
    "reduce/1": _COMMON
    | {
        "statistics": {
            "overall": _SHELL,
            "inner": _SHELL,
            "outer": _SHELL,
            "shells": _SHELL,
            "isa": FIGURE,
        },
        "resolution": {
            "d_high": FIGURE,
            "rule": {"kind": WORD, "threshold": FIGURE, "program": WORD},
            "estimates": {"criterion": WORD, "threshold": FIGURE, "d": FIGURE},
            "anisotropic": {"direction": FIGURE, "d": FIGURE},
        },
        "cell_symmetry": {
            "cell": _CELL,
            "space_group": _GROUP,
            "reindex": WORD,
            "laue_group": WORD,
            "laue_confidence": FIGURE,
            "ambiguous_screw_axes": WORD,
            "alternatives": {"space_group": _GROUP, "score": FIGURE},
        },
        "processing": {
            "images_used": {"first": FIGURE, "last": FIGURE, "count": FIGURE},
            "images_rejected": {"first": FIGURE, "last": FIGURE},
            "fraction_indexed": FIGURE,
            "mosaicity": {"value": FIGURE, "unit": WORD, "definition": WORD},
            "geometry": {"distance": _REFINED, "beam_centre": _REFINED, "wavelength": _REFINED},
            "wilson_b": FIGURE,
            "timing": {"*": FIGURE},
        },
    },
    "fit-ligand/1": _COMMON
    | {
        "model": {"placement": WORD, "program": WORD},
        "refinement": {
            "r_work": _BEFORE_AFTER,
            "r_free": _BEFORE_AFTER,
            "rmsd_bonds": FIGURE,
            "rmsd_angles": FIGURE,
            "d_high": FIGURE,
            "cycles": FIGURE,
            "program": WORD,
            "version": WORD,
        },
        "free_set": {
            "kind": WORD,
            "copied": FIGURE,
            "extended": FIGURE,
            "indexing": WORD,
            "reindexed": WORD,
        },
        "blobs": {
            "position": FIGURE,
            "peak_sigma": FIGURE,
            "volume": FIGURE,
            "score": FIGURE,
            "nearest": {"chain": WORD, "number": WORD, "name": WORD, "distance": FIGURE},
        },
    },
    "assess/1": _COMMON
    | {
        "known_structure": {
            "looked_in": WORD,
            "table_date": WORD,
            "within": FIGURE,
            "chosen": FIGURE,
            "clear": FIGURE,
            "removed": WORD,
            "waters_kept": FIGURE,
            # An own candidate's job is not said, nor what kept one from being compared
            "candidates": {
                "source": WORD,
                "entry": WORD,
                "origin": WORD,
                "protein": WORD,
                "group": WORD,
                "space_group": WORD,
                "cell_difference": FIGURE,
                "correlation": FIGURE,
                "indexing": WORD,
            },
        },
    },
    "characterise/1": _COMMON
    | {
        "images": {k: FIGURE for k in ("image", "omega", "width", "spots", "indexed")},
        "lattice": {
            "cell": _CELL,
            "lattice": _LATTICE,
            "alternatives": _LATTICE,
            "indexed_fraction": FIGURE,
            "from_images": FIGURE,
        },
        "resolution_estimate": {"d": FIGURE, "method": WORD},
        "mosaicity": FIGURE,
        "angles_from": WORD,
    },
    # The pictures themselves are not shared, as no file but data and models is.
    "picture-fit/1": _COMMON | {"pictures": {"site": FIGURE, "view": FIGURE}, "not_drawn": FIGURE},
}
BLOCKS = frozenset({"keyvalue", "table", "plot"})  # not text, nor what draws a file
# A folder anywhere in a text, on any system, or an address: "/data/x", "~/x", "C:\\x"
_PATH = re.compile(r"(?:^|[^\w.)/])(?:~|\.{1,2})?/\w[^\s/]*/?|\w:\\|\\\\\w|://|\w/[\w.-]+/")


def _take(value: Any, wanted) -> Any:
    """The parts of a value that are wanted, and no others."""
    if isinstance(value, list):
        return [_take(v, wanted) for v in value]
    if isinstance(wanted, dict):
        if not isinstance(value, dict):
            return None
        every = wanted.get("*")
        out = {}
        for name, inner in value.items():
            want = wanted.get(name, None if _PATH.search(name) else every)
            if want is None:
                continue
            taken = _take(inner, want)
            if taken is not None or inner is None:
                out[name] = taken
        return out
    if value is None or isinstance(value, bool | int | float):
        return value
    if wanted is WORD and isinstance(value, str) and not _PATH.search(value):
        return value
    return None


def shared_files(document: dict, mode: str) -> list[dict]:
    if mode != DOWNLOAD:
        return []
    return [f for f in document["files"] if f["role"] in SHARED_ROLES]


def _private(document: dict, dataset: Dataset | None) -> set[str]:
    """Names a pipeline might have written in a block: the images' and the machine's."""
    execution = document.get("provenance", {}).get("execution") or {}
    worker = execution.get("worker") or {}
    masters = [i.get("master") for i in document.get("provenance", {}).get("inputs") or []]
    masters += [loc.key for loc in dataset.locations] if dataset else []
    names = {worker.get("id"), worker.get("host")}
    for master in filter(None, masters):
        stem = PurePath(master).stem
        names |= {stem, stem.removesuffix("_master")}
    return {n.lower() for n in names if n and len(n) > 3}


def _texts(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield str(k)
            yield from _texts(v)
    elif isinstance(value, list):
        for v in value:
            yield from _texts(v)


def _fit(block: dict, private: set[str]) -> bool:
    """Whether a block may be shared: one that names a folder, the images or the
    machine is left out whole."""
    return block.get("type") in BLOCKS and not any(
        _PATH.search(text) or any(name in text.lower() for name in private)
        for text in _texts(block)
    )


def shown(document: dict, *, outcome: str, superseded: bool, mode: str, private: set[str]) -> dict:
    """What a link shows of a result."""
    version = document["summary_version"]
    summary = _take(document.get("summary") or {}, SHOWN.get(version, {}))
    # The site's views read these where the summary has them: said without the name
    if summary.get("negative"):
        summary["negative"]["message"] = "the program’s own words are not shared."
    if summary.get("model"):
        summary["model"]["file_name"] = "a model of the project"
    if (summary.get("free_set") or {}).get("kind") == "reference":
        summary["free_set"]["file_name"] = "free set of the project"
    execution = (document.get("provenance") or {}).get("execution") or {}
    word = lambda v: _take(v, WORD)  # noqa: E731
    programs = {
        (word(p.get("name")), word(p.get("version"))): None for p in execution.get("programs") or []
    }
    return {
        "mode": mode,
        "question": document["question"],
        "outcome": outcome,
        "superseded": superseded,
        "summary_version": version,
        "summary": summary,
        "blocks": [b for b in document.get("blocks") or [] if _fit(b, private)],
        "pipeline": word(execution.get("pipeline")),
        "pipeline_version": word(execution.get("pipeline_version")),
        "programs": [{"name": n, "version": v} for n, v in programs],
        "finished": execution.get("ended"),
        "files": [
            {k: f[k] for k in ("role", "name", "size", "sha256", "format")}
            for f in shared_files(document, mode)
        ],
    }


class Limit:
    """At most `most` of something in `within_s` seconds, for each key."""

    def __init__(self, most: int, within_s: float = 60.0, *, clock=time.monotonic):
        self.most, self.within_s, self.clock = most, within_s, clock
        self.seen: dict[str, deque] = {}
        self.lock = threading.Lock()

    def over(self, key: str) -> bool:
        """Count one, and say whether it is one too many."""
        now = self.clock()
        with self.lock:
            if len(self.seen) > 10_000:
                self.seen = {k: t for k, t in self.seen.items() if t[-1] > now - self.within_s}
            times = self.seen.setdefault(key, deque(maxlen=self.most + 1))
            times.append(now)
            return len(times) > self.most and times[0] > now - self.within_s
