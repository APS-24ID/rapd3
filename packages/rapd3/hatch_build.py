"""Refuse a release wheel without the website (web design, section 9).

CI builds the website from `web/` into `src/rapd3/web/static/` and then the wheel,
with `RAPD3_REQUIRE_WEB=1`. Other builds, such as `uv sync`'s editable one, go on
without it, and the hub then says the website is missing.
"""

import os
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

INDEX = Path("src/rapd3/web/static/index.html")


class RequireWebsite(BuildHookInterface):
    def initialize(self, version: str, build_data: dict) -> None:
        if os.environ.get("RAPD3_REQUIRE_WEB") != "1" or version == "editable":
            return
        if not (Path(self.root) / INDEX).is_file():
            raise RuntimeError(
                f"RAPD3_REQUIRE_WEB=1 but {INDEX} is missing: build the website first "
                "(cd web && npm ci && npm run build)"
            )
