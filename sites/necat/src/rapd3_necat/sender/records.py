"""What the sender remembers about each collection between its entries.

At NE-CAT the first entry for a collection (`requested`) carries its directory,
sample name and frame count, and later entries carry only the record id and the
new status. So the signal for `success` is put together from every entry seen
for that record. A record is forgotten once it reaches a final state.
"""

from __future__ import annotations

from collections import OrderedDict
from typing import Any

FINAL = ("complete", "aborted", "withdrawn")
COLLECTING = ("started", "progress")

LIMIT = 10_000  # records kept at most, oldest dropped first


class RecordMemory:
    def __init__(self, limit: int = LIMIT):
        self.limit = limit
        self._values: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._started: set[str] = set()

    def __len__(self) -> int:
        return len(self._values)

    def __contains__(self, record_id: str) -> bool:
        return record_id in self._values

    def earlier(self, record_id: str) -> tuple[dict[str, Any], bool | None]:
        """Values from the record's earlier entries, and whether collecting began.

        Whether collecting began is None for a record with no earlier entry, such
        as one whose first entries came before the sender started.
        """
        if record_id not in self._values:
            return {}, None
        return dict(self._values[record_id]), record_id in self._started

    def remember(
        self, record_id: str, values: dict[str, Any], state: str | None, *, unknown: bool = False
    ) -> None:
        """Keep an entry's values, over those of earlier entries. One whose state the site
        file does not map (`unknown`) may add values and change none: it may be about
        something still to come, as the picture of the next point is."""
        if state in FINAL:
            self._values.pop(record_id, None)
            self._started.discard(record_id)
            return
        earlier = self._values.pop(record_id, {})
        merged = {**values, **earlier} if unknown else {**earlier, **values}
        self._values[record_id] = merged
        if state in COLLECTING:
            self._started.add(record_id)
        while len(self._values) > self.limit:
            oldest, _ = self._values.popitem(last=False)
            self._started.discard(oldest)
