# Workers take named pipelines and are chosen by rank

*Decided by the maintainer on 2026-12-02. Replaces the kinds and labels of `docs/research/rapd3-phase1-plan.md` section 3.2 and of ADR 0003's job assignment.*

_As built (2026-12-24): each wrapper's own minimum versions, rank, minimum priority, storage and holds. A site's minimum versions, pausing, order by benchmark and a retry on another host first are still to come (plan, section 5.1)._

A worker is started with the **pipelines** it takes, not with questions or labels. The hub offers a job only to a worker for which all of these hold:

- the job's pipeline is one the worker takes, and the hub has not paused it for that worker;
- the worker has the pipeline's programs, at or above any minimum version the site sets for that pipeline, and a GPU if the pipeline needs one;
- the worker can read the storage location the job's dataset is on;
- the job's priority is at or above the worker's minimum priority, if it has one.

Among the workers that qualify, the hub picks the one with the best **rank** (a number given to each worker; lower is preferred), then the one idle longest. A job at or above a site-set priority that finds no idle worker of the best rank waits up to a hold time, set per pipeline, before it goes to a worse-ranked one. A running job is never stopped to make room. A lost job's retry goes to a worker on another host first.

Each worker runs one job at a time; a machine may run several workers, each given its share of cores and, optionally, a GPU.

## Why

The hardware differs, and more than one pipeline may answer the same question: an mxi reduction on a GPU server and another on CPU servers, for instance. A worker that takes the question `reduce` would get either, so the choice of which work runs where has to be made by pipeline.

The jobs that must finish fastest need particular machines, even though slower machines can also run them. Naming pipelines alone cannot say that: either the slow machines take the pipeline and an urgent job may land on one, or they do not and the pipeline's other jobs cannot use them. Rank says which machines to prefer. The hold stops an urgent job spilling to a slow machine when a fast one will be free in seconds, and the minimum priority stops a fast machine filling up with work that is not urgent.

_Amended 2026-12-05:_ NE-CAT chooses its machines by measuring them, so rapd3 ships `rapd3 worker benchmark`. It runs each pipeline's timed path on the fast reference set and reports median step times with the machine's programs, cores, memory, GPU and storage read speed. A worker sends its benchmark with `worker.ready`, and the hub orders qualifying workers by rank, then by benchmark time for the job's pipeline, then by time idle. With the default rank the benchmark decides; an explicit rank or a hub override still wins. A worker whose programs or GPU driver change since its benchmark is shown as out of date and keeps its place until measured again. A worker with no benchmark comes after those with one at the same rank.

## Considered Options

- **Workers take questions** (`--takes reduce`). Rejected: two pipelines that answer the same question could not be kept on different hardware, and a new pipeline package installed on a machine would put it in line for that pipeline's jobs unnoticed.
- **Free labels on workers, attached to pipelines by a site setting** (the earlier design). Rejected for phase 1: with named pipelines they repeat what `--takes` says. They can return later, as an addition, if a case appears for steering one pipeline's jobs within the workers that take it.
- **Patterns or a question as shorthand in `--takes`.** Rejected for the same reason as taking questions.
- **Spill to any free worker at once.** Rejected: an urgent job would run for minutes on a slow machine while a fast one was seconds from free.
- **Pre-empting a running job for an urgent one.** Rejected for phase 1: the stopped job's work is lost, and a minimum priority on the fast workers keeps them free without it.
- **Ranks learned from measured run times.** Not now. *Amended 2026-12-05:* a benchmark now breaks ties instead (below). The hub records each worker's run times per pipeline and the pool page shows them beside the ranks, so a site can see whether its ranks are right. Setting ranks itself could come later.

## Consequences

- The hub matches jobs to workers on four conditions and orders them by rank, so the matching, the hold and the retry rule are all hub code with tests, alongside the priority rules and ADR 0005's limit on combines.
- `worker.ready` carries the pipelines a worker takes, what it has, the storage locations it reads with where it mounts them, its rank and its minimum priority. `job.offer` carries no labels (`docs/research/rapd3-redis-signalling.md`).
- Staff can change a worker's rank and minimum priority, pause pipelines on it and drain it from the hub. What the machine can do (its pipelines, storage and share of the machine) is changed only on the machine, so the hub can narrow what a worker takes but never widen it.
- A job no worker can take stays queued with the reason recorded and sent as an event. It fails only at its deadline or after a site's limit, because a machine may join.
- Program versions differ between machines, so the hub keeps a register of every worker's programs, and an operator can see what needs updating.
- A site with several fast machines must decide their ranks and minimum priorities; the defaults (rank 5, no minimum) treat every worker alike.
