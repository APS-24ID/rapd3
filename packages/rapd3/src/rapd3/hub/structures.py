"""Finding structures a crystal may be: the part of it that is the hub's (ADR 0028).

A planner rule never calls another system (ADR 0004), so it asks here, and an event
answers it. `structures.asked` says for which reduction; `structures.found` lists the
PDB entries whose cell and symmetry are the crystal's, each fetched and kept as a
project file, for the rule to give a job.

What leaves the site is an entry's id, the first time it is wanted, and a cell with its
space group, only when the table of cells cannot be used. Never the data.
"""

import gzip
import hashlib
import io
import logging
import os
import queue
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import gemmi
import httpx
from pymongo import ASCENDING

from rapd3.hub.cells import (
    CELLS_URL,
    CLUSTERS_URL,
    Match,
    Table,
    choose,
    niggli,
    space_group_of,
    symmetry,
)
from rapd3.hub.errors import HubError
from rapd3.hub.files import project_path
from rapd3.hub.models import Dataset, Event, Job, Result, Session, oid
from rapd3.hub.store import Tx
from rapd3.planner import FindStructures

log = logging.getLogger(__name__)

# The project the PDB's entries are kept in: "pdb" in hexadecimal, then zeros
PDB_PROJECT = "706462000000000000000000"
ENTRY_URL = "https://files.wwpdb.org/pub/pdb/data/structures/divided/mmCIF/{mid}/{id}.cif.gz"
SEARCH_URL = "https://search.rcsb.org/rcsbsearch/v2/query"
RENEW_DAYS = 7.0  # the PDB's lists are made weekly
STALE_DAYS = 14.0  # an older table is not looked in while the search answers
RETRY_S = 3600.0  # between tries to make the table anew
LARGEST = 40_000_000  # bytes: a larger entry, as of a ribosome, is left out
AT_ONCE = 4
UNFINISHED = timedelta(hours=24)  # an older question is not taken up at a restart

ASKED, FOUND = "structures.asked", "structures.found"


class Structures:
    """Answers `FindStructures` in a thread of its own, one at a time."""

    def __init__(self, hub, *, folder: Path, projects: Path, client: httpx.Client | None = None):
        self.hub = hub
        self.path = Path(folder) / "cells.npz"
        self.projects = Path(projects)
        self.client = client or httpx.Client(
            headers={"User-Agent": "rapd3"}, timeout=30, follow_redirects=True
        )
        self.asked: queue.Queue[dict] = queue.Queue()
        self.table: Table | None = None
        self.tried = float("-inf")

    # Asking, from the hub's own threads

    def ask(self, wanted: FindStructures) -> None:
        body = {k: v for k, v in vars(wanted).items() if k != "dataset_id"}
        self.hub.note(ASKED, dataset_id=wanted.dataset_id, **body)
        self.asked.put({"dataset_id": wanted.dataset_id, **body})

    # Answering

    def serve(self, stop: threading.Event) -> None:
        self.load()
        for question in self.unanswered():
            self.asked.put(question)
        while not stop.is_set():
            self.renew()
            try:
                question = self.asked.get(timeout=1)
            except queue.Empty:
                continue
            try:
                self.answer(question)
            except Exception as error:  # the question is lost, never the thread
                log.exception("could not look for the structures of %s", question)
                self._say(question, [], problem=f"{type(error).__name__}: {error}")

    def unanswered(self) -> list[dict]:
        """What was asked before the hub last stopped, and not answered."""
        since = datetime.fromisoformat(self.hub.clock()) - UNFINISHED
        query = {
            "kind": {"$in": [ASKED, FOUND]},
            "at": {"$gte": since.isoformat(timespec="milliseconds")},
        }
        events = self.hub._read(lambda tx: tx.find(Event, query, sort=[("seq", ASCENDING)]))
        left: dict[str, dict] = {}
        for event in events:
            if event.kind == ASKED:
                left[event.body["reduction"]] = {"dataset_id": event.dataset_id, **event.body}
            else:
                left.pop(event.body["reduction"], None)
        return list(left.values())

    def answer(self, question: dict) -> None:
        matches, looked = self.look_up(question)
        wanted = choose(matches, each=question["each"], most=question["most"])
        with ThreadPoolExecutor(AT_ONCE) as pool:
            names = list(pool.map(lambda m: self.keep(m.entry), wanted))
        candidates = [
            {
                "entry": m.entry,
                "group": m.group,
                "cell_difference": m.difference,
                "project_id": PDB_PROJECT,
                "name": name,
            }
            for m, name in zip(wanted, names, strict=True)
            if name
        ]
        missing = [m.entry for m, name in zip(wanted, names, strict=True) if not name]
        self._say(question, candidates, missing=missing, matches=len(matches), **looked)

    def _say(self, question: dict, candidates: list[dict], **body) -> None:
        self.hub.note(
            FOUND,
            dataset_id=question["dataset_id"],
            reduction=question["reduction"],
            within=question["within"],
            candidates=candidates,
            **{"missing": [], "looked_in": "table", "table_date": None} | body,
        )

    # The table of cells

    def load(self) -> None:
        if self.path.exists():
            try:
                self.table = Table.load(self.path)
            except ValueError as error:
                log.warning("%s; it is made anew", error)

    def renew(self) -> None:
        """Make the table anew once a week. One that cannot be made leaves the old one."""
        if self.table is not None and self.table.age_days < RENEW_DAYS:
            return
        if time.monotonic() - self.tried < RETRY_S:
            return
        self.tried = time.monotonic()
        try:
            with tempfile.TemporaryDirectory() as folder:
                lists = Path(folder) / "cells", Path(folder) / "clusters"
                for url, path in zip((CELLS_URL, CLUSTERS_URL), lists, strict=True):
                    path.write_bytes(self._get(url, 200_000_000))
                table = Table.make(*lists)
            table.save(self.path)
            self.table = table
            log.info("the table of cells holds %d crystals, of %s", len(table), table.date)
        except (httpx.HTTPError, OSError, ValueError) as error:
            log.warning("could not make the table of the PDB's cells: %s", error)

    def look_up(self, q: dict) -> tuple[list[Match], dict]:
        """The matches, and where they were looked for: the table, unless there is none or
        it is old; then the PDB's search service; then an old table, if that is all."""
        table = self.table
        near = {"within": q["within"], "within_degrees": q["within_degrees"]}
        if table is None or table.age_days > STALE_DAYS:
            try:
                return self.search(q), {"looked_in": "search"}
            except (httpx.HTTPError, ValueError) as error:
                log.warning("the PDB's search did not answer: %s", error)
                if table is None:
                    raise
        return table.look_up(q["cell"], q["space_group"], **near), {"table_date": table.date}

    def search(self, q: dict) -> list[Match]:
        """The PDB's own search, by cell. It does not say how near each entry's cell is, so
        those within 2% are asked for first."""
        found = space_group_of(q["space_group"], q["cell"])
        if found is None:
            return []
        names = _spellings(found)
        out: list[Match] = []
        for within in sorted({min(0.02, q["within"]), q["within"]}):
            body = _query(q["cell"], names, within, q["within_degrees"], rows=q["most"])
            reply = self.client.post(SEARCH_URL, json=body)
            reply.raise_for_status()
            entries = [] if reply.status_code == 204 else reply.json()["result_set"]
            have = {m.entry for m in out}
            ids = [e["identifier"].upper() for e in entries]
            out += [Match(i, None) for i in ids if i not in have]
            if len(out) >= q["most"]:
                break
        return out

    # Entries

    def keep(self, entry: str) -> str | None:
        """The name of an entry's file among the hub's project files, fetched if it is not
        there yet. None if it cannot be had."""
        entry = entry.lower()
        name = f"{entry}.cif.gz"
        path = project_path(self.projects, PDB_PROJECT, name)
        try:
            self.hub.project_file(PDB_PROJECT, name)
            if path.is_file():
                return name
        except HubError:
            pass
        try:
            data = self._get(ENTRY_URL.format(mid=entry[1:3], id=entry), LARGEST)
            with gzip.open(io.BytesIO(data)) as f:
                if f.read(5).lower() != b"data_":
                    raise ValueError("not an mmCIF file")
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as part:
                part.write(data)
            try:
                os.chmod(part.name, 0o644)  # a worker of another user may read it here
                self.hub.add_project_file(
                    PDB_PROJECT,
                    name,
                    kind="model",
                    sha256=hashlib.sha256(data).hexdigest(),
                    size=len(data),
                )
                os.replace(part.name, path)
            finally:
                Path(part.name).unlink(missing_ok=True)
        except (httpx.HTTPError, HubError, OSError, EOFError, ValueError) as error:
            log.warning("could not fetch PDB entry %s: %s", entry, error)
            return None
        return name

    def _get(self, url: str, largest: int) -> bytes:
        parts, size = [], 0
        with self.client.stream("GET", url) as reply:
            reply.raise_for_status()
            for part in reply.iter_bytes():
                parts.append(part)
                size += len(part)
                if size > largest:
                    raise ValueError(f"{url} is larger than {largest} bytes")
        return b"".join(parts)


def _spellings(space_group: gemmi.SpaceGroup) -> list[str]:
    """Every space group of the same lattice and point group, as the PDB names them."""
    same = [s for s in gemmi.spacegroup_table() if symmetry(s) == symmetry(space_group)]
    names = {s.hm for s in same}
    return sorted(names | {"H" + n[1:] for n in names if n.startswith("R")})


def _query(cell, names, within, degrees, rows) -> dict:
    def node(attribute, operator, value):
        parameters = {"attribute": attribute, "operator": operator, "value": value}
        return {"type": "terminal", "service": "text", "parameters": parameters}

    def between(low, high):
        both = {"include_lower": True, "include_upper": True}
        return {"from": round(low, 3), "to": round(high, 3)} | both

    edges = zip(("length_a", "length_b", "length_c"), cell[:3], strict=True)
    angles = zip(("angle_alpha", "angle_beta", "angle_gamma"), cell[3:], strict=True)
    nodes = [
        *(
            node(f"cell.{k}", "range", between(v * (1 - within), v * (1 + within)))
            for k, v in edges
        ),
        *(node(f"cell.{k}", "range", between(v - degrees, v + degrees)) for k, v in angles),
        node("symmetry.space_group_name_H_M", "in", names),
    ]
    return {
        "query": {"type": "group", "logical_operator": "and", "nodes": nodes},
        "return_type": "entry",
        "request_options": {"paginate": {"start": 0, "rows": rows}},
    }


# A group's own earlier results

GOOD_R_FREE = 0.35
MOST_OWN = 4
LIGHT = {"document.blocks": 0, "document.provenance": 0}
CELL = ("a", "b", "c", "alpha", "beta", "gamma")


def cell_of(summary: dict | None) -> tuple[list[float], str] | None:
    """The cell and space group of a `reduce/1` summary, if it has them."""
    symmetry_ = (summary or {}).get("cell_symmetry") or {}
    symbol = (symmetry_.get("space_group") or {}).get("symbol")
    cell = [((symmetry_.get("cell") or {}).get(k) or {}).get("value") for k in CELL]
    return None if symbol is None or None in cell else (cell, symbol)


def trusted(summary: dict) -> bool:
    """Whether a `fit-ligand/1` summary is of a model that is right for its data."""
    r_free = ((summary.get("refinement") or {}).get("r_free") or {}).get("after")
    return r_free is not None and r_free <= GOOD_R_FREE and not _doubted(summary)


def merged_from(job: Job | dict) -> str | None:
    """The reduction a job took its merged data from."""
    inputs = (job.get("inputs") if isinstance(job, dict) else job.inputs) or []
    return next((i["job_id"] for i in inputs if i.get("as") == "merged"), None)


def alike(a: tuple[list[float], str], b: tuple[list[float], str], within, degrees) -> float | None:
    """How far one crystal's cell is from another's of the same symmetry; None if they
    are not alike, in this setting or another."""
    groups = [space_group_of(name, cell) for cell, name in (a, b)]
    if None in groups or groups[0].point_group_hm() != groups[1].point_group_hm():
        return None
    pairs = [(niggli(a[0], groups[0]), niggli(b[0], groups[1]))]
    if symmetry(groups[0]) == symmetry(groups[1]):
        pairs.insert(0, (a[0], b[0]))
    for ours, theirs in pairs:
        off = max(abs(t / o - 1) for o, t in zip(ours[:3], theirs[:3], strict=True))
        turned = max(abs(t - o) for o, t in zip(ours[3:], theirs[3:], strict=True))
        if off <= within and turned <= degrees:
            return round(off, 4)
    return None


def own_models(
    tx: Tx, dataset_id: str, crystal: tuple[list[float], str], *, within: float, degrees: float
) -> list[dict]:
    """The best models refined on earlier datasets of the same group whose crystal was
    alike, best first: only that group's (docs/research/rapd3-finding-known-structures.md,
    section 7.4). Those of the site's own test crystals are left out."""
    dataset = tx.get(Dataset, dataset_id)
    session_id = (dataset.meta or {}).get("session_id") if dataset else None
    try:
        session = tx.get(Session, session_id) if session_id else None
    except ValueError:  # an id of another form, from a sender rapd3 has no records of
        session = None
    group_id = session.values.get("group_id") if session else None
    if group_id is None:
        return []
    sessions = [s.id for s in tx.find(Session, {"group_id": group_id})]
    theirs = tx.db[Dataset.collection].find(
        {"meta.session_id": {"$in": sessions}}, {"_id": 1}, session=tx.session
    )
    fits = [
        job
        for job in tx.find(
            Job,
            {
                "dataset_id": {"$in": [str(d["_id"]) for d in theirs]},
                "question": "fit-ligand",
                "state": "succeeded",
            },
        )
        if not str((job.requester or {}).get("id")).startswith("fit-known-target@")
    ]
    results = _results(tx, [j.id for j in fits])
    good = [j for j in fits if j.id in results and trusted(_summary(results[j.id]))]
    reductions = _results(tx, sorted({m for j in good if (m := merged_from(j))}))
    out = []
    for job in good:
        reduction = reductions.get(merged_from(job))
        theirs_ = cell_of(_summary(reduction)) if reduction else None
        off = alike(crystal, theirs_, within, degrees) if theirs_ else None
        if off is not None:
            r_free = _summary(results[job.id])["refinement"]["r_free"]["after"]
            out.append((r_free, off, job))
    best = sorted(out, key=lambda o: (o[0], o[1], o[2].id))[:MOST_OWN]
    return [
        {"job_id": job.id, "cell_difference": off} | _origin(tx, job) for _r_free, off, job in best
    ]


def _origin(tx: Tx, fit: Job) -> dict:
    """The PDB entry a refined model began as, and its protein, where rapd3 found it for
    the group. What else the group's model says of itself is not read: it may be private."""
    model = next((i for i in fit.inputs or [] if i.get("as") == "model"), {})
    found = model.get("job_id")  # none if it is a project's file
    result = _results(tx, [found]).get(found) if found else None
    chosen = (chosen_of(_summary(result)) if result else None) or {}
    said = {"origin": chosen.get("entry") or chosen.get("origin"), "protein": chosen.get("protein")}
    return {k: v for k, v in said.items() if v}


def chosen_of(summary: dict) -> dict | None:
    """The candidate an `assess/1` summary chose."""
    known = summary.get("known_structure") or {}
    if known.get("chosen") is None:
        return None
    return known["candidates"][known["chosen"]]


ENDED = ("succeeded", "negative", "failed", "cancelled", "lost")


def verdict(jobs: list[Job], results: dict[str, Result]) -> dict | None:
    """What a dataset's page says of a known structure found: once every fit of its model
    has ended, and nothing where none was chosen. The newest search that chose one counts.

    `confirmed` where a fit is trusted and none is doubted. A match that was not clear
    and had to be placed by molecular replacement is not confirmed by its R-free alone.
    """
    for job in reversed(jobs):
        if job.question != "assess" or job.state != "succeeded":
            continue
        found = results.get(job.result_id)
        chosen = chosen_of(_summary(found)) if found else None
        if chosen is None:
            continue
        fits = [
            j
            for j in jobs
            if j.question == "fit-ligand"
            and any(i.get("as") == "model" and i.get("job_id") == job.id for i in j.inputs or [])
        ]
        if not fits or any(j.state not in ENDED for j in fits):
            return None
        made = [
            _summary(results[j.result_id])
            for j in fits
            if j.state == "succeeded" and j.result_id in results
        ]
        clear = _summary(found)["known_structure"].get("clear")
        good = [
            s
            for s in made
            if trusted(s)
            and (clear or (s.get("model") or {}).get("placement") != "molecular_replacement")
        ]
        r_frees = [
            r
            for s in made
            if (r := ((s.get("refinement") or {}).get("r_free") or {}).get("after")) is not None
        ]
        return {
            "confirmed": bool(good) and not any(_doubted(s) for s in made),
            "source": chosen["source"],
            "entry": chosen.get("entry") or chosen.get("origin"),
            "protein": chosen.get("protein"),
            "r_free": min(r_frees, default=None),
            "result_id": job.result_id,
        }
    return None


def _doubted(summary: dict) -> bool:
    return (summary.get("extras") or {}).get("sherd.status") in ("suspect", "bad_rfree")


def _summary(result: Result) -> dict:
    return result.document.get("summary") or {}


def _results(tx: Tx, jobs: list[str]) -> dict[str, Result]:
    if not jobs:
        return {}
    docs = tx.db[Result.collection].find(
        {"job_id": {"$in": [oid(j) for j in jobs]}}, LIGHT, session=tx.session
    )
    return {r.job_id: r for r in map(Result.from_doc, docs)}
