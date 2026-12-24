# rapd3's website

The pages people open to see rapd3 at work (`docs/research/rapd3-web-design.md`).
An Angular application, built in CI and put in the `rapd3` wheel; the hub serves it
at every address outside `/api/`. Nothing at install or run time needs Node.

It reads and changes things only through the hub's HTTP interface, with a client typed
from the hub's
OpenAPI description (`src/app/api/schema.d.ts`, made by `npm run client`), and
follows the hub's events: each page reads its state with the event seq it was read
at (`Rapd3-Event-Seq`), then opens one stream from there (section 6).

## Working on it

Node 22.22, 24.15 or 26 and npm, then, in this folder:

```bash
npm ci                 # the packages, into node_modules/
npm start              # http://localhost:4200, with /api passed to a hub on 127.0.0.1:8730
npm test               # the unit tests (Vitest)
npm run build          # into packages/rapd3/src/rapd3/web/static/, which the hub serves
npm run client         # after changing the hub's API: the typed client again
```

`npm start` needs a hub (`rapd3 start`), and `npm run client` needs `uv`, as it asks the
hub's code for the description. CI fails if `schema.d.ts` differs from what
`npm run client` makes, if a test fails, or if the first load is over 300 kB.

## What is here

| Path | What |
|---|---|
| `src/app/api/` | The typed client and the reads pages start from |
| `src/app/live/stream.ts` | A page's one event stream: opens after a seq, resumes, says live, reconnecting or offline |
| `src/app/live/follow.ts` | A read of many datasets or jobs kept up to date: read, follow the stream, read again when events have come |
| `src/app/status/` | Beamline status, where staff start: each beamline's newest datasets, and what needs attention |
| `src/app/datasets/` | Every dataset with its processing, newest first, a page at a time |
| `src/app/jobs/` | What runs, what waits and why, and the last day's jobs without a result |
| `src/app/people/` | Sessions and projects: their lists, and a page for each with its datasets and samples |
| `src/app/samples/` | A group's pucks, the grid that fills one, a project's form, and uploading a sample sheet: all change one draft (`draft.ts`), which the hub checks and saves (`editor.ts`) |
| `src/app/ui/rows.ts` | Datasets as rows, each with its pipelines' latest jobs and what they found |
| `src/app/dataset/` | A dataset with its processing, live: its state is a pure function of the read and the events after it (`dataset-state.ts`) |
| `src/app/result/` | A result: a view for each question (`reduce`, `fit-ligand`, `characterise`), and a pipeline's display blocks |
| `src/app/groups/` | Groups and their members, users, and changes waiting for another system |
| `src/app/infrastructure/` | What of rapd3 runs where, for staff |
| `src/app/hub.ts` | The hub's client, who is signed in, and the live mark, shared by every page |
| `src/testing/` | Made-up records in the hub's shapes, and a fake hub and streams |
