"""`rapd3` as a worker starts it, with the tests' stub pipeline installed.

The worker's tests give this script as its command, so the child process it
starts for each job can find `stub-reduce` and `stub-fit`.
"""

import importlib.util
import sys
from pathlib import Path


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(file))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __name__ == "__main__":
    conftest = _load("rapd3_tests_conftest", "conftest.py")
    conftest.Stub.data = conftest.StubFit.data = _load("rapd3_contract_data", "contract_data.py")
    from rapd3.runner import command

    command.find_pipeline = lambda name: conftest.STUBS[name]
    from rapd3.cli import main

    sys.exit(main())
