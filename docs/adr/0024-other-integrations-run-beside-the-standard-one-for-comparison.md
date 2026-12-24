# Other integrations run beside the standard one, for comparison

*Decided by the maintainer on 2026-12-24. Reverses the rebuild note's section on what is not ported: the methods of RAPD 2's `integrate` and DIALS pipelines are rebuilt, and autoPROC and xia2 are run too.*

Every run collected is integrated five ways: by `mxi-reduce`, which stays the standard job that DIMPLE follows, and by `rapd-integrate` (XDS, POINTLESS and AIMLESS, by RAPD 2's method), `dials` (DIALS's own programs, each once), `xia2` (which drives the same programs and chooses their parameters) and `autoproc`. All answer the question `reduce` with the same summary, and a page for the dataset sets them side by side.

- **The first answer is not slowed.** The planner rule `compare-integrations` queues the others when the standard job ends, at priority −10, below everything people wait for. A site turns it off with `--without-rule compare-integrations`.
- **A long job must not hold a fast machine.** A worker runs one job at a time and does not interrupt it, so priority alone would not help: an autoPROC job begun on an idle machine would hold it when the next collection arrives. The four are therefore taken only by a worker started with their names in `--takes`; one that takes whatever is installed refuses them. `--min-priority 0` keeps a worker from comparison work whatever it takes. At NE-CAT they run on Linux machines, and the beamline's Mac keeps to mxi and DIMPLE.
- **Only what some worker takes is queued.** A job nobody can run would wait for good and raise an alert.
- **Programs are found, not supplied.** XDS, autoPROC, CCP4 and DIALS are the site's own copies under its own licences. A worker without one says what is missing.
- **autoPROC's two treatments are one result.** One integration gives an ordinary, isotropic cut, which is the result's own, and STARANISO's, in the summary's `anisotropic`. The page gives each a column.
- **A comparison is not a reprocessing.** The dataset summary that remote shows (ADR 0019) stays with the standard job. A comparison job stands in only when the standard one gave no result.
- **The page names the best, by one test it can defend** (*the maintainer asked for this the same day*). Overall figures depend on where each was cut, and I/σ(I) on each program's own σ. So it compares CC½ over the outer quarter of the resolutions all reach, drops those clearly beaten, and compares the rest further out. Within 0.02 it says it is too close to call. It names none when the integrations chose different symmetries, passes over one that leaves out more than 5% of the data others kept, and does not judge STARANISO's cut. It is a guide: nothing acts on it, and DIMPLE follows the standard job still.
- **It says what is not like for like:** different limits, STARANISO's cut, outer shells of different widths, different symmetry or images.

## Considered Options

- **Run RAPD 2's `integrate` as an outside program, or copy its code.** Rejected: it needs RAPD 2 whole, prints its results for people, and is under another licence. Its method is small.
- **Queue all five at once.** Rejected: on a site with one kind of worker the others would compete with the next collection's first answer.
- **Let a running job be stopped for a more important one.** Rejected for now: it throws away up to hours of work, and keeping the long jobs off the fast machines is enough.
- **Two results from one autoPROC job.** Rejected: a job has one result, and the two share everything up to the cut.

## Consequences

- Five times the results of a run are kept, `rapd-integrate`'s with XDS's own reflection file.
- With fewer comparison machines than the beamlines fill, the queue of comparisons grows during a shift and drains after it. Nothing people wait for is behind it.
