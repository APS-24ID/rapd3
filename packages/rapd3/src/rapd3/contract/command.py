"""`rapd3 verify`."""

import argparse
import json
import sys
from pathlib import Path

from rapd3.contract.verify import format_verification, load_results, verify


def _storage(text: str) -> tuple[str, Path]:
    name, sep, root = text.partition("=")
    if not sep or not name or not root:
        raise argparse.ArgumentTypeError(f"{text!r} is not NAME=ROOT")
    return name, Path(root).expanduser()


def add_parser(subparsers) -> None:
    p = subparsers.add_parser(
        "verify",
        help="check a result back through its lineage to the data",
        description=(
            "Recompute a result's record and input hashes from the stored document, check "
            "its files and its data against their sha256 where they can be read, follow "
            "each input result back to the data, and check its place in the ledger. "
            "Anything that cannot be reached is reported as not checked."
        ),
    )
    p.add_argument(
        "result",
        type=Path,
        help="the result document, JSON; or, with --local, a result or job id",
    )
    p.add_argument(
        "--ledger", type=Path, help="the ledger: a JSON Lines file, or a hub's store or its folder"
    )
    p.add_argument("--results", type=Path, help="a folder of result documents, for the inputs")
    p.add_argument(
        "--storage",
        type=_storage,
        action="append",
        default=[],
        metavar="NAME=ROOT",
        help="where a storage location is mounted here; may be repeated",
    )
    p.add_argument("--projects", type=Path, help="project files, as PROJECTS/<project_id>/<name>")
    p.add_argument("--hub-files", type=Path, help="the files workers sent the hub")
    p.add_argument(
        "--local",
        type=Path,
        metavar="DATA",
        help="a single-machine rapd3's folder: its ledger, results location and received files",
    )
    p.add_argument("--no-data", action="store_true", help="do not hash the diffraction data")
    p.set_defaults(func=main)


def stored_results(store: Path) -> dict[str, dict]:
    """Every result document in a hub's store, opened read-only, by result id."""
    import sqlite3

    if not store.exists():
        raise FileNotFoundError(f"no hub store {store}")
    db = sqlite3.connect(f"file:{store.resolve()}?mode=ro", uri=True)
    try:
        rows = db.execute("SELECT id, document FROM results").fetchall()
    finally:
        db.close()
    return {result_id: json.loads(document) for result_id, document in rows}


def main(args: argparse.Namespace) -> int:
    stored: dict[str, dict] = {}
    if args.local:
        local = args.local.expanduser()
        args.ledger = args.ledger or local
        args.storage = [("results", local / "results"), *args.storage]
        args.hub_files = args.hub_files or local / "files"
        args.projects = args.projects or local / "projects"
        try:
            stored = stored_results(local / "store.db")
        except (OSError, ValueError) as error:
            print(f"rapd3 verify: cannot read the store in {local}: {error}", file=sys.stderr)
            return 2
    by_job = {d.get("job_id"): d for d in stored.values()}
    name = str(args.result)
    if not args.result.exists() and (name in stored or name in by_job):
        document = stored.get(name) or by_job[name]
    else:
        try:
            document = json.loads(args.result.read_text())
        except (OSError, json.JSONDecodeError) as error:
            hint = "" if args.local else " (give --local DATA to name a result by its id)"
            print(f"rapd3 verify: cannot read {args.result}: {error}{hint}", file=sys.stderr)
            return 2
    results = {**by_job, **load_results(args.results)}
    results.pop(document.get("job_id"), None)
    v = verify(
        document,
        results=results,
        storages=dict(args.storage),
        ledger_path=args.ledger,
        projects=args.projects,
        hub_files=args.hub_files,
        data=not args.no_data,
    )
    print(format_verification(v))
    return 1 if v.failed else (3 if v.partial else 0)
