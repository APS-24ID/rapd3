"""`rapd3 run` and `rapd3 describe`."""

import argparse
import json
import sys
from pathlib import Path

from rapd3.runner.job import new_job, run_job
from rapd3.runner.pipeline import describe, find_pipeline, installed


def add_parsers(subparsers) -> None:
    run = subparsers.add_parser(
        "run",
        help="run one job with a pipeline, here, and write its result",
        description=(
            "Run a pipeline on one dataset in a new work directory, as a worker would: "
            "settings completed and checked, every program recorded, the data hashed "
            "alongside, and the result sealed and checked as the hub will check it. "
            "Writes result.json, or failure.json naming the step and the reason."
        ),
    )
    run.add_argument("pipeline", help="an installed pipeline, e.g. mxi-reduce")
    source = run.add_mutually_exclusive_group(required=True)
    source.add_argument("--job", type=Path, help="a job file, JSON")
    source.add_argument("--master", type=Path, help="an NXmx master file: a job is made for it")
    run.add_argument("--workdir", type=Path, required=True, help="a new folder for the job")
    run.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="a setting, its value as JSON or a plain string; may be repeated",
    )
    run.add_argument("--first", type=int, help="with --master: the first image")
    run.add_argument("--last", type=int, help="with --master: the last image")
    run.add_argument("-j", "--threads", type=int, default=0, help="threads; 0 for all")
    run.add_argument("--gpu", action="store_true", help="this machine has a GPU to use")
    run.add_argument(
        "--timeout",
        type=float,
        default=3600.0,
        help="seconds any one program may run (default: 3600)",
    )
    run.add_argument(
        "--storage",
        metavar="NAME=ROOT",
        help="name the files by their path from ROOT in storage location NAME "
        "(default: work=the work folder)",
    )
    run.add_argument(
        "--on-hub", action="store_true", help="name the files as held by the hub, to upload"
    )
    run.add_argument("--worker", help="the worker's name, for provenance")
    run.set_defaults(func=main_run)

    desc = subparsers.add_parser("describe", help="what an installed pipeline declares")
    desc.add_argument("pipeline", nargs="?", help="a pipeline; none lists them")
    desc.set_defaults(func=main_describe)


def _setting(text: str) -> tuple[str, object]:
    name, sep, raw = text.partition("=")
    if not sep or not name:
        raise ValueError(f"{text!r} is not NAME=VALUE")
    try:
        return name, json.loads(raw)
    except json.JSONDecodeError:
        return name, raw


def main_run(args: argparse.Namespace) -> int:
    try:
        pipeline = find_pipeline(args.pipeline)
        settings = dict(_setting(t) for t in args.set)
    except (LookupError, ValueError) as error:
        print(f"rapd3 run: {error}", file=sys.stderr)
        return 2
    if args.job:
        job = json.loads(args.job.read_text())
        job.setdefault("settings", {}).update(settings)
    else:
        job = new_job(args.master, first=args.first, last=args.last, settings=settings)
    storage, root = "work", None
    if args.storage:
        storage, sep, given = args.storage.partition("=")
        root = Path(given)
        if not sep or not args.workdir.resolve().is_relative_to(root.resolve()):
            print(
                f"rapd3 run: --storage {args.storage}: the work folder must be under ROOT",
                file=sys.stderr,
            )
            return 2
    if args.workdir.exists():
        print(f"rapd3 run: {args.workdir} exists; give a new folder", file=sys.stderr)
        return 2
    done = run_job(
        pipeline,
        job,
        args.workdir,
        threads=args.threads,
        gpu=args.gpu,
        timeout_s=args.timeout,
        storage=storage,
        storage_root=root,
        on_hub=args.on_hub,
        worker_id=args.worker,
    )
    print(f"{done.outcome}: {done.path}")
    for problem in done.problems:
        print(f"  {problem}")
    if done.outcome == "negative":
        n = done.document["summary"]["negative"]
        print(f"  {n['reason']}: {n['message']}")
    return {"succeeded": 0, "negative": 0}.get(done.outcome, 1)


def main_describe(args: argparse.Namespace) -> int:
    if not args.pipeline:
        print("\n".join(installed()) or "no pipelines installed")
        return 0
    try:
        print(json.dumps(describe(find_pipeline(args.pipeline)), indent=2))
    except LookupError as error:
        print(f"rapd3 describe: {error}", file=sys.stderr)
        return 2
    return 0
