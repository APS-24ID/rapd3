"""The benchmark's report: JSON to keep, and a table to read."""

import json
from datetime import UTC, datetime
from pathlib import Path

from rapd3 import __version__
from rapd3.benchmark.chain import Run
from rapd3.benchmark.dataset import Dataset
from rapd3.benchmark.hashing import HashResult
from rapd3.benchmark.startup import Startup

KIND = "benchmark"
VERSION = 2  # 2 (2026-12-13): startups, and each run's outside_steps_s
MXI_TARGET_S = 30.0


def build_report(
    *,
    dataset: Dataset,
    machine: dict,
    programs: dict,
    hashing: HashResult | None,
    runs: list[Run],
    startups: list[Startup] | None = None,
) -> dict:
    return {
        "kind": KIND,
        "version": VERSION,
        "rapd3": __version__,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "machine": machine,
        "programs": programs,
        "dataset": {
            "master": str(dataset.master),
            "files": len(dataset.files),
            "bytes": dataset.bytes,
            "images": dataset.images,
        },
        "hashing": None
        if hashing is None
        else {
            "seconds": round(hashing.seconds, 3),
            "bytes": hashing.bytes,
            "mb_per_s": round(hashing.mb_per_s, 1),
            "sha256": hashing.digests,
        },
        "target_s": MXI_TARGET_S,
        "startups": [s.to_dict() for s in startups or []],
        "runs": [r.to_dict() for r in runs],
    }


def write_report(report: dict, path: Path) -> None:
    path.write_text(json.dumps(report, indent=2) + "\n")


def format_report(report: dict) -> str:
    ds = report["dataset"]
    m = report["machine"]
    out = [
        f"rapd3 worker benchmark  {report['at']}",
        f"machine   {m['cpu']}, {m['cores']} cores, {m['memory_gb']} GB, {m['os']} {m['arch']}",
        f"dataset   {Path(ds['master']).name}: {ds['images']} images, {ds['files']} files, "
        f"{ds['bytes'] / 1e9:.2f} GB",
    ]
    for name, version in report["programs"].items():
        out.append(f"{name:<9} {version or 'not found'}")
    if report["hashing"]:
        h = report["hashing"]
        out.append(f"hashing   {h['seconds']:.1f} s alone, {h['mb_per_s']:.0f} MB/s")
    out.append("")

    runs = report["runs"]
    steps = []
    for r in runs:
        for name in r["mxi_steps"]:
            if name not in steps:
                steps.append(name)
    header = ["step"] + [f"{r['mode']} #{r['repeat']}" for r in runs]
    rows = [
        [f"mxi {s}"] + [_secs(r["mxi_steps"].get(s, {}).get("seconds")) for r in runs]
        for s in steps
    ]
    for name in ("mxi process", "mxi merge", "dimple"):
        rows.append([name] + [_step_cell(r, name) for r in runs])
    rows.append(
        [f"to merged MTZ (target {report['target_s']:.0f} s)"]
        + [_target(r["mxi_result_s"], report["target_s"]) for r in runs]
    )
    rows.append(["whole chain"] + [_secs(r["chain_s"]) for r in runs])
    rows.append(["mxi process outside its steps"] + [_secs(r.get("outside_steps_s")) for r in runs])
    rows.append(
        ["hashing alongside"]
        + [_secs((r.get("hash_alongside") or {}).get("seconds")) for r in runs]
    )
    rows.append(["free-R flags"] + [_free_r(r.get("free_r")) for r in runs])
    out.extend(_table(header, rows))

    out.extend(_startup_table(report.get("startups") or []))

    skipped = sorted(
        {f"{s['name']}: {s['skipped']}" for r in runs for s in r["steps"] if s["skipped"]}
    )
    failed = [
        f"{r['mode']} #{r['repeat']}, {s['name']}: {s['error'] or 'no reason given'}"
        for r in runs
        for s in r["steps"]
        if s.get("returncode") not in (None, 0)
    ]
    if skipped or failed:
        out.append("")
        out.extend(f"skipped  {n}" for n in skipped)
        out.extend(f"failed   {n}" for n in failed)
    return "\n".join(out)


def _startup_table(startups: list[dict]) -> list[str]:
    """Cold against warm starts of mxi find, a column for each mode."""
    if not startups:
        return []
    n = startups[0]["frames"]
    header = [f"start-up (mxi find, {n} and {2 * n} frames)"] + [s["mode"] for s in startups]
    rows = [
        ["first run, empty kernel cache"] + [_secs(s["cold_s"]) for s in startups],
        [f"warm, {n} frames"] + [_secs(s["warm_s"]) for s in startups],
        [f"warm, {2 * n} frames"] + [_secs(s["warm_double_s"]) for s in startups],
        ["fixed cost of each start"] + [_secs(s["fixed_s"]) for s in startups],
        ["first run's extra"] + [_secs(s["cold_extra_s"]) for s in startups],
    ]
    out = ["", *_table(header, rows)]
    out.extend(f"failed   start-up, {s['mode']}: {s['error']}" for s in startups if s["error"])
    return out


def _step_cell(run: dict, name: str) -> str:
    step = next((s for s in run["steps"] if s["name"] == name), None)
    if step is None:
        return "-"
    if step["skipped"]:
        return "skipped"
    if step["returncode"] != 0:
        return f"failed ({step['returncode']})"
    return _secs(step["seconds"])


def _target(seconds: float | None, target: float) -> str:
    if seconds is None:
        return "-"
    return f"{seconds:.1f} s {'met' if seconds <= target else 'missed'}"


def _free_r(info: dict | None) -> str:
    if not info:
        return "-"
    if not info.get("checked"):
        return "not checked"
    if not info.get("present"):
        return "none"
    return f"{info['test_fraction']:.1%} test"


def _secs(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f} s"


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    widths = [max(len(str(row[i])) for row in [header, *rows]) for i in range(len(header))]

    def line(row):
        first = str(row[0]).ljust(widths[0])
        rest = [str(c).rjust(w) for c, w in zip(row[1:], widths[1:], strict=True)]
        return "  ".join([first, *rest])

    return [line(header), "  ".join("-" * w for w in widths), *(line(r) for r in rows)]
