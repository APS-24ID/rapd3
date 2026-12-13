"""`rapd3 worker benchmark`."""

import argparse
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from rapd3.benchmark import machine
from rapd3.benchmark.chain import run_chain
from rapd3.benchmark.dataset import read_dataset
from rapd3.benchmark.hashing import hash_files
from rapd3.benchmark.report import build_report, format_report, write_report
from rapd3.benchmark.startup import measure_startup

MODES = ("cpu", "gpu")


def add_parser(subparsers) -> None:
    p = subparsers.add_parser(
        "benchmark",
        help="time mxi, mxi merge and DIMPLE on one NXmx dataset",
        description=(
            "Run the chain on one NXmx dataset: mxi process, mxi merge, then DIMPLE "
            "if a model is given and dimple is on the PATH. Times every step, hashes "
            "every file of the dataset, times mxi's cold and warm starts, and writes "
            "a JSON report beside a table."
        ),
    )
    p.add_argument("master", type=Path, help="the dataset's NXmx master file")
    p.add_argument("--model", type=Path, help="a model for DIMPLE (PDB or mmCIF)")
    p.add_argument(
        "--modes",
        default="cpu,gpu",
        help="comma-separated, from cpu and gpu (default: cpu,gpu)",
    )
    p.add_argument("--repeat", type=int, default=1, help="passes in each mode (default: 1)")
    p.add_argument("-j", "--threads", type=int, default=0, help="threads for mxi; 0 for all")
    p.add_argument(
        "--scratch",
        type=Path,
        help="where each pass runs (default: a new folder in the system's temporary area)",
    )
    p.add_argument("--no-hash", action="store_true", help="skip hashing the dataset's files")
    p.add_argument(
        "--hash-alongside",
        action="store_true",
        help="also hash during each mxi process, to see what it costs the answer",
    )
    p.add_argument(
        "--startup-frames",
        type=int,
        default=10,
        help="frames for the cold and warm start runs of mxi find (default: 10)",
    )
    p.add_argument(
        "--startup-repeat", type=int, default=3, help="warm start runs in each mode (default: 3)"
    )
    p.add_argument("--no-startup", action="store_true", help="skip the cold and warm start runs")
    p.add_argument("-o", "--output", type=Path, help="the JSON report (default: in the scratch)")
    p.set_defaults(func=main)


def main(args: argparse.Namespace) -> int:
    modes = [m.strip() for m in args.modes.split(",") if m.strip()]
    unknown = [m for m in modes if m not in MODES]
    if unknown or not modes or args.repeat < 1:
        print(f"rapd3 worker benchmark: bad --modes or --repeat: {args.modes}", file=sys.stderr)
        return 2
    if args.startup_frames < 1 or args.startup_repeat < 1:
        print(
            "rapd3 worker benchmark: --startup-frames and --startup-repeat must be at least 1",
            file=sys.stderr,
        )
        return 2
    if args.model is not None and not args.model.is_file():
        print(f"rapd3 worker benchmark: no model at {args.model}", file=sys.stderr)
        return 2

    dataset = read_dataset(args.master)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    scratch = args.scratch or Path(tempfile.gettempdir()) / "rapd3-benchmark"
    scratch = (scratch / f"{dataset.master.stem}-{stamp}").resolve()
    scratch.mkdir(parents=True)

    programs = {
        "mxi": machine.program_version("mxi", "--version"),
        "dimple": machine.program_version("dimple", "--version"),
    }
    hashing = None if args.no_hash else hash_files(dataset.files)

    # Before the chain, so the first start in each mode is the machine's first.
    startups = []
    if not args.no_startup:
        for mode in modes:
            print(f"timing {mode} starts in {scratch}", file=sys.stderr)
            startups.append(
                measure_startup(
                    dataset,
                    scratch / f"startup-{mode}",
                    mode=mode,
                    frames=args.startup_frames,
                    repeat=args.startup_repeat,
                    threads=args.threads,
                )
            )

    runs = []
    for repeat in range(1, args.repeat + 1):
        for mode in modes:
            print(f"running {mode} #{repeat} in {scratch}", file=sys.stderr)
            runs.append(
                run_chain(
                    dataset,
                    scratch / f"{mode}-{repeat}",
                    mode=mode,
                    repeat=repeat,
                    threads=args.threads,
                    model=args.model.resolve() if args.model else None,
                    hash_alongside=args.hash_alongside,
                )
            )

    report = build_report(
        dataset=dataset,
        machine=machine.describe(),
        programs=programs,
        hashing=hashing,
        runs=runs,
        startups=startups,
    )
    output = args.output or scratch / "benchmark.json"
    write_report(report, output)
    print(format_report(report))
    print(f"\nreport: {output}")
    return 0 if all(r.step("mxi process") and r.step("mxi process").ok for r in runs) else 1
