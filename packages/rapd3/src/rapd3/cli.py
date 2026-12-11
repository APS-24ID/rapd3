"""The `rapd3` command."""

import argparse

from rapd3 import __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="rapd3", description="Automatic processing of crystallography data."
    )
    parser.add_argument("--version", action="version", version=f"rapd3 {__version__}")
    parser.parse_args(argv)
    parser.print_help()
    return 0
