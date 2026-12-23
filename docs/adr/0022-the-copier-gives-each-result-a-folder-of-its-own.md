# The copier gives each result a folder of its own

*Decided by the maintainer on 2026-12-23. Built in `sites/necat`, switched off until M6.*

NE-CAT's copier puts a finished result's files in `process/<sample>/<run>/rapd/<pipeline>_<date-time>/` in the user's session, with the time the job finished, in UTC. The folder appears only when it is complete, and nothing already there is replaced.

## Why

The guide in each session already names `process/<sample>/<run>/rapd/` as the place for RAPD's results. A folder for each result means that processing a run again adds a folder, and files a user is working from never change.

## Considered Options

- **RAPD 2's `process/<pipeline>/`.** Rejected: one folder holds every run's results, and a file of the same name is written over.

## Consequences

- A run processed several times has several folders. `rapd3.json` in each names its result and any result it supersedes.
- Scripts that look in RAPD 2's folders need changing.
