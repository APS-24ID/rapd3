# One hand-over format for each file role

*Decided by the maintainer on 2026-12-02. Details in `docs/research/rapd3-result-summary.md` section 5. Decides the format half of P3 in `docs/research/rapd3-phase1-components.md` section 5.1; whether xia2.multiplex merges mxi's reductions as well as DIALS's is still settled by M0 item (e).*

A file in a result is referenced by its **role**, from a fixed list for its question, and each role has one **hand-over format**:

| Role | Format |
|---|---|
| `merged` | MTZ with a `FreeR_flag` column |
| `unmerged` | Unmerged, scaled, multi-record MTZ with batches |
| `model` | mmCIF |
| `map_coefficients` | MTZ with 2mFo–DFc and mFo–DFc |
| `log` | UTF-8 text |
| `report` | Self-contained HTML |

The wrapper of the program that wrote a file converts it to the hand-over format, and only when the file fills a role. The conversion is recorded in provenance. The program's own files are kept on the site's results location for a set time, listed in provenance and not uploaded (amended 2026-12-06; before, they stayed in the job's work directory). Each role's definition includes its required columns and labels, and the hub checks them when a job finishes. Phase 1 adds no convenience formats beside these. _Not yet built (2026-12-24)._

## Why

The maintainer's aim is that later steps, by programs and by people, are simpler: a later step reads one format per role whichever pipeline produced the file, so DIMPLE, xia2.multiplex or a person downloading the data never needs to know whether mxi, XDS or DIALS made it. Converting only what fills a role keeps the work and the storage to what is used.

## Considered Options

- **Hand over whatever each program writes.** Rejected: every consumer would need a reader for every producer, and a new pipeline would break consumers it never met.
- **Convert every native file.** Rejected: most are never read again, and the conversion costs time on the timed path.
- **Several formats per role for convenience** (for example SCA or HKL beside MTZ). Not in phase 1; one can be added as an optional `other` file if users ask.
- **Convert in the hub or in a separate job.** Rejected: the wrapper knows the program's output best, and a separate job would add a hop to the timed path.

## Consequences

- Every wrapper whose output fills a role carries its conversion and a test that the result passes the role's check.
- A role's format is part of the contract. Changing it is a new version of every summary that uses the role.
- The hub checks columns and labels, so a malformed file fails the job rather than a later step.
- Native files are kept for a site-set time, 30 days by default; provenance records that they existed, with checksums.
