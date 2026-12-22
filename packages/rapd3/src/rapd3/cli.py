"""The `rapd3` command."""

import argparse

from rapd3 import __version__
from rapd3.benchmark import command as benchmark
from rapd3.contract import command as verify
from rapd3.hub import command as local
from rapd3.hub import service
from rapd3.outlet import command as outlet
from rapd3.runner import command as runner


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rapd3", description="Automatic processing of crystallography data."
    )
    parser.add_argument("--version", action="version", version=f"rapd3 {__version__}")
    commands = parser.add_subparsers(title="commands", metavar="COMMAND")

    worker = commands.add_parser("worker", help="run and measure a worker")
    worker_commands = worker.add_subparsers(title="commands", metavar="COMMAND")
    benchmark.add_parser(worker_commands)
    local.add_parsers(commands, worker_commands)
    service.add_parser(commands, local.DEFAULT_DATA)
    outlet.add_parser(commands)
    worker.set_defaults(func=lambda _args: worker.print_help() or 0)

    runner.add_parsers(commands)
    verify.add_parser(commands)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 0
    return args.func(args)
