"""One entry on a stream, with its envelope."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Message:
    stream: str  # without the installation's prefix
    entry_id: str
    type: str
    v: int
    msg_id: str
    at: str
    sender: str  # the envelope's `from`: a claim, not a proof
    body: dict
