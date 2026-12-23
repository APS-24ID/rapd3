"""The `rapd3-necat` command."""

import argparse

from rapd3_necat import __version__
from rapd3_necat.connector import command as connector
from rapd3_necat.copier import command as copier
from rapd3_necat.sender import command as sender


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rapd3-necat", description="NE-CAT's rapd3 site package.")
    parser.add_argument("--version", action="version", version=f"rapd3-necat {__version__}")
    commands = parser.add_subparsers(title="commands", metavar="COMMAND")
    sender.add_parser(commands)
    copier.add_parser(commands)
    connector.add_parser(commands)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 0
    return args.func(args)
