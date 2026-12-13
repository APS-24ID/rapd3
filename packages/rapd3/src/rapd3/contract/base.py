"""What every contract model shares, and canonical JSON for hashing.

Units are fixed across the contract: lengths in Å, angles in degrees,
completeness in percent, R values and correlation coefficients as fractions,
B factors in Å², times in seconds. A figure a program did not report is `null`,
never zero and never left out (rapd3-result-summary.md section 1).
"""

import hashlib
import re
from typing import Annotated, Any

import rfc8785
from pydantic import AfterValidator, BaseModel, ConfigDict


class Model(BaseModel):
    """A contract record: unknown fields are refused, and a record is not changed."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    def to_json(self) -> dict:
        """As stored: every field, an unreported one as null."""
        return self.model_dump(mode="json")


_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_EXTRA_KEY = re.compile(r"^[a-z0-9][a-z0-9_-]*\.[A-Za-z0-9_.-]+$")


def _sha256(value: str) -> str:
    if not _SHA256.match(value):
        raise ValueError("not a sha256: 64 lowercase hex digits")
    return value


Sha256 = Annotated[str, AfterValidator(_sha256)]


def _extras(value: dict[str, Any]) -> dict[str, Any]:
    bad = [k for k in value if not _EXTRA_KEY.match(k)]
    if bad:
        raise ValueError(f"extras are keyed <program>.<name>, not {', '.join(sorted(bad))}")
    return value


# Program-specific figures, such as XDS's ISa as "xds.isa": shown, never read
# automatically. A figure a consumer comes to depend on moves into the summary.
Extras = Annotated[dict[str, Any], AfterValidator(_extras)]


def canonical_json(value: Any) -> bytes:
    """RFC 8785 canonical JSON: the bytes every hash in rapd3 is taken over."""
    return rfc8785.dumps(value)


def sha256_of(value: Any) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()
