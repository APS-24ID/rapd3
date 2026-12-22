"""`rapd3 outlet`: rapd3's record written for systems outside rapd3 (ADRs 0016 and 0019).

The record shapes (`records.py`, `schemas/`) are a proposal, pending remote's
developers.
"""

from rapd3.outlet.outlet import BEAT, STREAM, SUMMARY, Outlet
from rapd3.outlet.records import KINDS, VERSION

__all__ = ["BEAT", "KINDS", "STREAM", "SUMMARY", "VERSION", "Outlet"]
