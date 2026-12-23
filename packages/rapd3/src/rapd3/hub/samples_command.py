"""`rapd3 samples`: check, save and download sample sheets, through the hub."""

import argparse
import sys
from pathlib import Path

import httpx

from rapd3.hub.client import HubError

FILLINGS = {"same": "corrected", "new": "filled again"}


def add_parser(commands, data, connect) -> None:
    """`data(parser)` adds `--data`; `connect(args, name)` gives the hub's client."""
    samples = commands.add_parser(
        "samples",
        help="projects and pucks of samples, by sample sheet",
        description="A sample sheet is an .xlsx workbook of projects and pucks of samples. "
        "`check` says what saving one would change and writes nothing; `save` saves it.",
    )
    sub = samples.add_subparsers(dest="samples_command", required=True)
    check = sub.add_parser("check", help="what saving a sheet would change; writes nothing")
    save = sub.add_parser("save", help="save a sheet, all of it or nothing")
    download = sub.add_parser("download", help="write a group's projects and pucks as a sheet")
    for one, func in ((check, main_check), (save, main_save), (download, main_download)):
        one.add_argument("file", type=Path, help="the .xlsx file")
        one.add_argument("--group", required=True, help="the group's id")
        one.add_argument("--hub", help="the hub's address (default: the one running on --data)")
        data(one)
        one.set_defaults(func=func, connect=connect)
    for one in (check, save):
        one.add_argument("--session", help="the id of the session its samples are for")
        one.add_argument(
            "--same",
            action="append",
            default=[],
            metavar="PUCK",
            help="take this puck's samples as corrections to those in it now",
        )
        one.add_argument(
            "--new",
            action="append",
            default=[],
            metavar="PUCK",
            help="take this puck as filled again",
        )
    save.add_argument(
        "--leave-out", action="store_true", help="save the good rows although others have errors"
    )
    download.add_argument("--blank", action="store_true", help="an empty sheet")
    download.add_argument(
        "--puck", action="append", default=[], help="only this puck; may be given again"
    )


def _asked(name: str):
    """Runs a command's body with a client, giving the hub's refusals as messages."""

    def wrap(body):
        def main(args: argparse.Namespace) -> int:
            client = args.connect(args, f"samples {name}")
            if client is None:
                return 2
            try:
                return body(client, args)
            except (HubError, httpx.HTTPError, OSError) as error:
                print(f"rapd3 samples {name}: {error}", file=sys.stderr)
                return 2

        return main

    return wrap


def _checked(client, args) -> tuple[bytes, dict, dict]:
    content = args.file.expanduser().read_bytes()
    draft = client.read_sheet(args.group, content)
    draft["session_id"] = args.session
    plan = client.check_samples(args.group, draft)
    asked = {name.upper(): how for how in ("same", "new") for name in getattr(args, how)}
    if asked:
        for puck in plan["pucks"]:
            if how := asked.pop(puck["name"], None):
                draft["pucks"][int(puck["where"].partition("/")[2])]["filling"] = how
        if asked:
            raise HubError(f"the sheet has no puck {', '.join(asked)}")
        plan = client.check_samples(args.group, draft)
    _show(plan)
    return content, draft, plan


def _show(plan: dict) -> None:
    for problem in plan["problems"]:
        place = "!".join(p for p in (problem["tab"], problem["cell"]) if p) or problem["where"]
        read = f" [{problem['read']}]" if problem["read"] else ""
        print(f"{problem['level']}: {place}: {problem['message']}{read}")
    for puck in plan["pucks"]:
        if puck["present"]:
            print(f"puck {puck['name']}: {FILLINGS[puck['filling']]}")
    for item in plan["items"]:
        if item["action"] != "same":
            fields = f": {', '.join(item['changes'])}" if item["action"] == "change" else ""
            print(f"{item['action'].replace('_', ' ')} {item['kind']} {item['name']}{fields}")
    same = sum(i["action"] == "same" for i in plan["items"])
    print(f"{same} already as given, {plan['errors']} errors, {plan['left_out']} rows with them")


@_asked("check")
def main_check(client, args) -> int:
    _, _, plan = _checked(client, args)
    return 1 if plan["errors"] else 0


@_asked("save")
def main_save(client, args) -> int:
    content, draft, plan = _checked(client, args)
    if plan["errors"] and not args.leave_out:
        print("nothing saved: correct the errors, or give --leave-out")
        return 1
    client.save_samples(
        args.group,
        draft,
        plan["fingerprint"],
        name=args.file.name,
        content=content,
        leave_out=args.leave_out,
    )
    print("saved")
    return 0


@_asked("download")
def main_download(client, args) -> int:
    path = args.file.expanduser()
    if path.exists():
        print(f"{path} is there already")
        return 1
    path.write_bytes(client.download_sheet(args.group, blank=args.blank, pucks=args.puck))
    print(f"written: {path}")
    return 0
