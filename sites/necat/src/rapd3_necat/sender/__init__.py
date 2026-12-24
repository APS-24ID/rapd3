"""NE-CAT's sender.

It follows the beamline's Redis streams under its own consumer group, logs each
entry with the `signal.dataset` it gives, and, with `[rapd3]` in its site file,
sends that signal to rapd3.
"""
