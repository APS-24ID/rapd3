"""`rapd3 outlet`: rapd3's record written for systems outside rapd3 (ADR 0016).

The record shapes (`records.py`, `schemas/`) are a proposal, pending remote's
developers.
"""

from rapd3.outlet.outlet import BEAT, NOTICE, STREAM, Outlet
from rapd3.outlet.records import KINDS, VERSION

__all__ = ["BEAT", "KINDS", "NOTICE", "STREAM", "VERSION", "Outlet"]
