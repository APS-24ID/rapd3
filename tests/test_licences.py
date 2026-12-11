"""Each package ships its own copy of the root LICENSE; the copies must not drift."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = sorted(p.parent for p in ROOT.glob("*/*/pyproject.toml"))


def test_every_package_found():
    assert {p.name for p in PACKAGES} >= {
        "rapd3",
        "rapd3-pipelines",
        "rapd3-mongo",
        "rapd3-agent",
        "necat",
    }


@pytest.mark.parametrize("package", PACKAGES, ids=lambda p: p.name)
def test_licence_matches_root(package):
    assert (package / "LICENSE").read_text() == (ROOT / "LICENSE").read_text()
