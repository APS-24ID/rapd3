# A group's combine jobs are limited by the machines free to run them

*Decided by the maintainer on 2026-12-01.*

When a dataset joins a group, the planner's rule proposes a `combine` job for the group (ADR 0004). The hub limits these jobs with one rule of the queue, applied to every combine pipeline:

- **At most one waits.** For each group and combine pipeline, at most one combine job waits in the queue. A member that arrives while it waits joins that job instead of adding another. The job's members are fixed when a worker takes it.
- **As many run as there are free machines.** Whenever a worker that takes the combine pipeline and has its programs is idle (ADR 0006), the waiting job starts, even if an earlier combine for the same group and pipeline is still running. A site may set a ceiling on how many run at once for one group.
- **Below the standard work.** Combine jobs rank below a run's standard `reduce`, so a large group cannot hold back the next dataset's answer.
- **Earlier ones finish.** A combine still running when a later one starts with more members is left to finish. Its result is a correct merge of the members it had and is kept. The group's summary shows the finished result that covers the most members, and of those the latest.

## Why

A combine pipeline re-merges all of a group's members each time. Starting one for every member would queue the same merge again and again behind itself; at Diamond, xia2 then xia2.multiplex took a median of 222.5 s from the end of a collection (`docs/research/rapd3-what-it-does.md` section 5.3.6). The maintainer did not want a hard limit of one either: when machines are free, merging more often gives the person collecting an answer sooner. Tying the number to free machines does both: a quiet pool merges each member as it arrives, a busy pool merges several members at a time.

Earlier combines are left to finish because stopping them could mean a growing group on a busy pool never produces a merge at all, and because each finished merge shows how the group is progressing.

## Considered Options

- **One combine for every member.** Rejected. Repeats a slow merge for each arrival and fills the pool with work that is out of date before it starts.
- **At most one combine per group and pipeline, waiting or running.** Rejected by the maintainer. It leaves free machines idle while the group's newest members wait.
- **A fixed number per group, whatever the pool is doing.** Rejected. Too many on a busy pool, too few on a quiet one. A site may still set a ceiling.
- **Stopping an earlier combine when a later one starts.** Rejected. A group that keeps growing might never finish a merge, and the work already done is thrown away.
- **Leaving it to each combine pipeline's rule.** Rejected. Every combine pipeline would need the same logic, written again.

## Consequences

- The hub's queue knows about groups: it must find a group's waiting combine job and add members to it. This is the one place the queue looks inside a job's inputs.
- A group can have several combine results from one pipeline, each over a different set of members. The record keeps them all, with their member lists, and the group's page says which one its summary is from.
- Machines spent on combines that are later overtaken are the price of an earlier answer. A site that finds the cost too high sets the ceiling.
