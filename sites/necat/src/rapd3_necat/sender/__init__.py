"""NE-CAT's sender.

For now this is the read-only prototype of M0(c): it follows the beamline's
Redis streams under its own consumer group and logs, for each entry, the
`signal.dataset` it would send. It sends nothing.
"""
