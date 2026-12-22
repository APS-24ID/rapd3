"""The outlet's heartbeat as the hub reads it, for `/api/v1/health` and the status page.

The heartbeat key does not expire, so the hub can tell an outlet that has stopped
(its heartbeat old) from one never switched on (no heartbeat at all).
"""

import json
from datetime import UTC, datetime

SILENT_S = 60.0  # no heartbeat for this long: the outlet has stopped
BEHIND_S = 300.0  # further behind rapd3's newest change than this: warn


def reading(raw: str | None, now: datetime | None = None) -> dict | None:
    """The heartbeat with its age and any warning, or None if there is no outlet."""
    if raw is None:
        return None
    try:
        beat = json.loads(raw)
        at = datetime.fromisoformat(beat["at"])
    except (ValueError, KeyError, TypeError):
        return {"ok": False, "warning": "its heartbeat cannot be read"}
    age = ((now or datetime.now(UTC)) - at).total_seconds()
    behind = beat.get("behind_s") or 0
    warning = None
    if age > SILENT_S:
        warning = f"silent for {age:.0f} s"
    elif behind > BEHIND_S:
        warning = f"{behind:.0f} s behind rapd3"
    return beat | {"age_s": round(age, 1), "ok": warning is None, "warning": warning}
