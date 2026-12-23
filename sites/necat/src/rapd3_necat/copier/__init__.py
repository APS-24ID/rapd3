"""NE-CAT's copier: finished results' files, put in the users' process directories.

It follows rapd3's `events` stream under its own consumer group, fetches each finished
result's files from the hub, checks them against their recorded sha256, and writes
them beside the data they came from. It is the only part of rapd3 that writes where
users keep files, and does nothing until the site file switches it on.
"""
