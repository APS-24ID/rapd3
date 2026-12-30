# rapd3: the website

*Started 2026-12-20. Started as a design; much is built (section 4 says what and when). Not yet: the pool page, search, the 3D viewer, and access by group for people who sign in. It takes up the page put aside in M1 on 2026-12-13, M3's DIMPLE result page and M4's page of every machine (`rapd3-phase1-plan.md` section 5), and plans them as one site. Four choices in section 1 were made by the maintainer on 2026-12-20; everything else is a recommendation.*

References: P = `rapd3-phase1-plan.md`, R = `rapd3-rebuild.md`, S = `rapd3-result-summary.md`, ADR = `docs/adr/`.

## 1. Summary

rapd3's website is the set of pages that NE-CAT's staff and users open to see rapd3 at work: which datasets are being processed, what each result says, and which machines are doing what. It is an Angular application, built in CI, shipped inside the `rapd3` wheel and served by the hub. It reads only the hub's HTTP interface and follows the hub's Server-Sent Events, so it sees what the command line and agents see.

**Decided by the maintainer on 2026-12-20:**

1. **Staff and users from the start.** The pages are designed for both together, and sign-in decides what each person sees. Until sign-in exists, the site runs on the hub's machine, where every visitor is staff (P decision 36).
2. **Different start pages.** Staff land on a status page for the beamlines. Users land on their current session or, between beamtimes, their active projects.
3. **remote's card, rapd3's detail page.** NE-CAT's remote system stays where users follow their beamtime. It shows a compact card for each rapd3 result, from the records the outlet writes (ADR 0015). The card links to rapd3's own page for the full result, the live steps, the files and the record of how the result was made.
4. **Reached the same way as remote.** Because remote's card links to it and remote users are often off site, rapd3's site is published like remote: behind TLS and signed in through the Authenticator, so the link works wherever remote works. Workers keep their own address (P decision 36, amended 2026-12-14).

**The framework.** The maintainer's first thought was Angular, which matches the rebuild note's recommendation (R 5.6): the team knows it, and RAPD 2's UglyMol map viewer carries over. Section 9 explains the choice and what keeps the new app small.

## 2. What the plan already fixes

The design works within these:

- **One renderer per question, not per pipeline** (R 5.6; S 6 and 7). The page knows `reduce/1` and `fit-ligand/1` and shows each pipeline's display blocks after the question's own view. A new pipeline needs no page code.
- **Six display block types**: `keyvalue`, `table`, `plot` (a Plotly figure as a plain object), `image` (a result file by role), `text`, `viewer3d` (a `model` and `map_coefficients` pair). The page shows the title and "cannot display this block" for a type it does not know, and carries on (`rapd3.contract.blocks`).
- **A running job uses the same renderer as a finished one**, labelled "in progress, after *step*", from the `summary_partial` that each `job.step` event carries (S 6). A partial is never a result.
- **Only the hub's interface** (R 3, part "Web page"). The page holds no database connection and no Redis connection. People never connect to Redis (components note, section 3).
- **Live updates by Server-Sent Events**, resuming from `Last-Event-ID`. The hub checks each event against the person's groups before sending it (P 3.4).
- **No Node to install or run.** The page is built in CI and put in the wheel. A release build fails if the bundle is missing, and the hub shows a plain message if it is absent at run time (R 5.6).
- **Localhost until sign-in** (P decision 36). Before M2's sign-in, the site is reached only from the hub's machine, or through an SSH tunnel.
- **Visible to staff only during the trial beside RAPD 2** (M5), and shown to users from M6 (ADR 0013).
- **Results cannot be edited** (ADR 0007). The page shows a newer result that supersedes an older one, and keeps both reachable. Notes a person adds are annotations, outside the hash.

## 3. Who uses the site, and for what

| Who | When | What they want to know | Where they start |
|---|---|---|---|
| Beamline staff on shift | During beamtime, on a beamline computer or a laptop | Is processing keeping up on both beamlines? Did anything fail or get lost, and why? Is a machine down? | **Beamline status** |
| The maintainer or rapd3's administrator | Any time | The same, plus each machine's programs and versions, the queue and its holds, joining and removing workers, the ledger's head | Beamline status, then **Pool** |
| A user at the beamline or collecting remotely | During their beamtime | Did my last dataset process? Resolution, completeness, space group? Did DIMPLE place my model, and is there density? | **Their current session**, usually reached from remote's card |
| A user or PI afterwards | Days or months later | Results for a project across beamtimes; files to download; how a result was made | **Active projects**, or a result linked from remote |
| A staff member helping a user | During or after beamtime | What the user sees, plus failures and their reasons | The user's session, opened from beamline status |

Two kinds of visitor matter most: **staff**, who look across everything, and **group members**, who look at their own group's sessions and projects. A person's `staff` flag and memberships come from rapd3's fed records, not from the sign-in token (ADR 0010).

## 4. The pages and how they connect

```mermaid
flowchart LR
  remote["remote's card<br/>(outside rapd3)"] -->|link by dataset or result id| dataset
  status["Beamline status<br/>(staff start)"] --> session
  status --> dataset
  status --> pool
  status --> jobs
  home["My sessions and projects<br/>(user start)"] --> session
  home --> project
  session["Session"] --> dataset
  project["Project"] --> dataset
  project --> result
  dataset["Dataset<br/>(live processing)"] --> result
  result["Result<br/>reduce/1 · fit-ligand/1"] --> result
  pool["Pool"] --> dataset
  jobs["Jobs<br/>(queue, failed, lost)"] --> dataset
```

| Page | Address | Who | First built |
|---|---|---|---|
| Beamline status | `/` for staff, also `/beamlines` | Staff | Built 2026-12-22, ahead of M4; `/` for everyone until sign-in says who is staff |
| Datasets | `/datasets`, also `?beamline=` | Staff | Built 2026-12-22: every dataset with its processing, newest first (at `/` from M1 until then) |
| My sessions and projects | `/` for a user, also `/me` | Users | Built 2026-12-23, seen only where the hub is told whose view to show (section 7) |
| Samples: a group's pucks, the grid, a sheet's upload | `/samples`, `/groups/{id}/samples`, `/groups/{id}/pucks/{name}`, `/groups/{id}/samples/upload` | Everyone, for their groups | Built 2026-12-23 (sample sheet note, sections 7 and 10) |
| Groups | `/groups`, also `?search=` | Everyone: all of them for staff, their own for others | Built 2026-12-23 |
| Group: its members and details | `/groups/{id}` | Members to see, its admins and staff to change | Built 2026-12-23 |
| Users, and one user | `/users`, also `?search=`; `/users/{id}` | Staff | Built 2026-12-23 |
| Sessions | `/sessions`, also `?group_id=` | Staff | Built 2026-12-23, to look at only |
| Session | `/sessions/{id}` | Members, staff | Built 2026-12-23, to look at only; for everyone until sign-in |
| Projects | `/projects`, also `?group_id=` | Staff | Built 2026-12-23, to look at only |
| Project | `/projects/{id}` | Members, staff | Built 2026-12-23, to look at only; for everyone until sign-in |
| Dataset, with its live processing | `/datasets/{id}` | Members, staff | M1 |
| A dataset's integrations compared | `/datasets/{id}/compare` | Members, staff | Built 2026-12-24 |
| Result | `/results/{id}` | Members, staff | M1 (`reduce/1`), M3 (`fit-ligand/1`) |
| Infrastructure | `/infrastructure` | Staff | Built 2026-12-22: what runs where, ahead of the status and pool pages, which will hold the live queue and administration. Since 2026-12-30 each machine is there once, with its name, address and operating system |
| Pool | `/pool` | Staff | M3 (plain), M4 (full) |
| Jobs | `/jobs` | Staff | Built 2026-12-22, to look at only |
| Search | `/search` | Members, staff | After M6 (R 5.6) |

**Ids in addresses are record ids** (ADR 0001). A dataset, session, project or result has the same id in rapd3, in its events, in the outlet's records and in remote. remote can therefore link to `/datasets/{id}` or `/results/{id}` without asking rapd3 anything. These addresses are a public interface, like the events, and are kept stable.

**The dataset page is the centre of the site.** Everything a user follows live hangs off one dataset: the reduction, the DIMPLE fit after it, and later the snapshots, indexing and strategies of phase 2. A result page stands alone so that it can be linked, compared and cited, and it always links back to its dataset.

## 5. What each page shows

### 5.1 Beamline status (staff's start page)

One column per beamline. Each shows:

- **Now:** the current session, by group and session name; the dataset being collected (`dataset.anticipated`, `dataset.collecting`), and the last few datasets, each with its job chain and key figures as they arrive.
- **Behind:** how many jobs are queued and the age of the oldest one, from `job.queued` and `job.started`. This answers "is processing keeping up?"
- **Needs attention:** jobs `failed` or `lost` in the last 24 hours, `job.waiting` with "none can" (no worker can take it, giving each worker's reason), and `signal.refused`.

Across the top runs a single line for the pool: how many workers are busy, idle or gone, with a link to the pool page.

*As built (2026-12-22):* a card for each beamline with its newest eight datasets, each a row with a mark for each pipeline's latest job and what it found; a collection announced but not started; the counts of workers and of jobs waiting; and what needs attention. A job that failed or was lost leaves that list once the same pipeline has answered for the dataset, or is on it again. Datasets of no beamline, such as those given on the command line, have a card of their own, last. The current session and the version changes are not shown yet: sessions are M2's records. The page reads `GET /status`, follows the stream, and reads again a second after events come, so the hub alone decides order and what needs attention.

### 5.2 My sessions and projects (users' start page)

- **During beamtime:** if the person's group has a session running now, it opens directly on that session's page (5.3). This is the usual case for a user who arrives from remote's card.
- **Otherwise:** recent sessions of each of the person's groups, newest first, and the group's active projects, each with its newest results.

Staff who open `/me` see their own groups, if they have any, like anyone else.

### 5.3 Session

The session's datasets, newest first, one row each. Rows update live, so the page can stay open through a beamtime. Each row shows:

- run number, sample (and crystal label, if given), time collected;
- the dataset's state (`anticipated`, `collecting`, `complete`, `withdrawn`), then each job's state as a small chain: `mxi-reduce` → `dimple-refine`;
- the key figures from the standard reduction's summary, as soon as they arrive: space group, resolution (`resolution.d_high`), completeness, CC½ and I/σ(I) in the outer shell. For DIMPLE: R-free after refinement, and the top blob's peak in σ.
- a negative result's reason in words (`Negative.message`), for example "could not index".

A row opens to show more, without leaving the page (decided 2026-12-20, after the mockups):

- **the sample's picture at collection**, from the beamline's sample camera, with the beam's position marked. It comes with the signals (ADR 0024);
- **every integration or processing run on the dataset's data**: the standard reduction, reruns with other settings and other programs. Each shows its pipeline and settings, its state, its headline result and a link to its result page. The run DIMPLE used is marked. The collapsed row shows that run, with a count of the others ("+2");
- **DIMPLE's headline figures**: R-work, R-free and the number of unmodelled blobs, with a link to the result.

The mockup also shows a "Run again with other settings…" button there. It appears only to people who may request jobs (section 13, question 3).

*As built (2026-12-23):* what is known of the session, its datasets as on the datasets page with each one's sample, and its samples in the order of their pucks. Rows do not open yet.

*The timeline (2026-12-24):* the page opens on the session's crystals, newest first, and that list is one click away. A crystal is what was collected between one mount and the next. Each collection shows its picture with the beam's position and a scale bar, its state, its processing and its key figures. A strip at the top shows the whole visit, and a click on it goes to a crystal. The newest 15 crystals come with their collections, and the rest when asked for. A picture opens larger, with the ones before and after it. A kind rapd3 does not process, such as a raster, appears only if it has a picture. The pictures come with the signals (ADR 0024).

*Rows and types (2026-12-30):* each collection is one row across its crystal's card: the picture, its name and type, when and at what angle with how many images, then its results. On a phone the results go below the rest. Six types are told apart: run, multipoint, 4D scan, snapshot, raster, and other. The hub works the type out from the beamline's word for the collection, else from its kind and point, and counts the types of every crystal, so that the strip has them for those not yet read with their collections. One image and a pair are both snapshots: the number of images tells them apart. A dataset without a picture has no word from the beamline, so a 4D scan is then shown as a run. Each type has one colour, on the strip and as a row's edge and faint tint, and is always in words too. The colours are apart from those of states and from each other, also for the colour-blind, in light and dark. A bar on the strip stands for a crystal, which may have several types: it is filled from top to bottom by each type's share of its collections, as most bars are too narrow to divide across. A key below counts each type in the visit.

### 5.4 Dataset, with its live processing

Answers "what happened to this dataset, and what is happening now?"

- **Header:** beamline, session, sample, run number, image range, collection time, the master file's name (not its path), and the dataset's state.
- **Jobs:** each job on the dataset as a card, in the order they ran or will run, with the job it waits for (`waits_for`). A card shows the pipeline, state, worker, attempt, time queued, started and ended, and a reason if it failed, was lost or was cancelled.
- **Running job:** its steps as a list, each ticked as `job.step` arrives with `status` finished, with the time it took. Below them, the question's renderer shows `summary_partial`, labelled "in progress, after integration". After indexing this already shows the cell, space group and fraction indexed; after scaling, the statistics and resolution (S 6).
- **Waiting job:** the reason from `job.waiting`, such as "busy: holding for the best-ranked worker" or "none can: no worker has CCP4".
- **Finished job:** the result's key figures and a link to the result page. A standard reduction's result is also shown in full, inline, so a user does not need a second click for the answer they came for.
- **Other results** of the same dataset, such as a rerun with other settings, below the standard one.

### 5.4a A dataset's integrations compared

*Added 2026-12-24 (ADR 0024).* Reached from the dataset page once it has more than one job for `reduce`. A column for each pipeline, the standard one first, and one more for STARANISO's treatment of an autoPROC result; a row for each figure, overall with the outer shell in brackets. A column fills in as its job runs, in italics until it finishes, and links to its result. Curves by resolution are drawn over each other on one axis, each pipeline keeping its colour. A note above the table says what is not like for like: different limits, an anisotropic cut, outer shells of different widths, different symmetry or images. A line at the top names the best, or says why none is named, with the figures it rests on, and its column is marked; ADR 0024 has the test.

### 5.5 Result

One page for every result, made of four parts in this order:

1. **The question's view** of the summary. This is the page's only code that knows a question (5.6 and 5.7).
2. **The pipeline's display blocks**, in the order the pipeline gave them, each drawn by its type.
3. **Files**, by role (`merged`, `unmerged`, `log`, `model`, `map_coefficients`, `report`, `other` with its label), with size, sha256 and a download link. A `report` (self-contained HTML) opens in a sandboxed frame. The `log` opens as text.
4. **How it was made:** the pipeline and its version, the settings that differ from the defaults (S 8), the programs and their versions, the worker, the times, the inputs (images by master file and range, other results by role and link, project files by name), and who asked, shown by name from the people records, never stored in the result. Then the record hash, the input hash, its place in the ledger, and any result that supersedes it or that it supersedes. A button shows the `rapd3 verify` command to check it.

A negative result has the same four parts. Its question's view leads with the reason, then shows whatever the summary reached: an `could_not_integrate` reduction still has its cell.

### 5.6 The `reduce/1` view

From `Reduce1` and its parts (`rapd3.contract.parts`):

- **Headline:** space group (`cell_symmetry.space_group.symbol`), resolution (`resolution.d_high`) and the rule that set it (for example "CC½ 0.3"), cell with uncertainties.
- **Overall, inner, outer** shells in three columns: completeness, multiplicity, I/σ(I), CC½, Rmeas, Rpim. Anomalous completeness, multiplicity and CCanom when present.
- **Symmetry:** Laue group, reindexing, alternatives with scores, ambiguous screw axes, pseudo-symmetry. These are shown, not ranked by the page.
- **Processing:** images used and rejected (with reasons), fraction indexed, mosaicity with its `definition` (never compared across programs), refined geometry beside the header values, Wilson B, time per step.
- **Resolution estimates** (`resolution.estimates`), and anisotropic limits when present.

mxi-reduce's own blocks then add "Statistics by resolution" (table) and "CC½ by resolution" (plot). The view itself does not draw these, because another reduction pipeline might not send them, and the summary's `statistics.shells` is enough to draw a default table when there are no blocks.

*As built (2026-12-21):* the view draws the shells itself, from `statistics.shells`: a table of every shell figure and plots of CC½, I/σ(I), completeness and the R values against resolution, so every reduction shows the same statistics whatever blocks it sends. The pipeline's blocks follow, drawn as they come. `plot` blocks and the view's plots are drawn as SVG by the site's own renderer of the part of Plotly's figure format they use (scatter traces, linear and log axes, ticks, line shapes); Plotly itself is not yet a dependency.

### 5.7 The `fit-ligand/1` view

From `FitLigand1`:

- **Headline:** R-work and R-free, before → after; resolution; the model's file name and how it was placed (rigid body or molecular replacement, and the program).
- **The free set**, stated plainly because it changes how R-free reads: "reference: copied 5,467 flags from *file*, extended 15,955; indexing checked", or, with `fresh`, the warning "free set not matched to the model" beside R-free (S 4).
- **Blobs** in score order: score, peak (σ), volume (Å³), nearest residues with distances. Selecting a blob centres the 3D viewer on it. An empty list reads "no unmodelled density above the threshold", which is a valid success.
- **No verdict on binding.** The page does not say whether a ligand bound (S 4).

The `viewer3d` block draws the model and maps with the UglyMol component from RAPD 2, fetching the `model` and `map_coefficients` files of the result.

*As built (2026-12-22):* everything but the 3D viewer: a `viewer3d` block says that this page does not draw it yet and points to the files. The view draws the figures, the free set and the blobs from the summary, so dimple-refine's blocks no longer repeat them.

### 5.8 Pool (staff)

One row per worker (`GET /pool/workers`, `worker.ready`, `worker.stopping`, heartbeats):

- name, state (busy, idle, gone), since when, the time of its last heartbeat;
- the pipelines it takes, its rank for each, its holds and minimum priority (ADR 0006);
- what it has: GPU, cores, memory, and the program versions its probes found, with a mark where a version is below the site minimum or changed recently (`pool.versions_changed`);
- its current job: pipeline, dataset (linked), step and time on the step.

Above the table, a line per pipeline: how many workers take it, how many are free, and how many jobs wait for it. Administrator actions (add a worker and show its join token, remove a worker) are on this page, behind a confirmation, and only for staff with the administrator role.

### 5.9 Jobs (staff)

The queue in the order the hub will give jobs out, with priority, `standard`, and the reason each is waiting. Then running jobs, and the last day's failed, lost and cancelled jobs with reasons and attempts. A staff member may cancel a queued or running job from here or from its dataset page, giving a reason, as `POST /jobs/{id}/cancel` already allows.

*As built (2026-12-22):* the three lists, from `GET /queue`. It only shows. Cancelling from a page waits for sign-in, since the record says who cancelled.

### 5.10 Project (M2)

The project's datasets and results across sessions and beamlines, with the project's files (models and free sets, `goes_with`), newest first. Uploading a model or free set is a form on this page (`PUT /projects/{id}/files/{name}`). In phase 2 strategies appear here too.

*As built (2026-12-23):* what is known of the target, the project's files to download, its datasets across sessions and beamlines, and its samples. It only shows: making and editing projects and samples, and uploading files, come with the sample sheet's design and sign-in. *Later that day* these were built, all but sign-in's part.

### 5.11 Groups and users

*Built 2026-12-23.* A group's page lists its members with what each is (PI, group admin, contact), and links to its samples, sessions and projects. Its admins and staff add someone by email there, change roles and remove people, each after a second press. A name is asked for only when rapd3 knows no one by the email. Staff also make, rename and retire groups, and have the same for users. Everyone may correct their own name on "My work". Who may do what is in the people and samples note, section 6.

Where the records live in another system, the page that shows a record also shows what was asked for and still waits, with a button to withdraw it, and what was refused and why, until someone dismisses it.

## 6. Live updates

**One stream per page.** Each page opens one `EventSource` to the hub, filtered on the server to what the page shows: a dataset page to its dataset, a session page to its session, the status page to its beamlines, the pool page to `pool.*` and `worker.*`. The hub drops anything the person's groups do not allow (P 3.4). The browser never filters for access.

**First the state, then the stream.** A page first fetches what it shows, with the event sequence number the state was read at, then opens the stream after that number. Nothing falls between the two. A dropped connection resumes from `Last-Event-ID`, which `EventSource` sends by itself.

**What each event changes:**

| Event | Changes |
|---|---|
| `dataset.anticipated`, `dataset.collecting`, `dataset.complete`, `dataset.withdrawn` | A dataset row appears or changes state |
| `job.queued`, `job.waiting` | A job card appears, or says why it waits |
| `job.started`, `job.step` | Its worker and steps; the partial summary is redrawn |
| `job.finished`, `job.recorded` | The final state; the result is fetched once and drawn in full |
| `job.lost`, `job.cancel` | The card says so, with the reason |
| `worker.ready`, `worker.stopping`, `pool.versions_changed` | Pool rows |
| `signal.refused` | The status page's "needs attention" list |

Events carry the summary, never display blocks or files (S 6), so a finished result is fetched once with `GET /results/{id}`.

**Showing that it is live.** A small mark in the header says "live", "reconnecting" or "offline since 14:02". A page that was offline refetches its state when it reconnects if the hub no longer holds the events it missed.

## 7. Sign-in, and how it shapes the site

**Before sign-in (M1 to M2).** The hub listens only on localhost (P decision 36). The site has one user, who is staff, and shows everything. Staff reach it on the hub's machine or through an SSH tunnel. Nothing in the pages assumes this, so sign-in adds a person rather than changing the pages.

**Sign-in (M2).** The hub signs a person in through the Authenticator's OpenID Connect provider by authorization code with PKCE, as a confidential client (ADR 0010).

**Recommendation: the hub keeps the tokens, and the browser holds only a session cookie.** The cookie is `HttpOnly`, `Secure` and `SameSite=Lax`. The browser never sees an access token. Writing requests (cancel, upload, request a job) also carry a CSRF token. Reasons:
- `EventSource` cannot add an `Authorization` header but sends cookies to its own site, so a cookie is the plain way to sign in a stream.
- No token sits in the browser's storage, where a script could read it.
- The command line and agents keep using bearer tokens from the device flow on the same API, so the hub accepts either.

**What sign-in decides:**
- **Start page:** staff go to beamline status; everyone else to their sessions and projects.
- **What is listed:** a member sees their groups' sessions, projects, datasets and results. A dataset with no session is for staff only (P 3.4).
- **What a stream carries:** checked against the person's groups on the hub, for every event.
- **Actions:** in phase 1, a member may download files and upload project files for their group. Cancelling, pool changes and the jobs page are staff-only. Requesting a new job from the page (R 5.6, "request forms generated from each tool's schema") is held until after M6 (section 12).
- **A link from remote:** a person not yet signed in is sent through sign-in and back to the same address. A person who signs in but whose groups do not include the dataset sees "you do not have access to this dataset", not a blank page.

*Made 2026-12-20, ahead of M2, behind `rapd3 start --sign-in FILE`* (`rapd3.hub.sign_in`), as the maintainer asked: the flow above, with the signature of the ID token checked against the provider's keys (PyJWT). The hub keeps none of the provider's tokens: rapd3 takes only identity, so it makes its own session, kept by the hash of the cookie's key and looked up on every request. Until M2's user records, who may sign in is the settings file's list of subjects. Writes that come with the cookie are checked by `Origin` (or `Sec-Fetch-Site`), on top of `SameSite=Lax`, instead of the CSRF token recommended above: it needs nothing from the page, and a token can be added later if a review asks for one. The command line on the hub's machine sends a key the hub writes to its data folder at each start; the device flow is still M2. With sign-in on, `--listen` serves the whole site over HTTPS on another address (P decision 36, amended 2026-12-20). The page asks `GET /api/v1/me`, shows "Sign in" when no one is, and asks again on any 401 or when its stream drops. Still M2: user records in place of the list, `staff` and groups in `/me`, access by group, and the command line's device flow. *2026-12-23:* the records and the rules for groups exist, but sign-in does not use them yet.

*Made 2026-12-23, ahead of M2: the staff's view and a user's, side by side.* `rapd3.hub.access` holds the rules above. It names each address a member may use, and what decides; an address it does not name is for staff. A person's `staff` flag and memberships are read from their records at each request, and at each batch of events a stream sends. A member may also change their groups' projects and samples, by themselves or by sample sheet. The hub applies the rules only in an app made with `view_as`, a user's id: everyone who reaches that app is answered as that user. It is for development, is refused together with sign-in, and has no option in `rapd3 start`. `scripts/two_views.py` runs two such apps on this machine over one hub of made-up records, with its own MongoDB: `http://127.0.0.1:8751` as staff and `http://127.0.0.1:8752` as a user. Signing in does not use the rules yet: until users are fed, those the settings file lists see everything, as before.

One difference from the table in section 4: `/datasets`, `/sessions` and `/projects` are in a user's menu too, holding only their groups'.

*Made 2026-12-24: a result shared by a link* (ADR 0023). Where the hub knows who asks, the result page has a Share button: its dialog makes a link to view, or to view and download the processed data, and lists and ends those made. The link opens `/shared/{id}`, a page of its own for someone with no account, which has no link to any other.

**Reached from off site.** NE-CAT publishes rapd3's site as it publishes remote: a front (a reverse proxy at NE-CAT's edge) carrying TLS, passing people's requests to the hub's people address. Decision 36 says the hub may leave localhost once sign-in is configured, and this is that case. The workers' address stays separate and is not published (P decision 36, amended 2026-12-14). The host name and the front are NE-CAT's to choose and are kept out of this repository (ADR 0012).

## 8. rapd3's site beside remote

Both show rapd3's results, for different reasons. remote is where a user follows their whole beamtime: sessions, pucks, samples, collection, and processing as one part of it. rapd3's site is where processing itself is shown in full.

| | remote | rapd3's site |
|---|---|---|
| Owned by | NE-CAT's remote team | rapd3 |
| What it is for | The user's beamtime as a whole | Processing: live steps, full results, how each was made, the pool |
| Reads | The outlet's dataset summaries and their stream (ADR 0019) | The hub's HTTP API and its Server-Sent Events |
| A rapd3 result | A compact card: state, key figures, a link | The full result page |
| RAPD 2's results | Beside rapd3's, labelled by system, during the overlap | Never; rapd3 shows only its own (S 10) |
| Staff views | Not for rapd3 | Beamline status, pool, jobs |
| Changes when a pipeline is added | Only if the card should show something new | Nothing: blocks and the question's view |

**What the outlet carries for remote's card** (to agree with remote's developers, P decision 42): the dataset id and the beamline's identifiers that remote matches on (session, master file path, run number); each job's state and pipeline; for a finished result, its id, question, outcome and a few key figures from the summary (for `reduce/1`: space group, resolution, completeness, CC½ in the outer shell; for `fit-ligand/1`: R-free after, the free set's kind, the number of blobs and the top peak); and the addresses `/datasets/{id}` and `/results/{id}` relative to rapd3's published site, which remote's configuration supplies. The card carries no display blocks and no files. Those stay on rapd3's page, so remote never needs to render rapd3's blocks. *Proposed 2026-12-22:* the dataset summary (ADR 0019), matched by the detector's series id.

**Before the outlet exists (before M6).** Users do not see rapd3's results (ADR 0013). Staff use rapd3's site. *2026-12-22:* the outlet is built; this holds until it is switched on for users.

## 9. Technology

**Angular**, as the maintainer suggested and the rebuild note recommended (R 5.6). The reasons hold: the team knows Angular, RAPD 2's UglyMol component and its Plotly use carry over, and Angular in a pip wheel is proven (TensorBoard ships one that way). What made RAPD 2's 36,000 lines large was a component and nine registry edits for every pipeline (R 3.5), not Angular. The one-renderer-per-question rule removes that.

To keep it small:
- A current Angular release, with standalone components, signals for state and the built-in control flow. No NgModules, no NgRx: each page's state is its fetched snapshot plus the events after it, which signals hold well.
- **A TypeScript client generated from the hub's OpenAPI description** in CI, so the page and the hub cannot drift apart unnoticed. The build fails if the generated client differs from the one committed.
- **Plotly** (`plotly.js-dist-min`) for `plot` blocks, loaded only on pages that have one. *As built,* plots are drawn as SVG, with no such dependency.
- **UglyMol** for `viewer3d`, carried over from RAPD 2's component and rewritten against the result's file URLs.
- Plain CSS with a few variables; a small set of components (table, key figures, state badge, job card), not a component library.
- **A size budget** in the Angular build (for example 300 KB for the first load, before Plotly and UglyMol) that fails CI when exceeded.

**Where it lives.** The Angular workspace is at `web/` at the top of the repository, with its own `package.json`. CI builds it and copies the output into the `rapd3` package (for example `rapd3/web/static/`) before building the wheel. Nothing at install or run time needs Node (R 5.1).

**Serving.** The hub serves the built files and sends `index.html` for any page address. **Recommendation:** move the API under `/api/v1/`. Today the API's paths (`/datasets/{id}`, `/results/{id}`) are the paths the pages want, and a page address and an API address must not collide. Doing it before the page exists is cheap: the command line, the agent package and the workers use `rapd3.hub.client`, which would change in one place. The workers' address keeps its own paths. *Done 2026-12-20.*

**Testing.** Component tests for each block type and each question's view, against summaries and blocks taken from the pipelines' test results, including negative ones and a block of an unknown type. A few end-to-end tests (Playwright) in CI against a hub with a test database and a fake worker, covering: a dataset appearing, its steps arriving live, a result drawn in full, a reconnect, and, once sign-in exists, a member who cannot see another group's dataset.

**Look.** Dense and plain, made for reading numbers: figures right-aligned with units in the column header, states shown by word and colour (never colour alone), readable on a beamline laptop and usable on a phone for a quick look. Light and dark follow the browser.

## 10. Wireframes

Figures are examples. Names of groups, samples and people are made up.

Clickable mockups of these pages, which also show the phone layout, are in `figures/web-mockups/` (open `index.html`). `figures/make_web_mockups.py` writes them. Their results use the public insulin test dataset's headline figures (I 2 3, 1.26 Å, R/R-free 0.194/0.202); the shell statistics and everything else are made up to fit.

### 10.1 Beamline status (staff)

```
┌ rapd3 ─────────────────────────────────── Status  Jobs  Pool   ● live   staff ▾ ┐
│ Pool: 5 busy · 2 idle · 0 gone        Queue: 3 waiting, oldest 1 min             │
├──────────────────────────────────────┬───────────────────────────────────────────┤
│ 24-ID-C                              │ 24-ID-E                                   │
│ Session: Example Lab · day 2         │ Session: Another Group · day 1            │
│                                      │                                           │
│ ◉ collecting  run 14  lyso_A3   2:10 │ ◉ anticipated  run 3  xtal_B7             │
│ ▸ run 13  lyso_A2   mxi ⟳ scaling    │ ▸ run 2  xtal_B6  mxi ✓  DIMPLE ⟳ refine  │
│           P 43 21 2 · 1.62 Å so far  │          C 2 · 1.95 Å · 99.1%             │
│ ▸ run 12  lyso_A1   mxi ✓  DIMPLE ✓  │ ▸ run 1  xtal_B5  mxi ✗ could not index   │
│           1.48 Å · 99.8% · Rfree .21 │                                           │
│ ▸ run 11  lyso_A0   mxi ✓  DIMPLE ✓  │                                           │
│           1.55 Å · 99.6% · Rfree .22 │                                           │
├──────────────────────────────────────┴───────────────────────────────────────────┤
│ Needs attention (24 h)                                                           │
│ ✗ failed  dimple-refine  run 8 (24-ID-C)  cell 6% from the model's  10:42  ›     │
│ ⚠ lost    mxi-reduce     run 5 (24-ID-E)  worker gpu-2 stopped; requeued 09:15 › │
│ ⚠ waiting dimple-refine  none can: no worker with CCP4 is joined         ›       │
└──────────────────────────────────────────────────────────────────────────────────┘
```

### 10.2 User's start: their current session

```
┌ rapd3 ──────────────────────────────────────── My sessions  Projects   ● live  ▾ ┐
│ Example Lab · 24-ID-C · session started today 08:00                              │
│ Projects: lysozyme-soaks · kinase-frags                                          │
├──────────────────────────────────────────────────────────────────────────────────┤
│ Run  Sample    Collected  Processing          SG        Res.   Compl.  CC½  Rfree│
│ 14   lyso_A3   10:58      ◉ collecting                                           │
│ 13   lyso_A2   10:51      mxi ⟳ scaling       P 43 21 2 (1.62)                   │
│ 12   lyso_A1   10:44      mxi ✓ DIMPLE ✓      P 43 21 2 1.48   99.8   .61  .214 │
│ 11   lyso_A0   10:37      mxi ✓ DIMPLE ✓      P 43 21 2 1.55   99.6   .58  .221 │
│ 10   lyso_Z9   10:30      mxi ✗ no diffraction                                   │
└──────────────────────────────────────────────────────────────────────────────────┘
   CC½ is the outer shell's. A figure in brackets is in progress.
```

### 10.3 Dataset: live processing

```
┌ rapd3 › Example Lab › session › run 13 ─────────────────────────────── ● live ┐
│ Run 13 · lyso_A2 · 24-ID-C · images 1–3600 · collected 10:51 · complete       │
├───────────────────────────────────────────────────────────────────────────────┤
│ mxi-reduce  (standard)                       ⟳ running on gpu-1 · attempt 1   │
│   ✓ find spots     4 s     ✓ index    2 s   91% indexed                       │
│   ✓ integrate     21 s     ⟳ scale    …                                       │
│   ┌ in progress, after integration ─────────────────────────────────────────┐ │
│   │ P 43 21 2     a 78.9 b 78.9 c 37.1 Å   α β γ 90°                        │ │
│   │ mosaicity 0.08° (xds.reflecting_range_esd)                              │ │
│   └─────────────────────────────────────────────────────────────────────────┘ │
│                                                                               │
│ dimple-refine                               ◌ queued · waits for mxi-reduce   │
│   model: lysozyme_apo.cif · free set: reference (lysozyme_free.mtz)           │
└───────────────────────────────────────────────────────────────────────────────┘
```

### 10.4 Result: an mxi reduction (`reduce/1`)

```
┌ rapd3 › run 12 › mxi-reduce result ─────────────────────────────────────────────┐
│ P 43 21 2 · 1.48 Å (CC½ 0.3) · succeeded 10:45 · 33 s       [⬇ merged] [⬇ all] │
│ a 78.91(2) b 78.91(2) c 37.08(1) Å  α 90 β 90 γ 90°                             │
├─────────────────────────────────────────────────────────────────────────────────┤
│                    Overall      Inner        Outer                              │
│ Resolution (Å)     39.5–1.48    39.5–4.02    1.51–1.48                          │
│ Completeness (%)   99.8         99.4         97.9                               │
│ Multiplicity       12.6         11.9         10.8                               │
│ I/σ(I)             18.2         54.0         1.4                                │
│ CC½                0.999        1.000        0.61                               │
│ Rmeas              0.071        0.031        1.62                               │
├ Symmetry ───────────────────────────────────────────────────────────────────────┤
│ Laue P4/mmm · alternatives P 41 21 2 (screw axes ambiguous)                     │
├ Processing ─────────────────────────────────────────────────────────────────────┤
│ images 1–3600, none rejected · 93% indexed · Wilson B 17.2 Å²                   │
│ distance 200.11 mm (header 200.00) · beam centre 155.2, 163.9 mm                │
├ Statistics by resolution  (block: table) ───────────────────────────────────────┤
│ Low   High  Compl.  Mult.  I/σ   Rmeas  CC½                                     │
│ 39.5  4.02  99.4    11.9   54.0  0.031  1.000   …                               │
├ CC½ by resolution  (block: plot) ───────────────────────────────────────────────┤
│ 1.0 ┤▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▄▄                                                         │
│ 0.3 ┤- - - - - - - - - - - -▀▄- - -                                             │
│     └ 4.0 ─────────── 2.0 ──── 1.48 Å                                           │
├ Files ──────────────────────────────────────────────────────────────────────────┤
│ merged   merged.mtz   2.1 MB   sha256 3f9a…  ⬇                                  │
│ unmerged scaled.mtz  62.0 MB   sha256 b210…  ⬇                                  │
│ log      mxi.log       84 KB   sha256 77c0…  view                               │
├ How it was made ────────────────────────────────────────────────────────────────┤
│ mxi-reduce 0.4.0 · mxi 1.3.5 · worker gpu-1 · asked by: rapd3 (rule            │
│ reduce-when-complete) · settings: defaults                                      │
│ record hash 9c41… · input hash 0e7b… · ledger #1204 · [verify command]          │
└─────────────────────────────────────────────────────────────────────────────────┘
```

A negative reduction keeps the same frame, leading with the reason: "Could not index: 4% of 1,210 spots indexed" (the `message`), then whatever the summary reached, the log, and how it was made.

### 10.5 Result: DIMPLE (`fit-ligand/1`)

```
┌ rapd3 › run 12 › dimple-refine result ──────────────────────────────────────────┐
│ R 0.271 → 0.192 · R-free 0.284 → 0.214 · 1.48 Å · succeeded 10:46 · 14 s        │
│ model lysozyme_apo.cif, placed by rigid body (REFMAC)                           │
│ free set: reference lysozyme_free.mtz — 5,467 copied, 15,955 extended; checked  │
│ built on: mxi-reduce result of run 12 ›                                         │
├──────────────────────────────────────────┬──────────────────────────────────────┤
│ Unmodelled blobs                         │  ┌ Model and maps (block: viewer3d) ┐│
│ #  Score  Peak σ  Vol Å³  Nearest        │  │                                  ││
│ 1▸ 41.0   7.9     88      TRP A62 2.9 Å  │  │   UglyMol, centred on blob 1     ││
│                          ASN A59 3.4 Å   │  │   2mFo–DFc 1.0σ  mFo–DFc ±3.0σ   ││
│ 2  12.4   4.6     31      HOH            │  │                                  ││
│ 3   9.8   4.1     22      ARG A112 3.8 Å │  └──────────────────────────────────┘│
├──────────────────────────────────────────┴──────────────────────────────────────┤
│ No verdict on binding: judge from the density.                                  │
├ Files ──────────────────────────────────────────────────────────────────────────┤
│ model  final.cif  ·  map_coefficients  final.mtz  ·  log  dimple.log            │
├ How it was made ────────────────────────────────────────────────────────────────┤
│ dimple-refine 0.4.0 · DIMPLE 2.6 / CCP4 9 · worker ccp4-1 · rule                │
│ dimple-after-reduce · record hash 5d02… · ledger #1205                          │
└─────────────────────────────────────────────────────────────────────────────────┘
```

With a `fresh` free set, the R-free line reads "R-free 0.214 (free set not matched to the model)".

### 10.6 Pool (staff)

```
┌ rapd3 › Pool ─────────────────────────────────────────────────── ● live  staff ┐
│ mxi-reduce: 3 workers, 1 free, 2 waiting · dimple-refine: 2 workers, 1 free, 0  │
├─────────────────────────────────────────────────────────────────────────────────┤
│ Worker  State  Since   Beat  Takes (rank)               Has            Now      │
│ gpu-1   busy   10:51   2 s   mxi-reduce (1)             GPU · 32 cores run 13 › │
│                                                                    scale 12 s   │
│ gpu-2   gone   09:15   —     mxi-reduce (1)             GPU · 32 cores          │
│ studio  idle   10:46   1 s   mxi-reduce (2), dimple (2) 24 cores                │
│ ccp4-1  busy   10:52   3 s   dimple-refine (1)          16 cores       run 2 ›  │
│                                                                    refine 6 s   │
├ Versions ───────────────────────────────────────────────────────────────────────┤
│ mxi 1.3.5 on gpu-1, studio · DIMPLE 2.6 on ccp4-1, studio ⚠ CCP4 changed 08:02  │
├─────────────────────────────────────────────────────────────────────────────────┤
│ [Add worker…]   (administrators: shows a one-time join token, good for 24 h)    │
└─────────────────────────────────────────────────────────────────────────────────┘
```

## 11. What the hub's API needs for these pages

The API has datasets, jobs, results, files, the pool, the ledger and the event log (`rapd3.hub.api`). The pages need these additions; each belongs with its milestone. *Made 2026-12-20, for M1:* the API under `/api/v1/`; `GET /api/v1/datasets` with `state`, `beamline`, `session_id` and `since`, in pages; `GET /api/v1/datasets/{id}/processing`, which is both the dataset-with-jobs read and the every-job-and-result read below; the `Rapd3-Event-Seq` header on every read; and the stream's `kind` filter. The stream's beamline filter waits for beamline on job events (M2, with session).

| Need | For | Milestone |
|---|---|---|
| The API under `/api/v1/` | Page addresses and API addresses must not collide (section 9) | M1, made |
| `GET /datasets` with filters (beamline, session, state, since) and paging | Status, session and user start pages | M1, made |
| A dataset with its jobs and their results' key figures in one read | Dataset page and rows | M1, made (`/datasets/{id}/processing`) |
| The event sequence number with every read a page starts from | "First the state, then the stream" (section 6) | M1, made (`Rapd3-Event-Seq` header) |
| Stream filters by session, beamline and event kind, beside `job_id` and `dataset_id` | One stream per page | Kind made; beamline and session in M2, with the events that carry them |
| Session id and beamline on dataset and job events | Filtering and placing rows (P 3.4 already plans session and group ids from M2) | M2 |
| `GET /me`: the person, staff flag and groups | Start page, what to list | The person made (2026-12-20); staff flag and groups made 2026-12-23 for the development view, sign-in to follow |
| Sign-in routes and the session cookie, beside bearer tokens | Section 7 | Made 2026-12-20, behind `--sign-in` |
| The group check on every read and on every streamed event | Section 7 | Made 2026-12-23 for the development view, sign-in to follow |
| Sessions, projects and their datasets and results | Session, project and start pages | Made 2026-12-22 and 23 |
| A worker's heartbeat age, pipelines, ranks, holds and current step | Pool page | M3 to M4 |
| The queue in the order jobs will be given out | Jobs page | Made 2026-12-22 (`GET /queue`) |
| Many datasets with their processing in one read | Datasets page, session rows | Made 2026-12-22 (`GET /processing`, with the filters of `GET /datasets`) |
| Every beamline's newest datasets, the workers' and queue's counts, and what needs attention, in one read | Status page | Made 2026-12-22 (`GET /status`) |
| People's names by id, for "asked by" | Result page (names are never in the result, ADR 0007) | M2 |
| Every job and result on a dataset, with its settings and which one DIMPLE used, in one read | Session rows, opened | M1, made (`/datasets/{id}/processing`, `used_by`) |
| A dataset's past events, to show the steps done before the page opened | Dataset page | M1, made (`GET /events?dataset_id=`) |
| A result's job, dataset and place in the ledger, beside the document | Result page | M1, made (`GET /results/{id}/context`) |
| The sample camera's picture at collection, with the beam position | Session rows, opened | Open (section 13) |

## 12. Order of work

The plan gives the page 6 to 8 weeks: 3 to 4 in M1, 1 to 2 in M2, 1 in M3 and 1 in M4 (P section 6).

- **M1:** the Angular workspace, CI build into the wheel, the generated client, the API prefix; a list of recent datasets standing in for beamline status; the dataset page with live steps; the `reduce/1` view with the `keyvalue`, `table`, `plot` and `text` blocks, files and "how it was made". This is the page put aside on 2026-12-13.
- **M2:** sign-in and the session cookie; the user's start page, session and project pages; access on every read and event; project file upload.
- **M3:** the `fit-ligand/1` view, the `viewer3d` block with UglyMol, the `image` block; a plain pool page.
- **M4:** beamline status in full; the pool page in full, with administrator actions; the jobs page.
- **M5:** staff use it through the trial. Faults found are fixed.
- **M6:** published like remote; remote's card links to it; users see it.

**Estimate (inference).** Designing for users from the start, separate start pages, the status page and publishing off site add to the plan's figure. 8 to 11 weeks is more likely than 6 to 8: about a week more in M2 for the user's pages and access, a week more in M4 for the status page, and part of a week in M6 for publishing. This should be weighed when the plan's table is next revised; this note does not change it.

## 13. Open questions

1. **remote's card and its fields.** What the outlet writes for the card, and how remote builds rapd3's address (section 8). To agree with remote's developers when the outlet's shapes are settled (P decision 42). *Needed in M4.* *Proposed 2026-12-22:* the dataset summary (ADR 0019), until remote's developers agree.
2. **The published address and the front.** NE-CAT's host name, certificate and reverse proxy for rapd3's site, kept in the site configuration (ADR 0012). *Needed in M6.*
3. **Requesting jobs from the page.** The plan says the page takes requests, with forms generated from each pipeline's settings schema (R 5.6). This note holds that back until after M6, because the command line and agents already take requests. *Recommendation:* staff-only reruns with changed settings in M4, users after M6.
4. **RAPD 2 beside rapd3 for staff during M5.** M5's comparison is a report (P M5). Should the status page also link a dataset to RAPD 2's result for the same run? It would read RAPD 2's database, which only remote does today. *Recommendation:* no; keep it in the report.
5. **Phase 2.** Snapshots, indexing and strategies (from `rapd3-strategy`) will add questions with their own views and a diffraction image display. The dataset page is laid out so they appear as more job cards, and the session row gains a strategy column. Designed when phase 2 is planned.
6. **The sample picture.** *Decided 2026-12-24:* the beamline says when a picture is written, and the sender sends it with the signals (ADR 0024). It is shown on the session's timeline and on the dataset's page.
7. **Notifications.** Not in phase 1 (ADR 0013). A browser notification when a watched dataset finishes would be a page feature, not a new consumer, and could come cheaply after M6.
