# Planner rules are Python plugins, found like pipelines

*Decided by the maintainer on 2026-12-01.*

The hub's planner decides what runs. It does so by asking planner rules. A planner rule is a small piece of Python, installed the way a pipeline is: found by a Python entry point when it comes in a package, or from a rules folder the hub is pointed at. A rule is told that something happened and answers with the jobs it wants created, or with nothing. The rules that start rapd3's chains ship in the core as rules like any other: in phase 1, DIMPLE once mxi's merged file exists; later, the standard `characterise` job, `assess` and a group's `combine`.

## Why

The design kept rules as data: "when a job of one question succeeds and a condition holds, create another job". That covers phase 1, but the workflows after it need more:

- **Waiting for a group.** xia2.multiplex should run on a dataset group's members once they are reduced, and not once for every member while one is already waiting.
- **Retrying with other settings.** For example, if molecular replacement fails with the reference model, try the predicted one.
- **Acting on a whole campaign.** Ranking a fragment-screening project's datasets once its screen is done.

A data format that could say all of this would become a small programming language, written in YAML and tested by hand. Changing from data to code once many rules exist would mean a rewrite, so the choice is made now, before the planner is built.

## The decision

- A rule declares its name, its version and the kinds of happening it listens for: a signal arrived, a job ended (with its question, pipeline and outcome), a dataset joined a group, a record changed.
- When one of those happens, the hub calls each rule that listens for it. The rule is given the happening and a read-only view of the records it needs (the dataset, its group, sample and project, the jobs already made for them). It returns the jobs to create, each with its question, pipeline, settings, priority, the job it waits for and its deadline.
- A rule only proposes. The hub creates the jobs, records them, and keeps every other rule of the queue: which workers take which pipelines (ADR 0006), waiting, the standard job first, one job per worker. A rule never starts a program, writes a record, sends a message or calls another system.
- A rule must answer quickly and must not keep state of its own: whatever it needs to remember is in the records it is shown. The same happening and the same records give the same answer, so a rule is tested with recorded sequences of happenings, without a hub, a worker or data.
- Every job a rule creates records the rule's name and version, so a result's provenance says why it was run.
- Settings stay data. Which extra pipelines a group has chosen, a project's model, or a site's standard pipelines are records and site settings that rules read. A site turns a rule on or off, and sets its options, in its settings.
- A rule that raises an error or runs too long is recorded as an event and skipped. Other rules and the jobs already queued are not affected. _As built (2026-12-24): rules come by entry point only, with no rules folder, and none is stopped for running long._

## Considered Options

- **Rules as data, as the design first had them.** Rejected. Clear and safe for "when X succeeds, create Z", but it cannot wait for a group, retry with changed settings or act on a campaign without growing into a language of its own.
- **Rules written into the hub.** Rejected. Every new workflow would need a core release, which is what wrappers and pipelines were split out to avoid.
- **Pipelines that start the jobs that follow them.** Rejected. A pipeline would then know about jobs and the hub, which it must not (`rapd3-what-it-does.md` section 11.1, decision 15), and a site could not change a chain without editing the pipelines in it.
- **A general workflow engine, or recipes in the style of Zocalo.** Rejected. Recipes are data, with the limits above, and an engine is a second scheduler beside the hub's queue.

## Consequences

- A rule is code that runs inside the hub. It is installed by whoever runs the hub, as a pipeline is, and is never uploaded through the hub's interface.
- The rule interface (the happenings, the read-only view and the job request) is part of the published contract and is versioned like it. Changing it in a way that is not only additive is a core release.
- Extending rapd3 with a workflow that needs no new question is a wrapper, a pipeline and a rule, all outside the core. The figure in `docs/research/rapd3-phase1-components.md` section 5.1 shows which later workflows that covers.
- How many of a group's combine jobs wait and run is a rule of the queue, not of each planner rule (ADR 0005).
