# rapd3: what it does

*Research note, 2026-11-27. Sections 1 to 10 revised 2026-11-28. Written against RAPD 2.2.0 on branch `328-auth0` (commit `d0112f1e`). Companion to `docs/research/rapd3-rebuild.md`, the design note, which asks how rapd3 could be built. This note says what rapd3 should do. The design note was checked against it (section 8) and has since been revised to answer to it.*

*Since 2026-12-20 (ADR 0015):* rapd3 keeps its record in MongoDB, on a single machine too, and a separate outlet writes what NE-CAT's remote system reads (ADRs 0016, 0019). Where this note says SQLite store, PostgreSQL option or shared record, read that. SQLite remains only as the message layer on a single machine.

**What the revision of 2026-11-28 did.** The first version of sections 1 to 10 was written before the maintainer answered its open questions. The answers (section 11) and three further production counts (section 6.3) changed several requirements. Sections 1 to 10 now state the requirements as they stand, with each decision cited as "section 11, decision N". The largest changes: integration that updates during a run is no longer required; one standard pipeline per site answers the collection software while several integration pipelines coexist; structure solution is automatic and must exist before NE-CAT cuts over; the compute pool is mixed; and sample and project information follows the Authenticator project's schemas.

## How to read this document

Four kinds of statement appear and they are kept apart.

- **Decided** marks something the maintainer has settled. It is recorded, not argued. Section 11 is the dated record of the decisions made on 2026-11-27.
- **Verified** statements carry a source. For RAPD 2 the source is the code, cited as `path:line`. For outside projects the source is the project's own documentation, repository, package index or the authors' paper, cited by a key such as [D5] that resolves in section 10.
- **Inference** marks my own reasoning from those sources. It can be wrong.
- **Recommendation** marks a proposal. The maintainer decides.

Limits on the evidence:

- I read the RAPD 2 code for the points that carry the most weight (how integration behaves during a run, what each pipeline writes as its final status, what is sent to the beamline, the cluster reservations) and I queried PyPI, conda-forge and the GitHub API directly. I read the mxi repository's README, release notes and nine of its documents directly.
- The rest of the RAPD 2 inventory and the reading of other facilities' sources was done by helper agents working from primary sources under the same rules, and I have not re-read every page they cite. Where a helper could only see a search-engine excerpt of an owner's page, the item is marked *excerpt only*.
- Several owners' sites refused automated reading on the day: diamond.ac.uk and journals.iucr.org (403), the Max Planck XDS site (certificate error), the GM/CA autoprocessing page (403), JoVE (empty). Papers were read from PubMed Central copies instead. Section 9.2 lists what this leaves unverified.
- Nothing was run. No pipeline, job, database or production system was touched.
- Production usage counts were supplied by the maintainer on 2026-11-27 from one read-only aggregation over the production `results` collection, followed the same day by the three further counts of section 6.3. They are cited as "production count supplied by the maintainer, 2026-11-27" or by section.
- For the revision of 2026-11-28 I read the two Authenticator schema files named in section 3.5 and re-read the RAPD 2 code behind two points: the DIALS pipeline's status values and the analysis pipeline's search against known structures. Nothing else was verified again, and no outside source was re-read for this document.

Short path legend for the web interface, used in sections 3 and 6:

| Short | Path |
|---|---|
| `FE/` | `ui/frontends/apps/frontend/src/app/` |
| `MX/` | `ui/frontends/libs/mx/src/lib/` |
| `BE/` | `ui/backends/backend/src/` |
| `GW` | `ui/backends/backend/src/gateways/client-websocket/client-websocket.gateway.ts` |
| `RS` | `ui/backends/backend/src/results/results.service.ts` |

---

## 1. Summary

*This summary was rewritten on 2026-11-28. It takes in the production counts of section 6.3 and the maintainer's decisions of 2026-11-27, which section 11 records.*

**What rapd3 does (decided).** When it is told that data are ready, rapd3 processes them without being asked again and tells whoever is collecting whether the crystal is good, how to collect it, and then hands over reduced data. Each answer follows the signal that the image file it is about is complete: a snapshot, a pair of snapshots, or a whole run. rapd3 waits for that signal and does not watch a beamline or a disk itself; what sends the signal is a separate program and not part of rapd3's core (section 11, decision 11). For now rapd3 does not process a run while it is still being collected and does not use the detector's live stream; that may change as the processing programs change (decision 12). After the reduced data it checks them (twinning, anomalous signal, radiation damage, and a unit-cell lookup against known structures and common contaminants). Where the project says what the protein is, it then tries to solve the structure and to find the ligand, again without being asked. It keeps a record of the session: what was collected, what was computed, how each result was made, what RAPD advised and what was done with the advice. It can re-run indexing and integration on collected data with changed settings, from the web page or from the command line. It treats a group of datasets as a thing in its own right, with a summary that updates as members arrive. It runs and judges maintained programs and does not contain crystallographic algorithms of its own.

**In what order (decided).** Three stages, used as markings throughout this document.

- *First release*, the core: feedback on snapshots and runs, machine-readable decisions, dataset groups, the record of a session, the copy of sample and project information, and processing on request.
- *Before cut-over*: automatic structure solution, built straight after the core. It is the test of a reference or predicted model against the data ("it solves" or "it does not") and the difference-map step for ligands. NE-CAT switches from RAPD 2 to rapd3 only when this exists, and RAPD 2 is not kept running for structure-solution requests afterwards.
- *Later*: serial data, fragment-screening projects, processing of uploaded outside data, and share links for people outside a group. None of these holds up cut-over. Experimental phasing (SAD) may not be a requirement at all, even later (decision 13).

**Who it tells (decided).** Outside systems that display rapd3's results, such as NE-CAT's remote system, receive enough to show them without rapd3's web page, and can read a shared, permanent record of everything rapd3 has done (section 11, decisions 16 and 17). Four receivers from the first release: the person collecting, through a web page; the collection software, through a small fixed set of machine-readable decisions with a response time that can be relied on; beamline staff watching several users; and AI agents through the existing MCP layer. One pipeline per site is the standard for the collection software, and its result is the answer sent. Any number of integration pipelines may exist beside it, and a group may have more than one run automatically on every dataset; the standard pipeline's job runs first.

**What is new compared with RAPD 2 (verified in section 6).** Five of the things rapd3 is defined by do not exist in RAPD 2 at NE-CAT today:

1. *Decisions returned to the collection software.* The adapter that would write a strategy to the beamline is switched off (`src/sites/necat.yaml:297`; `src/control/controller.py:174-175`). Only summary statistics are published to the remote-access system.
2. *Dataset groups with a running summary.* Merging is a request a person makes after the fact (`src/control/controller.py:1619`).
3. *Samples, projects and provenance as part of the record.* RAPD 2 has no sample record, and a result does not record program versions or exact commands (`src/database/mongodb_adapter.py:884-907`). rapd3 keeps its own copy of sample and project information in the shapes the Authenticator project defines (section 3.5).
4. *Structure solution that RAPD starts itself.* In RAPD 2 molecular replacement and DIMPLE start only when a person asks (`src/control/controller.py:1605-1630`).
5. *Search across sessions, side-by-side comparison, bundle download and image display.* None exists in the web interface.

So rapd3 is not RAPD 2's functions on a simpler platform. About half of its first release is new function (inference).

One thing the first version of this document listed as new has been withdrawn: integration that updates during a run. RAPD 2 does not do it at NE-CAT either. It starts the integrate job on the first frame but waits for the last frame and runs XDS once (`src/pipelines/integrate/pipeline.py:471-517`). The decision therefore takes nothing away from what NE-CAT users see today (inference).

**What the production counts say (maintainer's counts, sections 6.2 and 6.3).**

- RAPD 2's work is overwhelmingly the automatic chain: about 59,000 snapshot results, 11,000 integrations and 10,000 analyses a year, from about 92 groups.
- Work a person asks for is about 2,850 results in 2025 and 3,640 in the part year 2026, which is 3.5% and 4.8% of all results. About 2,000 a year of that is re-integration with changed settings (1,770 and 2,274), more than every other requested pipeline together.
- More than half of all snapshots (52% in 2025, 57% in 2026) end with "could not index". A negative answer is the commonest answer RAPD gives.
- Molecular replacement is requested by more groups (35 in 2026) than merging is (27), and a different integration program is chosen about 500 times a year by up to 28 groups. Both points strained the first version's order of work and both are now settled: structure solution comes before cut-over, and several integration pipelines coexist.

**Where today's timings stand against the targets (section 6.3; the reading is inference).** Snapshot answer under 30 seconds: today 61% of solved snapshots arrive within 30 seconds and 91% within 60. Final data within 2 minutes of the last frame: the best available measure is re-integration on request, which runs on complete data; with NE-CAT's present multi-node reservation its 2026 median is about 80 seconds and 77% finish within 2 minutes. No measurement exists for one machine, which is what rapd3 will use. No timing was supplied for the after-run analysis, and nothing exists to measure for a group summary.

**The integration program will change (decided 2026-11-27).** NE-CAT will probably move to mxi or a similar program as its default integrator. mxi is a new C++ package that reads NXmx data only, can use a GPU, and installs with pip (section 5.3.7). Both NE-CAT beamlines will write NXmx files, and rapd3 starts work when a file is complete. The requirement that follows is that the program behind the core feedback must be replaceable without the receivers noticing. The feedback table and the machine-readable decisions are therefore written in terms of crystallography, not in terms of XDS or mxi.

**Requirements at risk (section 5.3.6).**

1. *The snapshot answer under 30 seconds.* Today it is met for 61% of solved snapshots, and mxi does not help because it calculates no strategy.
2. *Final data within 2 minutes of the last frame, on one machine.* It now depends wholly on how fast the standard tool processes a complete dataset. Today's 77% is reached with up to 96 cores across nodes. mxi's stated times are 37 to 59 seconds for 3,600 frames on its authors' hardware and 183 to 292 seconds for a dense dataset.
3. *A group summary within 2 minutes as groups grow.* Scaling cost rises with the number of members.
4. *A response time the collection software can rely on.* The mixed pool removes the worst case by design, because snapshot machines are given no integrations. Each kind of machine is still finite, so each target is to be measured on the actual pool before it is promised.
5. *mxi as the standard tool.* It is eight weeks old and has 19 production results at NE-CAT.
6. *Structure solution before cut-over.* It lengthens the path to cut-over, it depends on project information being filled in, and RAPD 2's Phaser step has no time limit (`src/plugins/phaser.py:83`).
7. *Things rapd3 depends on but does not own.* Two additions to the Authenticator's sample schema whose approver is not yet named; whether a sample is identified finely enough for the "same sample" grouping rule; and the collection software's half of the decision exchange.

The first version's leading risk, a first integration answer within 60 seconds of a run starting, no longer applies: that target has been withdrawn.

**The design note (section 8).** `docs/research/rapd3-rebuild.md` was written before these requirements. Section 8 records where it held, conflicted or was silent when checked on 2026-11-27. The note was revised on 2026-11-28 to answer to this document, and section 8 now says where each point is handled there.

---

## 2. Who uses it and what each receiver needs

All four receivers are in the first release (decided). The "needs" column is inference from the decisions and from what RAPD 2 gives each today.

| Receiver | What they have in RAPD 2 today (verified) | What they need from rapd3 |
|---|---|---|
| **The person collecting**, at the beamline or remote | A session page whose result list updates live (`MX/services/websocket.service.ts:305-356`; `GW:1422-1483`), with an "AutoClick" option that jumps to each new result (`FE/mainpanel/session-mx/mainpanel-session-mx.component.ts:363-427`). Per-result pages for each pipeline. No statistics for a run until it has finished. | One page that answers, in order: is this crystal usable, how should I collect it, is the data good, is my group complete and, once structure solution exists, does it solve and is the ligand there. Each answer arrives without a request and within the target time. A result is readable without knowing which program produced it. |
| **The collection software** | Nothing is sent to beamline control (`src/sites/necat.yaml:297`). Index and integration summaries are published on Redis channels and written to the remote-access database (`src/sites/site_adapters/necat_remote.py:430-522`, `:564-668`). | A small fixed set of decisions per result: usable or not, recommended strategy, resolution estimate, group completeness. One answer to each, from the site's standard pipeline. A stated deadline for each, and a defined answer when the deadline passes. A way to report back what it did with a decision. |
| **Beamline staff watching several users** | The dashboard shows recent results across all groups to staff (`FE/mainpanel/dashboard/mainpanel-dashboard.component.ts:420-457`), but its live refresh is half built (`GW:1444-1445`). There is no beamline or run status page. A terminal dashboard shows process health (`src/agent/dashboard.py:1-7`). The core team asked for "some readout of the cluster status for admins" (`docs/meetings/core-team/2025_07_10.md:21-24`). | One view across beamlines and users: what is being collected now, what RAPD said about it, which jobs are running on which machine, which kinds of job each machine takes, what failed and why. |
| **AI agents** | 32 MCP tools: read-only QUERY and MONITOR, ADMIN, SUBMIT (re-process, MR, SAD), and local RUN (`src/agent/mcp_server.py:297-729`). Access is enforced server-side per group (`src/agent/ops/authz.py`). | The same record and the same decisions the other receivers see, through the same access rules. The agent surface should be generated from the same descriptions the web page uses, so it never lags (inference). Running pipelines on the local machine is kept, through the worker and the command line (section 11, decision 10). |

One observation about access (verified, from the web-interface inventory). In RAPD 2 the web backend passes the browser's own database query straight to MongoDB and relies on the browser to add the group filter (`GW:286`; `RS:340-349`; `FE/mainpanel/sessions/mainpanel-sessions.component.ts:172-178`). The agent layer enforces the same rules on the server (`docs/adr/0003-agent-enforces-access-control-server-side.md`). rapd3 keeps "only who may see what" (decided), so that rule set should exist once, on the server, for all four receivers.

---

## 3. Capabilities

Each capability carries one of four markings. In sections 3.1 to 3.6 the markings are the maintainer's decisions. In the inventory (section 6) they are my proposals against those decisions.

- **First release**: the core.
- **Before cut-over**: built straight after the core. "Cut-over" in this document means NE-CAT switching from RAPD 2 to rapd3, and NE-CAT does not switch until these capabilities exist (section 11, decision 4).
- **Later**: wanted, but it does not hold up cut-over.
- **Out**: rapd3 will not do it.

### 3.1 Feedback during collection (first release; the core)

"During collection" means while the user is at the beamline collecting, not while a single run is being recorded. rapd3 starts work on a snapshot or a run when it is told that its NXmx file is complete, and for now it does not read the detector's live stream (decided; section 11, decisions 2, 11 and 12).

**Decided.** The moments, what is told and the targets are the maintainer's. The "measured today" column is from the production counts in section 6.3. The two right-hand columns are verified findings about RAPD 2 at NE-CAT and my reading of what is new.

| Moment | What rapd3 tells the receivers | Target | Measured at NE-CAT today (section 6.3) | RAPD 2 at NE-CAT today | What is new for rapd3 |
|---|---|---|---|---|---|
| One or two snapshots | Lattice, likely symmetry, mosaicity, a collection strategy; or a negative answer | Under 30 s | From job creation to the last write of the result: 61% of solved snapshots within 30 s, 91% within 60 s, 98.5% within 120 s. The median is close to 27 s. Of "could not index" answers, 76% to 77% arrive within 30 s. | INDEX runs automatically for each snapshot, and again on both images of a "pair" (`src/control/controller.py:705-738`). It runs Labelit, Dozor, RADDOSE and BEST, with Mosflm strategy as fallback (`src/pipelines/index/pipeline.py:454-474`, `:601-611`). | The strategy as a machine-readable decision. A defined negative answer: more than half of snapshots end in "could not index" (section 6.3), so it is the common case and not the exception. |
| End of a run | Final reduced data, statistics, a usable-or-not verdict | Within 2 min of the last frame | The nearest measure is re-integration on request, which runs on complete data with NE-CAT's multi-node reservation: in 2026 the median is about 80 s, 77% finish within 2 min and 89% within 3 min. Nothing has been measured on one machine. Automatic integration is timed from the first frame, so it includes the collection: its median is about 3 min (2025) and 4 min (2026) from the start of the run. | INTEGRATE starts on the first frame (`controller.py:545-628`), waits for the last frame, then runs XDS once (`integrate/pipeline.py:471-517`, wait logic `:743-769`), then Pointless and Aimless, a resolution cut-off from CC½ and I/σ, files written, status 100 (`integrate/pipeline.py:1118-1150`, `:2159-2185`, `:2351-2424`, `:845`). There is no explicit usable-or-not verdict; there are failure statuses −1 to −5. | The verdict. Meeting the time on one machine, starting only when the file is complete. |
| After a run | Twinning, anomalous signal, radiation damage, and whether the unit cell matches a known structure or a common contaminant | Within 5 min, never delaying the above | No timing count was supplied for ANALYSIS. | ANALYSIS runs automatically after INTEGRATE or MERGE reaches status 100 (`controller.py:1550-1555`): xtriage, Molrep self-rotation, and a cell-based PDB and contaminant search whose matches are then tested with Phaser (`src/pipelines/analysis/pipeline.py:74-80`, `:282-298`, `:488-565`). Anomalous statistics come from the Aimless run inside INTEGRATE. No radiation-damage analysis exists. | Radiation damage. The unit-cell lookup kept here as feedback, with the Phaser test moved out to structure solution (section 11, decision 3). |
| A group gains a dataset | Updated group summary | Within 2 min | Nothing to measure: no automatic summary exists. | Nothing automatic. MERGE runs when a person asks (`controller.py:1619`). | Everything. |

The first version of this table had a fifth row, integration that updates as frames arrive with a first answer within 60 seconds of the run starting. The maintainer withdrew it on 2026-11-27: the extra speed is judged not worth the complication. The research on how other facilities process during collection is kept as background in section 5.3.3.

**Out (decided).**

- Per-image scoring of raster or screening scans. RAPD 2 already ignores those directories (`src/sites/necat.yaml:255-264`); Dozor runs only inside INDEX on snapshots.
- Processing a run while it is being collected, and any use of the live detector stream.

**One standard pipeline per site, several side by side (decided; section 11, decision 1).**

- One pipeline per site is set as the standard for the collection software. Its result is the answer sent.
- Inside rapd3 any number of integration pipelines may exist side by side.
- A group can choose to have more than one integration run automatically on every dataset it collects.
- The standard pipeline's job runs first; a group's extra integrations run after it.

**The integration program must be replaceable (decided, 2026-11-27).** The receivers must not see a difference when the program behind a row of this table changes. Two consequences follow, both recommendations:

- *State the feedback in tool-neutral terms.* A reduction summary is: unit cell; space group with the alternatives considered; the resolution limit and the rule that set it; per-shell and overall completeness, multiplicity, I/σ, Rmeas, Rpim, CC½ and the anomalous equivalents; a mosaicity or profile-width figure; the fraction of spots indexed; and the verdict. Program-specific figures such as XDS's ISa are allowed as labelled extras, never as fields a receiver depends on. RAPD 2 shows why this matters: its mxi result page is the program's own HTML report in a frame (`MX/pipelines/mxi/mxi-643c/mxi-643c.component.html:43-114`), and its xia2 and autoPROC pages are likewise embedded reports, so none of them can be compared with a RAPD integration in the same table.
- *Make the judgement RAPD's, not the program's.* RAPD 2's resolution rule and its recovery from XDS errors live inside the XDS orchestration (`integrate/pipeline.py:1118-1150`, `:1736-1904`, `:2159-2185`). In rapd3 the verdict and the resolution estimate should be computed from the tool-neutral summary by one piece of code, so that two programs given the same data are judged the same way.

**Two recommendations the maintainer has not confirmed.** Both arose from the counts in section 6.3 and are recorded at the end of section 11.

- *State the 2-minute target for a typical dataset.* "Final data within 2 minutes of the last frame" would then be a promise about the usual case, with slower cases expected and reported as slow, not as failures. What counts as typical (number of frames, detector) has still to be said (section 9.1, question 8).
- *A negative answer should say why.* The suggested reasons are: nothing there, too weak, several lattices, or the tool failed. Automated collection needs to tell "move on" from "try again", and RAPD 2's single status of −100 cannot.

### 3.2 Machine-readable decisions for the collection software (first release)

**Decided.** Each result carries a small fixed set of decisions: usable or not, recommended strategy, resolution estimate, group completeness. Response times can be relied on. The decisions sent to the collection software come from the site's standard pipeline and from no other (section 11, decision 1). rapd3 holds the decisions; the Authenticator's sample and project records keep only the ids of results (section 11, decision 9).

**Verified, RAPD 2.** The dormant NE-CAT adapter shows what was once sent: crystal parameters, spot statistics, a BEST strategy (start, width, number of images, exposure, distance, attenuation) and minikappa angles, as Redis keys (`src/sites/site_adapters/necat.py:65-296`). No code calls it. What is live is the remote adapter, which publishes for each INDEX result a status, point group, cell, resolution, mosaicity and the normal and anomalous strategy start, step and image count, and for each INTEGRATE result a status and overall, inner and outer shell statistics (`src/sites/site_adapters/necat_remote.py:430-522`, `:564-668`).

**Verified, elsewhere (section 7.1).** Facilities that run unattended return a short list of values and always define what happens when the processing side cannot answer:

- ESRF MASSIF-1 returns the best position, crystal size, an EDNA/BEST strategy and sometimes a new detector distance. If characterisation fails the workflow falls back to a default collection (180° at 0.2°), and a required-resolution threshold in the request decides whether to collect at all [S1].
- Diamond's X-ray centring result is one record per crystal with fixed field names, and the collection side waits up to a fixed 180 s for it [D4].
- At GM/CA the strategy values are shown to the user, who exports them to a run with a button; that is operator-in-the-loop [G1].

**Recommendation.** Treat a decision as its own small record, separate from the result it was derived from:

| Field | Meaning |
|---|---|
| `kind` | One of the fixed set: `usable`, `strategy`, `resolution`, `group_completeness` |
| `value` | The decision in a fixed shape for that kind (for a strategy: start angle, total range, oscillation width, exposure, transmission, detector distance, expected completeness and multiplicity) |
| `basis` | The result it came from, the pipeline that produced that result, and the rule and thresholds applied |
| `confidence` | `firm` or `none` |
| `reason` | For a negative answer or one of `confidence: none`: why. This is the second unconfirmed recommendation of section 3.1, with one reason added for a deadline that passed |
| `offered_at`, `deadline` | When it was issued and the time it was due |
| `outcome` | What the collection software reported doing: accepted, changed (with the values used), ignored, or unknown |

A decision of `confidence: none` with a reason is a valid answer. It is what the collection software receives when the deadline passes, so it never waits on RAPD. "Could not index" is a different thing: it is a firm `usable: no`, with its reason. The `outcome` field is what makes the record of a session able to say "what the collection software did with them" (decided, section 3.4).

Recommendation: thresholds for `usable` come from the project where it gives them. The Authenticator's project record has a required resolution, an expected unit cell and an expected space group (section 3.5).

Still open (section 9.1, question 2): the exact field list for a strategy, the channel, the deadline for each kind, whether a late answer is wanted after its deadline, and whether the collection software will report an outcome at all.

### 3.3 Dataset groups (first release)

**Decided.** A dataset group is a first-class thing in the first release and can span sessions. Its shape is a set of datasets with a running summary that updates as members arrive. Order of work among the kinds of group: joining many small datasets first, then serial data and fragment screening.

**Decided: how a group comes into being (section 11, decisions 6 and 9).** Three ways, in this order of authority.

1. A group named by the collection software is used as given. The name is declared before collection in an optional field on the Authenticator's sample record. That field does not exist yet.
2. Where no group is named, rapd3 forms groups by a default rule of "same sample".
3. A person can add or remove members afterwards, or make a group by hand. The summary is recalculated and the change is recorded.

Groups formed by the rule or by a person live in rapd3 only. For fragment screening the group comes from the project: one protein, many crystals, each with its ligand.

Open (section 9.1, question 5): whether NE-CAT's sample records identify a sample finely enough for the default rule. A sample record is a puck position, and several crystals on one loop or mesh share it. rapd3 is to record the crystal within a sample itself, from what the collection software sends with the run.

**A correction to one premise (verified).** The maintainer named RAPD 2's `merge` and `mintegrate` as the nearest starting points. `merge` is: it compares every pair of datasets, clusters them and merges the chosen set (`src/pipelines/merge/pipeline.py:526-657`). `mintegrate` is not a multi-dataset pipeline. It runs *one* dataset through RAPD integrate, fast_dp, xia2 and autoPROC in turn and writes a table comparing them (`src/pipelines/mintegrate/pipeline.py:234-262`, `:1112-1135`). It is a forerunner of "several pipelines answer the same question side by side" (section 5.2), which decision 1 now provides directly, and not of joining datasets.

**Verified, what RAPD 2's merge does and does not do.**

- Inputs on the server are unmerged MTZ or `XDS_ASCII.HKL` files, all of one type (`merge/pipeline.py:449-467`).
- Clustering is hierarchical on pairwise intensity correlation, or on unit cell, with a default similarity cut-off of 0.95 (`:651-657`).
- The final step runs Aimless with `scales constant` and `cycles 0`, so the datasets are merged but not scaled together (`:1125-1134`).
- It can be re-run from a previous result at the clustering or cut-off step (`:1556`).
- The UI offers only INTEGRATE and XIA2 results *of the same session* as members (`MX/dialogs/mx-dialog-merge-setup/mx-dialog-merge-setup.component.ts:203-209`), so a group cannot span sessions today.

**Verified, what maintained tools and other facilities do (section 7.2).** All of them need the same thing from each member: unmerged integrated intensities with cell and orientation. None needs a reference model. The automated ones re-run the whole merge when a member arrives; none updates incrementally. Diamond triggers xia2.multiplex after every collection, on all the successful xia2 results so far in a group that the user defined before collection; without a definition the group defaults to the data from one sample [M2]. That is the same pair of rules the maintainer has now chosen. SLS re-merges at fixed member counts and keeps every selection step's result instead of choosing for the user [M7]. No tool publishes a rule for when a group is complete enough; they show completeness and multiplicity and leave the call to a person.

**Recommendation: the model.**

| Part | Content |
|---|---|
| Group | A name, an owner group, a kind (`multi-crystal`, later `serial`, `fragment-campaign`), the project it belongs to where there is one, an optional target (space group, cell, resolution, completeness, multiplicity; the project's expected cell, space group and required resolution are the default), and whether it is open or closed. It is not tied to a session. |
| Membership | A dataset's link to a group, with how it joined (named by the collection software, by the "same sample" rule, or by a person) and its standing: included, excluded by rule (cell outside tolerance, ΔCC½ outlier), excluded by a person, with the reason. |
| Summary | A result like any other, produced by a tool, with the list of members it used. Every summary is kept; the newest is the "running" one. Clusters are child results. |
| Decision | `group_completeness`: completeness and multiplicity against the target, and whether the target is met. |

Three properties make this model carry the later kinds without change (inference). A serial group's members are batches of stills and its summary adds hit rate, indexing rate and the dominant cell (section 7.3). A fragment campaign's members are crystals, each with a ligand, and its summary is counts by stage plus the hit list (section 7.4). In all three, each update is a complete re-computation from the members, which is why the summary is a result and not a field that gets edited.

**Evidence of demand.** MERGE produced 282 results from 26 groups in 2025 and 283 from 27 groups in 2026 (production count supplied by the maintainer, 2026-11-27): steady use by a little under a third of groups. About a fifth of those results were launched and never reported back (57 of 282 in 2025, 59 of 283 in 2026; section 6.3). Two open issues ask for multi-crystal processing with DIALS or xia2.multiplex and neither is started (`docs/open-issues-analysis.md:143-146`, `:415-469`).

**One point of order that is not settled (inference).** The decisions put structure solution "straight after the core" and name joining many small datasets as the first kind of group processing, but they do not say which of the two is built first. Decision 4 says RAPD 2 is not kept running for structure-solution requests after cut-over and does not mention merging requests. If the same holds for merging, which 27 groups use, then joining has to exist by cut-over at the latest (section 9.1, question 13).

### 3.4 The record of a session (first release)

**Decided.** The record contains every session, run, snapshot and dataset group with collection settings; every result with statistics, plots, log and output files; for each result its provenance (programs and versions, exact inputs and settings, which earlier result it was built on); and the decisions RAPD offered and, where known, what the collection software did with them. Provenance is a requirement. A person can search across all their sessions (sample name, date, group, space group, resolution), compare results side by side, download a result, a group or a whole session as one bundle, and share within their group under the existing access rules. A person can mark results, pinning one to carry forward or hiding one as junk, and can see results by project (section 11, decision 10). Share links for people outside the group come later. rapd3 does not store, archive or transfer images; it records where they are and can display one.

**Verified, how far RAPD 2 is from this.**

| Part of the record | RAPD 2 today | Evidence |
|---|---|---|
| Sessions, runs, images, results | Present. A generic `results` document plus a per-pipeline document with parsed results, raw logs and file lists. | `src/database/mongodb_adapter.py:466-494`, `:869-911` |
| Provenance: pipeline | Pipeline type and a hand-maintained pipeline version; the preferences used; `parent_id`; start, end and run time. | `mongodb_adapter.py:884-907`; `src/pipelines/integrate/pipeline.py:397-403` |
| Provenance: programs and versions | Absent. Each pipeline has a `VERSIONS` table that only its `test.py` reads. No RAPD release or commit is stored. | not found in results (helper search) |
| Provenance: exact command and inputs | Not recorded consistently. Present only where a raw log happens to contain it. | not found |
| Decisions offered and their outcome | Absent. | section 3.2 |
| Search across sessions | Sessions can be filtered by support person, and by group name for staff. Nothing searches by sample, space group or resolution. | `FE/mainpanel/sessions/mainpanel-sessions.component.ts:235-259` |
| Compare side by side | A session-wide integration summary table exists but its toggle is commented out. | `FE/mainpanel/session-mx/mainpanel-session-mx.component.ts:371-374` |
| Download | One archive per result. No bundle for a group or a session. | `MX/bars/mx-action-bar/mx-action-bar.component.ts:126-146`; `RS:1379-1452` |
| Share | A read-only link to one result that expires in 7 days and needs no sign-in. | `BE/share/share.service.ts:46-51` |
| Results by project | A project page collects results from several sessions. Its fields cannot be edited there. | `FE/mainpanel/project-mx/mainpanel-project-mx.component.html:37-1014` |
| Marking results | Pin and junk exist. | `MX/bars/mx-action-bar/mx-action-bar.component.ts:200-282` |
| Display an image | Absent. The "image" dialog shows header values only. | `MX/dialogs/dialog-run/dialog-run.component.html:1-160` |

**Verified, how others record provenance (section 7.5).** ISPyB separates the *request* (`ProcessingJob` with key-value parameters and the image sweeps used, flagged automatic or not) from the *execution* (`AutoProcProgram` with command line, programs, status, message, start and end time, environment, and a parent program for chained jobs), and attaches files with a type and a rank [I1]. It has no column for a program version on a processing run. The PDBx/mmCIF `software` category is where a deposition expects program name, version and classification [X3].

**Recommendation: the minimum a result's provenance holds.**

1. The request: who or what asked (automatic rule, person, agent), when, with which settings, on which image ranges of which runs.
2. The execution: the pipeline and its version; RAPD's own version; each external program actually run, with its version as the program reports it and the exact command line; the machine; start and end time; the outcome.
3. The lineage: the result or results it was built on.
4. The inputs' identity: a path and a checksum for each input file that is not a diffraction image, and the image template and range for those that are.

The worker already has to discover programs and versions for the ease-of-use targets (section 5.1), so item 2 costs little once that exists. mxi helps here: each of its files carries a `summary` group listing every step that produced it, with program and time, so that the file itself records how it was made (mxi `docs/output.md`) [MXI].

**An existing bundle to learn from (verified).** RAPD 2 already copies each result's archive into the group's `process/<pipeline>/` directory and appends its hash to a `SHA1SUMS` file (`src/sites/site_adapters/necat_remote.py:233-274`, `:672-698`). GM/CA writes one self-contained HTML summary beside the data (cited in the design note, section 4.6). A session bundle that is the result archives, a checksum list and one readable index file would travel home with the data and need no server (inference).

### 3.5 Samples and projects (first release)

**Decided.**

- rapd3 knows about samples and projects and keeps its own copy of that information.
- A project spans sessions. Its samples are collected over as many sessions as it takes, and everything rapd3 shows by project gathers datasets and results from all of them (decision 14). The Authenticator's records allow this already: a project and a sample each hold a list of session ids (`session_ids` in both schema files). It is not the origin of sample, shipping or puck information.
- Sample and experiment information is exchanged between rapd3 and the systems around it in a common form, not one defined by rapd3 alone (section 11, decision 7).
- That common form is the Authenticator project's sample and project schemas. rapd3's copy uses the same field names and meanings (section 11, decision 8). The Authenticator is the NE-CAT service that keeps users, groups, projects, samples and sessions.
- rapd3 is built so that an adapter can supply the same information at a site that is less integrated, down to a person entering it or a file (decision 7).
- rapd3 has no project editor. It shows results by project from its copy (section 11, decision 10). *Changed 2026-11-28 (plan, section 2), and built 2026-12-23.*

**Verified, RAPD 2.** There is no sample, crystal, protein or ligand collection in RAPD's database adapter. Runs and images carry `sample_id` and `puck_id` references supplied by the beamline (`src/sites/monitors/run_monitors/24-ID-E.py:67-69`). Projects are read from the `projects` collection of the remote-access database (`src/agent/ops/query.py:230-236`), and ADR 0006 names the Authenticator as the keeper of projects (`docs/adr/0006-sign-in-through-auth0-access-stays-in-rapd.md`). The UI can show their `sample_ids`, `protein_seq`, `element` and `ligand` fields but not edit them (`MX/cards/project-card/project-card.component.html:1-110`). A "Group by sample" option on the session page is permanently disabled (`FE/mainpanel/session-mx/mainpanel-session-mx.component.html:28-32`).

**Verified, what the Authenticator's schemas give rapd3.** Read on 2026-11-28 in the Authenticator repository at commit `944e0d0e` (2026-11-23): `src/samples/schemas/sample.schema.ts` and `src/projects/schemas/project.schema.ts`. Field names are as written there.

| Record | Fields rapd3 will use | Notes |
|---|---|---|
| Sample | `sample_name`, `group_id`, `group_name`, `project_id`, `project_name`, `puck_id`, `puck_name`, `puck_pos`, `status`, `status_history`, `session_ids`, `result_ids`, `current`, `conditions`, `comments`, `experiment_mode`, `sample_priority` | One project per sample version. `status` is one of CREATED, LOADED, QUEUED, SKIPPED, SCREENED, COLLECTED or DELETED, and each change is kept with its time. `current` marks the live version of a sample. |
| Project: what the protein is | `project_name`, `group_id`, `group_name`, `protein_seq` (a list of sequences), `pdbs` (a list of reference models), `upload_ids` (uploaded files), `unit_cell` (a, b, c, alpha, beta, gamma), `spacegroup`, `element` (the heavy atom), `ligand` | `spacegroup` is free text; the file declares a space-group enumeration but it is empty. `ligand` is a single text field with the default "none". |
| Project: what is wanted | `collection_type`, `collection_strategy`, `structure_solution_type`, `required_res`, `min_res`, `processingToggle`, `structureSolutionToggle` | The file's enumerations list NATIVE, SAD, MAD and SERIAL as kinds of collection and MR, SAD and MAD as kinds of structure solution; the fields themselves are stored as text. Both switches default to on. |
| Project: settings for automatic collection | `aperture`, `collection_energy`, `det_dist`, `exp_time`, `osc_range`, `osc_start`, `osc_width`, `transmission` | Not RAPD's to act on, but they are what a strategy decision will be compared with. |
| Project: links | `sample_ids`, `session_ids`, `result_ids`, `status` | Results are referred to by MongoDB id. |

This already covers most of what the first version of this section proposed as separate protein and crystal records, and it carries what automatic structure solution needs: a sequence, reference models, an expected cell and space group, the heavy atom, the intended kind of solution and a switch (section 3.6).

**Verified absent: four gaps, and where each missing piece lives (section 11, decisions 8 and 9).**

| Gap in the schemas | Where the missing piece lives |
|---|---|
| No dataset group between project and sample | A group name declared before collection becomes an optional field on the Authenticator's sample. Groups formed by rule or by a person afterwards live in rapd3 (section 3.3). |
| The ligand is one text field on the project, not on the sample, so one protein with a different ligand per crystal cannot be described | A ligand per sample is added to the Authenticator's sample schema and copied by rapd3. |
| A sample is a puck position; there is no identity for several crystals on one loop or mesh | The crystal within a sample is recorded by rapd3 and arrives with the run from the collection software. |
| No place for RAPD's decisions, only the ids of results | Decisions and results live in rapd3. The Authenticator keeps only ids. |

Not yet stated: who must agree to the two additions to the Authenticator's sample schema (section 9.1, question 4).

**Points to watch (inference, except where marked).**

- The schemas are database definitions inside one application, not a published exchange format. "Shared standard" here means shared field names and meanings.
- Samples and projects refer to results by MongoDB id. If rapd3 stops using MongoDB, its result ids must still be storable there.
- Sample records are versioned, so rapd3's copy should say which version it copied and when.
- *Verified absent:* the project has no field for an outside accession such as a UniProt identifier. RAPD 2 fetches a predicted model by UniProt identifier (`src/pipelines/mr/pipeline.py:457-517`), so the "predicted model" half of automatic structure solution has nothing to start from unless `pdbs` may carry such an identifier or a field is added (section 9.1, question 15).
- What rapd3 should do with the two switches, `processingToggle` and `structureSolutionToggle`, has not been stated. The plain reading is that rapd3 honours them (section 9.1, question 16).

**Verified, other standards (section 7.5; background now that the form is decided).**

- ISPyB's chain is Protein (name, acronym, sequence, external identifier) → Crystal (expected space group and cell, size) → BLSample (name, container position, SMILES), with a Ligand table (name, SMILES, library, batch, plate, well) and named sample groups [I1].
- mmCIF describes the protein as an `entity` and a ligand as a non-polymer entity with a chemical component code and SMILES, InChI or InChIKey descriptors [X10][X11].
- NXmx, the image-format standard, requires only a sample name and geometry. It defines no protein or ligand identity [X1].

These remain useful in one place: when the ligand-per-sample field is added, a SMILES string or an InChIKey beside the name is what a later fragment campaign and a ligand-fitting step can use (recommendation).

**Recommendation: two rules for the copy.**

1. Every copied record stores where it came from: the source's own identifier, which version, and when it was copied. rapd3 never edits a record at its source. A person may correct RAPD's copy, and the correction is recorded as such.
2. The same record shapes are filled by whichever adapter the site has: the Authenticator at NE-CAT, a file, or a person typing into a form. Nothing else in rapd3 knows which.

### 3.6 Processing on request, structure solution, and what comes later

**Decided (sections 3.1 to 3.5 and section 11, decisions 1, 3, 4 and 10).**

| Capability | Marking |
|---|---|
| Re-running integration on collected data with changed settings | First release |
| Re-indexing a snapshot on request, narrow, by the same mechanism as re-integration | First release |
| Processing data from the command line | First release |
| Several integration pipelines side by side, on request or automatically for a group that chooses them | First release |
| AI agents running pipelines on the local machine, through the worker and the command line | First release |
| Marking results: pinning one to carry forward, hiding one as junk | First release |
| Automatic structure solution: testing a reference or predicted model from the project and sample information against the data ("it solves" or "it does not"), including the Phaser confirmation of a unit-cell match | Before cut-over |
| The difference-map step for ligands | Before cut-over |
| Experimental phasing (SAD) | Not a requirement, possibly not even later (decision 13) |
| Serial data; fragment-screening projects | Later, after joining many small datasets |
| Uploading and processing outside data as a general service | Later |
| Share links for people outside the group | Later |
| Crystal re-orientation angles for a minikappa goniometer | Out, unless a beamline uses one |

The smaller items (re-indexing, the command line, marking, share links, minikappa, local agent runs) were accepted "for now" and are open to change (decision 10).

**Structure solution is automatic (decided; decision 3).** It is started by rapd3 from the project and sample information, for example a known protein or a reference model, and is not only something a person requests. It stops at "does it solve, is the ligand there" (section 4).

**What "changed settings" covers today (verified).** The re-integration dialog lets a person choose the program; override the space group; set low and high resolution; and choose frames to include, typed as ranges or picked from a per-frame plot (`MX/dialogs/mx-dialog-integrate-setup/mx-dialog-integrate-setup.component.html:44-206`). The launched path accepts one frame range and drops the exclusion list that the command line supports (`src/pipelines/integrate/handler.py:155-168`; open issue #183, `docs/open-issues-analysis.md:373-385`). Everyone can choose INTEGRATE, DIALS or XIA2; staff can also choose AUTOPROC, FASTDP, MINTEGRATE and MXI (`mx-dialog-integrate-setup.component.ts:147-166`).

**What the counts say about these markings (production counts supplied by the maintainer, 2026-11-27; reasoning is inference).**

- *Re-integration on request is the most used requested function by a wide margin.* 1,770 results in 2025 and 2,274 in 2026 had a parent, which is 16% and 21% of all INTEGRATE results (section 6.3). It is first release, and it is the one requested function whose speed matters to many users.
- *Re-indexing on request is rare.* 55 results in 2025 and 13 in 2026 (section 6.3). "Narrow" fits.
- *Choosing another program is part of "changed settings" in practice.* XIA2, DIALS, AUTOPROC and FASTDP together produced 315 results in 2025 and 481 in 2026, and DIALS grew from 26 results and 7 groups to 164 results and 19 groups. xia2 alone was used by 28 of 92 groups in 2025 and 19 of 93 in 2026. Decision 1 keeps this.
- *Structure solution is used by about a third of groups.* MR: 321 results from 33 groups in 2025, 337 from 35 in 2026. DIMPLE: 176 results from 11 groups in 2026, up from 105. This is the demand behind decision 4.
- *SAD does not hold up cut-over, and the counts support that.* 32 results from 5 groups in 2026, 23 of them complete, and 1 FASTEP result. SAD was only made available to users during 2026 (commit `f0390fe2`, 2026-02-12, "Make SAD Live"), so this is a part-year count of a new feature, but it is two orders of magnitude below integration. One consequence should be stated (inference): RAPD 2 is not kept for structure-solution requests after cut-over, so those five groups have no SAD from cut-over until rapd3's SAD is built.

**Not yet stated (section 9.1, question 14).** No target time has been set for automatic structure solution, and no rule for what counts as "it solves".

---

## 4. What rapd3 will not do

**Decided.** Each line is the maintainer's. The right-hand column records what RAPD 2 does in that area today, so that nothing is dropped by accident.

| rapd3 will not | RAPD 2 today (verified) |
|---|---|
| Score raster or screening scans image by image | Already ignores those directories (`src/sites/necat.yaml:255-264`). `src/plugins/distl.py` is imported nowhere. |
| Control the beamline | Sends nothing to beamline control (`necat.yaml:297`). The dormant adapter would have written a collection run (`src/sites/site_adapters/necat.py:177-249`). Offering a strategy as a decision is in; writing it into the collection queue is out. |
| Store, archive or move diffraction images | Does not move images. It does copy result archives to the group's directory (`necat_remote.py:233-274`); that is results, not images, and stays in. |
| Be the origin of sample, shipping or puck information, or edit projects | Receives `sample_id` and `puck_id` from the beamline. rapd3 copies sample and project records from the Authenticator and has no project editor (section 3.5). |
| Process a run while it is being collected, or read the live detector stream (decided 2026-11-27) | At NE-CAT it waits for the last frame (`src/pipelines/integrate/pipeline.py:471-517`). A single 10° preliminary pass exists for other sources only (`:519-550`). |
| Calculate re-orientation angles for a minikappa goniometer, unless a beamline uses one (decided 2026-11-27) | XOalign runs inside index when kappa angles are in the header (`src/pipelines/index/pipeline.py:518-521`). |
| Manage identities | User and group administration is in a separate service; RAPD's Admin page is a placeholder (`FE/mainpanel/admin/mainpanel-admin.component.html:1`). Sign-in moves to Auth0 with access rules staying in RAPD (`docs/adr/0006-sign-in-through-auth0-access-stays-in-rapd.md`). |
| Handle proposals, scheduling or beamtime | Reads sessions from the remote-access system; does not create them. |
| Finish a structure: no model building, full refinement or deposition | SAD optionally runs phenix.autosol model building (`src/pipelines/sad/pipeline.py:430-434`). A request for refinement after MR is open and unstarted (`docs/open-issues-analysis.md:487-499`). Both fall outside this line. Automatic structure solution stops at "it solves" and the difference map for a ligand (section 3.6). |
| Be a general compute system | Launches only its own pipelines. |
| Contain its own crystallographic algorithms | Mostly true already. Exceptions to watch: the merge pipeline's own clustering with cctbx (`src/pipelines/merge/pipeline.py:651-657`, `:821`) and RAPD's resolution rule (`integrate/pipeline.py:2159-2185`). A rule that judges a program's output is judgement, which rapd3 does. Clustering is an algorithm, which rapd3 should hand to a maintained tool (inference). |

One boundary was settled on 2026-11-27 (section 11, decision 3). The PDB and contaminant search that RAPD 2 runs automatically after every integration is split. The unit-cell lookup is feedback about the crystal ("this is lysozyme, not your protein") and stays in the first release. The Phaser test of each match is the first step toward a structure and belongs to structure solution.

---

## 5. Qualities

### 5.1 Ease-of-use targets

**Decided.**

1. `pip install rapd3` on a machine with only Python gives a working system (record, web page, job queue, worker) started by one command. The core requires no MongoDB, Redis, conda, CCTBX, SBGrid or Node on a single machine. *Since 2026-11-30 (decision 19), a pool of more than one machine needs a Redis or Valkey server.*
2. A worker finds the crystallography programs on its machine and reports which pipelines it can run. Missing programs make pipelines unavailable with a clear message; they never stop rapd3 starting.
3. Adding a computer: pip install plus one command with the hub's addresses and the machine's credentials, under five minutes, no edit to a central file. (Since 2026-11-30 the credentials are a Redis user, not an HTTP token: decision 19.)
4. Adding a pipeline: one folder of Python, no web-page code, no database change.

rapd3 may be several pip packages, each installable on its own.

**Decided 2026-11-27 (section 11, decision 5).** The compute pool is mixed. A machine joining it states which kinds of job it takes and what it has (programs, cores, GPU), and jobs go only to machines that take that kind. Machines chosen for snapshots are not given integrations. The machines share storage with the beamlines, so image files are read in place. This fits target 3 as long as the machine states it in its own command or configuration and no central file is edited (inference).

**How far RAPD 2 is from each (verified).**

| Target | RAPD 2 |
|---|---|
| 1 | Needs a conda environment with DIALS and CCTBX, SBGrid for the engines, Redis, MongoDB and a Node-built frontend (`CLAUDE.md`, "Environment"; `install/README.md:12-38`). Every site detector module imports `h5py`, `iotbx` and `dxtbx` through one shared module (`src/detectors/detector_utils.py:41-43`). |
| 2 | Each pipeline has a `check_dependencies` that raises when a program is missing (for example `src/pipelines/dials/pipeline.py:973-984`). Nothing reports availability before a job is sent. |
| 3 | A new machine needs an entry in the site file, a restart of `rapd.control`, a full RAPD install, and then receives work only if it is the first live launcher (`src/launch/rapd_launcher_manager.py:104-108`, `:202-209`). |
| 4 | The FastEP pipeline touched 33 files across three runtimes (design note, section 3.5, verified there). |

**Recommendation: a package split that matches the targets.** The names are placeholders.

| Package | Contains | May depend on | Must not depend on |
|---|---|---|---|
| `rapd3` (core) | The record, the job queue, the web server with the built page inside, the worker, the pipeline runner, the command-line entry point | Pure-Python or wheel-only libraries, including the `redis` client; SQLite from the standard library | conda, CCTBX, dxtbx, MongoDB, Node; a Redis server only for a pool of more than one machine (decision 19) |
| `rapd3-pipelines` | The pipeline folders: thin, each declaring the programs it needs | The core. Optionally `mxi` from PyPI. Small readers such as h5py | Anything not on PyPI as a wheel |
| `rapd3-necat` (a site package) | The NE-CAT sender that reads the beamline's Redis streams and tells the core when data are ready (decision 11), the decision channel back to the collection software, the adapter that copies sample and project records from the Authenticator | The core | — |
| `rapd3-structure` (before cut-over) | The structure-solution pipelines: the model test and the difference map | The core | — |
| Later add-ons | Serial, fragment campaigns | The core | — |

The web page is built in CI and shipped inside the core wheel (section 5.3.4), so "the web page" need not be a separate install unless the maintainer wants a headless core.

### 5.2 Ready for new tools

**Decided.** rapd3 must be ready to incorporate new tools as they become available. The move to mxi makes this concrete: the first new tool is the default integrator. Several integration pipelines coexist; one per site is the standard for the collection software; and a group may have others run automatically on its datasets (section 11, decision 1).

**Verified, what makes adding a tool cheap in projects that add them often (section 5.3.5 has the per-project detail).**

| Property | Who does it |
|---|---|
| Inputs, outputs and parameters declared in one place, checked by schema | EDNA2 tasks (JSON Schema for `inData` and `outData`) [T10]; CWL `CommandLineTool` [T5]; nf-core `meta.yml` [T4]; Galaxy tool XML [T6] |
| Program requirements declared beside the tool | CWL `SoftwareRequirement`; Galaxy `<requirements>`; nf-core `environment.yml` |
| Program version captured on every run | nf-core requires every tool to emit its version; Galaxy `<version_command>` |
| Discovery without editing a central list | Python entry points [T1]; dxtbx format classes and Zocalo wrappers register through entry points [T8][T9] |
| A common result shape | Diamond's parallel pipelines all write the same ISPyB tables, which is what lets SynchWeb show each as a tab [I1][D12] |
| Several tools answering the same question, side by side | Diamond runs fast_dp, xia2 with DIALS, xia2 with XDS, autoPROC and xia2.multiplex per collection (*excerpt only* for the full current list) [D6]; ESRF lists six pipelines per collection and extended ISPyB to compare them [S6]; MAX IV's FragMAXapp runs many processing and refinement combinations per dataset and picks by stated metrics [F4] |

**Verified, RAPD 2.** It has the last property by accident and none of the others. Seven integration pipelines exist (integrate, xia2, dials, autoproc, fastdp, mxi, and mintegrate which runs four of them), each with its own result page, its own final status convention (section 6.2) and its own copy of the life-cycle code. The core team's notes record the wish for the missing properties: "Need a standard for error return" (`docs/meetings/core-team/2025_04_09.md:26`), and an open issue asks for consistent output files across reduction pipelines because MR, merge and SAD each need specific columns (#178, `docs/open-issues-analysis.md:359-371`).

**Decided (2026-11-29): wrappers and pipelines.** Each crystallography program has one *wrapper*, which alone knows how to run that program and read its output; *pipelines* answer questions by using wrappers (decision 15). A new program means a new wrapper; a new way of answering a question with existing programs means a new pipeline and no wrapper. The interface below is the pipeline's.

**Recommendation: the pipeline interface.** A pipeline folder declares five things, and the core does the rest.

1. **The question it answers**, from a short fixed list: `characterise` (snapshots to lattice and strategy), `reduce` (a run to scaled intensities), `assess` (reduced data to twinning, anomalous signal, damage), `combine` (a group's members to a summary). Before cut-over: `solve` (a model tested against the data) and `fit-ligand` (the difference map). The unit-cell lookup against known structures belongs to `assess`, and its Phaser confirmation to `solve` (section 11, decision 3). The questions are also the natural "kinds of job" that a machine says it takes (decision 5).
2. **Its inputs and settings**, as a schema. The request form on the web page and the agent's tool definition are generated from it.
3. **The programs it needs**, taken from the wrappers it uses; each wrapper declares its program with a probe: a command that prints a version, and optionally a minimum version. The worker runs the probes at start and reports the answers. This single mechanism gives target 2 (availability), the provenance requirement (versions) and routing (which worker can run what).
4. **What it can use if present**: a GPU, a number of cores. mxi's `--gpu` is the first case (`src/pipelines/mxi/pipeline.py:271-272`).
5. **Its result in the common shape for that question**, plus display blocks for anything extra, plus the files it produced.

Because the receivers read only the common shape, replacing XDS by mxi behind `reduce` changes nothing they see, and running both on the same run gives two results that sit in one comparison table. Which tool's result is *the* answer for decisions is a per-site setting (decided: section 11, decision 1). The others are recorded as alternatives, and the standard tool's job runs first.

### 5.3 Feasibility checks

#### 5.3.1 What pip can install today

**Verified** on 2026-11-27 from the PyPI JSON API and the conda-forge API [P1][P2], the DIALS installation page [P3] and the fast_dp and DIMPLE READMEs [P4][P5].

| Package | PyPI | conda-forge | Own installer | Verdict |
|---|---|---|---|---|
| cctbx (`cctbx-base`) | 2025.11 (2025-12-22), binary wheels for Linux, macOS, Windows, about 70 to 80 MB each | 2026.10 (2026-11-06) | — | Installable with pip, but PyPI is a year behind conda-forge |
| dxtbx | 3.0.4.1 (2020-08-14), source only, stale | 3.31.0 (2026-11-04) | With DIALS | Not installable with pip in any current form |
| DIALS | 0.0.1 (2019-05-28), source only, a placeholder | 3.31.0 (2026-11-04) | Graphical, shell and archive installers; the installation page does not mention pip or conda | conda or own installer only |
| xia2 | 0.6.0 (2019-05-28), source only, stale | 3.31.0 (2026-11-04) | With DIALS | conda or DIALS installer only |
| fast_dp | 2.0 (2026-03-04), pure-Python wheel | 1.7 (2025-04-22) | — | pip installs the script, but its README states it depends on XDS, CCP4 and CCTBX and tells the user to install it with `libtbx.pip` inside a CCTBX environment |
| DIMPLE | The PyPI name `dimple` belongs to an unrelated project (0.2.0, 2022) | Not present | Part of the CCP4 suite; needs CCP4 installed | CCP4 only. `pip install dimple` installs something else |
| mxi | 1.3.4 (2026-11-26), wheels for Linux x86-64 and ARM64, macOS ARM64, Windows; `mxi-cuda` wheels for Linux | Not present | Release archives with a single `mxi` binary | Installable with pip; no CCTBX or DIALS needed |
| XDS, CCP4 | Not present | Not present | Their own distributions under their own licences | Must already be on the machine |

**Inference.**

- Target 1 is feasible only if the core imports none of these. That is a design rule, not a difficulty.
- A pipelines package cannot name DIALS, xia2 or dxtbx as pip dependencies. They have to be programs the worker *finds*, which is exactly target 2.
- mxi is the one reduction program that pip can install. With it, `pip install` of rapd3 and mxi would give a system that can actually reduce NXmx data on a machine with only Python. That is a stronger version of target 1 than the maintainer asked for, and it is available only because of the planned change of integrator.
- A licence note for the maintainer to check, not legal advice: the mxi wheels declare a licence expression that includes GPL-2.0-or-later, because the released builds link FFTW; mxi's own source is BSD-3-Clause [MXI]. RAPD running mxi as a separate program is the ordinary arrangement.

#### 5.3.2 Reading image headers without CCTBX

**Verified, what RAPD 2 reads.**

| Format | RAPD 2 modules | How the header is read today |
|---|---|---|
| Pilatus and Eiger mini-CBF | `src/detectors/dectris/dectris_pilatus6m.py`, `dectris_eiger16m.py`, `dectris_eiger2_16m.py`, `dectris_eiger9m.py` and their site wrappers | Regular expressions over the text header: already pure Python (`dectris_pilatus6m.py:95`, `:184`; `dectris_eiger16m.py:92`) |
| Eiger HDF5 master | Same modules | Converted to CBF first by the external `eiger2cbf` program (`src/utils/convert_hdf5_cbf.py:191`), or a generic h5py walk (`src/detectors/detector_utils.py:501-519`) |
| ADSC SMV `.img` | `src/detectors/adsc/adsc_q315.py` | Regular expressions (`:162`, `:223`) |
| MAR and Rayonix CCD | `src/detectors/mar/mar.py`, `rayonix/*.py` | `struct` plus `iotbx.detectors.detectorbase` (`mar.py:6`, `:10`) |
| Rigaku R-AXIS | `src/detectors/rigaku/raxis.py` | `iotbx.detectors.raxis` (`:48`) |

Two facts reduce the problem. In production at NE-CAT the controller does not read headers at all: the beamline's stream record already carries the header fields plus session, sample and puck identifiers (`src/control/controller.py:442-482`, `:562`). And every site detector module pulls in CCTBX only through one shared import (`detector_utils.py:41-43`), not because its own parsing needs it.

**Verified, maintained pip-installable readers [H1–H6].**

| Library | Version, licence | Covers | Note |
|---|---|---|---|
| FabIO | 2026.6.0, MIT, wheels for all platforms | CBF including the Pilatus header convention, ADSC SMV, MarCCD, Eiger image data | Has compiled extensions but no CCTBX. Its Eiger reader returns images, not the instrument metadata |
| h5py | 3.16.0, BSD-3-Clause, wheels | Any HDF5, so an Eiger or NXmx master | The metadata fields are documented by DECTRIS and by the NXmx definition |
| hdf5plugin | 7.1.0, MIT | The compression filters Eiger data use | Probably not needed to read scalar header fields; not confirmed |
| nxmx | 0.0.8, BSD-3-Clause, pure-Python wheel | NXmx metadata | Depends on h5py, pint, scipy; maintainer not verified |
| pycbf | 0.9.6.7 (May 2025), LGPL | Full CBF | A binding to a C library; no wheel yet for the newest Python |

DECTRIS publishes the mini-CBF header as a specification with a reference Python implementation, and states that keyword order and position are not fixed and that beamline-supplied values are passed through unchecked [H7].

**Inference.** A core with no CCTBX needs four small readers: mini-CBF (about 50 to 100 lines; RAPD 2's own regular expressions are the starting point), SMV (about 40 lines), MarCCD (one `struct` unpack at a fixed offset) and NXmx through h5py. Both NE-CAT beamlines will write NXmx (section 11, decision 2), so NXmx through h5py is the main path there, and h5py is already one of mxi's own dependencies. The mini-CBF reader matters for data already collected and for other sites. The work is in tolerance of site variations, not in parsing.

#### 5.3.3 Background, not a requirement: integration that updates while a run is being collected

**Status.** The first version of this document treated this as a requirement with a 60-second target. The maintainer withdrew it on 2026-11-27 (section 11, decision 2): rapd3 starts when the NXmx file is complete and does not use the detector stream. The research is kept because it shows what was given up, what it would cost to add later, and why the 2-minute target is harder without it.

**Verified.**

- **RAPD 2 does not do this at NE-CAT** (section 3.1).
- **No maintained program integrates rotation data incrementally out of the box.** XDS has a keyword, `SECONDS=`, which its documentation describes as the longest time XDS will wait for an image to appear; a positive value forces a single job [L1]. DIALS documents per-image spot finding for feedback, not streaming integration [L2]. fast_dp's README does not describe running during collection [P4].
- **Three facilities do it, each with its own wrapper around XDS.**
  - GM/CA re-starts processing from the first image each time a sweep, generally 10°, has been recorded, and shows intermediate resolution, completeness, I/σ, Rmerge, Rpim and CC½. In its published example (Pilatus3 6M, 209 s collection) intermediate results appeared at 74 s, 141 s and 213 s, and the final result at 279 s, which is 70 s after collection ended [G1].
  - SLS runs three staged XDS passes on growing portions of the run. For a 360° dataset at 0.1° and 0.1 s per frame, the first 180° is processed on average 80 s before collection ends, and the full chain takes under 6 minutes, on 24-core nodes, two to four per beamline [P1s].
  - ESRF's current pipelines page says its fast pipeline starts when collection starts and the others when it stops [S6].
- **Elsewhere processing starts at the end.** Diamond starts xia2 once the last image is on disk and treats moving indexing and integration into collection time as a possible future workflow [L3]. SSRL starts when a run of ten or more images has completed [SS1]. This is the arrangement rapd3 now takes.
- **mxi** states its purpose as processing fast enough to keep up with current detectors and to return results while the crystal is still on the goniometer (README). Its documents describe no mode that follows a run as it is written. It can restrict processing to part of a scan (`mxi import --image-range`, `mxi integrate --first-image/--last-image`, in its `docs/commands.md`), and `mxi process` can pick up from any intermediate file [MXI].

**Inference.**

- Where it exists, "updates as frames arrive" is a bespoke build in the form *re-run on a growing range*. Leaving it out removes a build of that kind from rapd3 and removes the question of reading files that are still being written.
- The price is paid at the end of the run. GM/CA's 70 seconds after the last frame was reached because work was already under way when collection ended. rapd3 starts from nothing when the file is complete, so "final data within 2 minutes of the last frame" depends wholly on how fast the standard tool processes a complete dataset on one machine (section 5.3.6).
- If the maintainer later wants it back, the route with mxi would be repeated runs on a growing image range. Whether an NXmx master file and its data files can be read while the detector is still writing them at NE-CAT was never verified, and no longer needs to be.

#### 5.3.4 Shipping the web page inside a pip package

**Verified [W1–W8].** This is routine. JupyterLab, Notebook, MLflow, Apache Airflow, Prefect and Gradio all build their JavaScript in CI and include the output directory in the wheel through their build configuration; the Python server then serves those files. Prefect's server serves the bundle as a single-page app with a fallback to `index.html` and rewrites a base-path placeholder at start-up. MLflow's server shows a plain message when the bundle is missing, explaining that this usually means a source install. TensorBoard ships an Angular front end in a wheel-only release, so Angular specifically is proven this way.

**Inference.** Target 1's "no Node" holds for anyone who installs a wheel. Node is needed only by whoever builds a release. Three details to copy: fail the release build if the bundle is absent; show a clear message at run time if it is missing; stamp the bundle with the package version so page and server cannot drift apart.

#### 5.3.5 The tool interface in other projects

**Verified [T1–T10].**

| System | How a tool declares inputs and outputs | How requirements are declared | How it is discovered |
|---|---|---|---|
| Python entry points; pluggy | Host defines hook specifications; plug-ins implement them | — | Installed packages advertise themselves; no central list |
| nf-core modules | Input and output channels plus a `meta.yml` | `environment.yml` and a container; every tool must emit its version | Directory convention |
| Galaxy | `<inputs>`, `<outputs>`, a command template | `<requirements>` with package and version; `<version_command>` | Not verified |
| Common Workflow Language | Typed `inputs` and `outputs` | `SoftwareRequirement` with package and version | Document given to the runner |
| Zocalo (Diamond) | A wrapper turns a message into a command line and the output back into a message | Site configuration | Entry-point groups |
| EDNA2 (ESRF) | JSON in, JSON out, optionally checked against JSON Schema before and after the run; both written to a managed work directory | Per-site task configuration | Python classes |
| dxtbx | Format classes | — | Entry point or directory |

The properties drawn from these are in section 5.2. Nothing here is hard to build; the cost is in holding to it for every pipeline.

#### 5.3.6 Are the target times realistic on one machine?

**Verified timings.** Published or stated by the owners; hardware as they give it.

| Program or facility | Task | Data | Hardware | Time | Source |
|---|---|---|---|---|---|
| RAPD 2 index | Snapshot index and strategy | Not stated | 6 tasks × 2 cores on the NE-CAT cluster | 26 to 27 s (a code comment, one observation) | `src/sites/cluster/necat.py:126-128` |
| RAPD 2 index, measured | The same, from job creation to the last write of the result | 22,782 automatic solved results, 2026 | NE-CAT cluster | 61% within 30 s; 92% within 60 s | section 6.3 |
| RAPD 2 integrate, measured | Re-integration on request, on complete data, from job creation to the last write | 2,043 results, 2026 | NE-CAT cluster, multi-node reservation | Median about 80 s; 77% within 120 s | section 6.3 |
| NSLS-II AMX | EDNA characterisation including two exposures | Eiger X 9M | Not stated | 15 s | [N1] |
| ESRF MASSIF-1 | EDNA characterisation step of the workflow | Pilatus | Not stated | 25 s mean | [S1] |
| fast_dp | Full reduction | Any size, as its README puts it | Diamond cluster with parallel file store | Typically up to two minutes | [P4] |
| fast_dp at GM/CA | Full reduction | 900 images, Pilatus3 6M | 2 to 6 workstations of 12 to 24 cores | 123 s | [G1] |
| GM/CA incremental XDS | First intermediate; final | 209 s collection, Pilatus3 6M | Same class | 74 s; 70 s after the last frame | [G1] |
| SLS | Full chain to xtriage | 360°, 0.1°, Eiger 16M | 24-core nodes, 2 to 4 per beamline | Under 6 min | [P1s] |
| ESRF autoprocessing (2012) | Last image to results in the database | 1,128 collections | Not stated | 330 s mean, 228 s median | [S4] |
| Diamond xia2 then xia2.multiplex | End of collection to group merge complete | 410 datasets in one visit | Diamond cluster | Median 222.5 s | [M2] |
| Diamond DIMPLE | End of collection to difference map | Same | Same | Median 352 s | [M2] |
| DIMPLE | Its own run | — | — | About 3 min, 3 to 10 with MR | [P5] |
| mxi | Images to scaled data | 3,600 frames, Eiger2 XE 16M (insulin) | Apple M4 Max laptop with GPU | 36.6 s wall, 3 min 42 s CPU | mxi `docs/review.md` |
| mxi | Same chain | 3,600 frames, Eiger 16M | "a MacBook" | 59 s | mxi `docs/review.md` |
| mxi | Integration step alone | 3,600 insulin images | Two-socket Xeon with an L40S GPU | 27 s (38 s before an allocator change) | mxi `RELEASE_NOTES.md`, 1.3.2 |
| mxi | Whole chain, a dense dataset (ferritin) | Not stated | 32 threads and an RTX 4060 | 182.6 s with GPU; 291.9 s on CPU only | mxi `docs/gpu.md` |

No wall-clock figures were found in primary sources for XDS on an Eiger 16M against core count, for DIALS or xia2 alone, for autoPROC, for xia2.multiplex alone, or for Labelit, Mosflm and BEST individually.

**Verified, NE-CAT's current allocation.** INTEGRATE reserves four tasks of 24 cores; the previous setting, twelve tasks of eight, is left as a comment (`src/sites/cluster/necat.py:130-133`). Alternative integrators get one task of 48 cores or six of eight (`:134-146`). So RAPD 2 integration at NE-CAT uses up to 96 cores, spread by a site-edited XDS script across nodes.

**Inference: each target on one machine, with today's measured figure beside it.** The measured column is from section 6.3 and is the time from job creation to the last write of the result at NE-CAT, so it includes queueing and launching.

| Target | Measured at NE-CAT today | With XDS-era tools | With mxi | Verdict |
|---|---|---|---|---|
| Snapshot answer under 30 s | 61% of solved snapshots within 30 s, 91% within 60 s, 98.5% within 120 s; median close to 27 s. "Could not index": 76% to 77% within 30 s, and about 2.5% take two to three minutes, which looks like a time limit being reached | RAPD 2's own code comment says 26 to 27 s on 12 cores, and the measured median agrees. Others report 15 to 25 s | mxi does not calculate a strategy; this row stays with Labelit, Mosflm, BEST and RADDOSE, or their replacements | **At risk.** Meeting it dependably needs roughly a halving of today's time for the slower half of snapshots. Machines kept for snapshots remove queueing behind integrations but not the run time itself. |
| Final data within 2 min of the last frame | Re-integration on request, on complete data with up to 96 cores across nodes: 2026 median about 80 s, 77% within 2 min, 89% within 3 min, 96% within 5 min. Nothing measured on one machine | Published figures of 70 to 123 s come from several machines and fast storage | 37 to 59 s stated for 3,600 frames; but 183 to 292 s for a dense dataset | **At risk for large or dense datasets.** Processing starts only when the file is complete (section 5.3.3), so the whole of the 2 minutes is processing time on one machine. RAPD 2's method does not meet it on one machine. With mxi it is plausible for ordinary datasets and unproven on NE-CAT hardware and data. This is why the recommendation to state the target for a typical dataset was made (section 3.1). |
| Twinning, anomalous signal, damage, unit-cell lookup within 5 min | No timing count supplied for ANALYSIS | xtriage is quick. RAPD 2's analysis also runs Phaser on each cell match, which the core team recorded as blocking the cluster (`docs/meetings/core-team/2025_07_10.md:21-24`) and which has no time-out (`src/plugins/phaser.py:83`) | `mxi triage` reports twinning and anisotropy from the scaled data without Phenix | **Comfortable**, now that the Phaser test has moved to structure solution (section 11, decision 3). The cell lookup itself is a query to an outside web service in RAPD 2 (`src/plugins/pdbquery.py:64`, `:381-427`), so it needs a time limit of its own. |
| Group summary within 2 min | Nothing to measure | Diamond's median is 222.5 s including the member's own reduction | `mxi combine`, `symmetry`, `scale` and `correlation` exist; no timings for many crystals are published | **At risk as groups grow.** Scaling cost rises with members. State the target for a group size. |

The first version of this table had a row for a first integration answer within 60 seconds of the run starting. That target has been withdrawn (section 5.3.3). For the record, today the median wait from the start of a run to any statistics is about 3 minutes in 2025 and about 4 minutes in 2026.

**A risk the targets share: a response time that can be relied on (decided in part; the rest is inference).** "Can be relied on" is a stronger promise than a typical time. With one job per machine and no scheduler, a snapshot that arrives while every machine is integrating would wait. RAPD 2 avoids this with a separate Slurm partition for indexing (`src/sites/cluster/necat.py:65-92`). The maintainer has now decided the equivalent for rapd3 (section 11, decision 5):

- The pool is mixed. Some machines are chosen for snapshots and some for mxi.
- A machine joining the pool states which kinds of job it takes and what it has (programs, cores, GPU). Jobs are sent only to machines that take that kind.
- Snapshot machines are not given integrations, so snapshots do not queue behind them.
- The machines share storage with the beamlines, so image files are read in place.
- Each timing target is to be measured on the actual pool before it is promised to the collection software.

What remains at risk (inference): each kind of machine is finite, so two runs that finish close together still queue on the machines that take integrations, and a group's extra integrations and automatic structure solution add load to the same pool. The standard pipeline's job running first (decision 1) and the deadline behaviour of section 3.2 are what keep a late answer an answer. About 59,000 snapshots and 11,000 runs a year across two beamlines is a modest average rate, but collection is bursty and automated collection will make it more so. How many machines of each kind there will be is still open (section 9.1, question 1).

#### 5.3.7 mxi as the default integrator

**Verified from the mxi repository and PyPI on 2026-11-27 [MXI].**

| Question | Finding |
|---|---|
| What it is | A new C++ package that takes NXmx data from images to scaled, unmerged intensities: spot finding, indexing, refinement, integration, symmetry, scaling, clustering of many crystals, and a twinning report. It states that it contains no DIALS code, follows DIALS's methods, and reads and writes DIALS's files so that any step can be swapped for DIALS's. |
| Repository | Public at `github.com/APS-24ID/mxi`. Created 2026-10-02; last push 2026-11-26; release 1.3.4 on 2026-11-26. |
| Licence | Source BSD-3-Clause. Released builds include FFTW and are distributed under the GPL's terms. |
| Install | `pip install mxi` (first published to PyPI with 1.3.4), or `mxi-cuda` for NVIDIA GPUs on Linux, or an archive holding a single binary. PyPI metadata requires Python 3.10 or later; the README names 3.12 to 3.14 as the versions for which every dependency has a wheel. Python dependencies: numpy, scipy, msgpack, gemmi, h5py, hdf5plugin, matplotlib. |
| Input | NXmx only. CBF must be converted first with a separate tool. |
| How it runs | Subcommands of one program (`mxi import`, `find`, `index`, `refine`, `integrate`, `symmetry`, `scale`, `export`, `merge`), or `mxi process` for the first eight in turn. Each writes one `.rflx` file (HDF5) that carries the experiment, the reflections and a summary of every step so far. `mxi report` writes HTML. |
| GPU | Optional, for spot finding and profile fitting: CUDA 12 with an NVIDIA driver of 525 or later, or Metal on Apple silicon. It runs on CPU alone. |
| Many crystals | `mxi combine` joins separately processed datasets; `mxi symmetry` resolves them to one setting; `mxi scale` scales them together; `mxi correlation --write-clusters` finds clusters and writes each for separate scaling, with an HTML report. |
| After-run analysis | `mxi triage`: intensity moments, L test, twin laws, anisotropy. |
| During collection | No mode described. Partial ranges can be selected. Not needed since section 11, decision 2. |
| Strategy from snapshots | None. |
| Machine-readable results | Inside the `.rflx` file's `summary` group and through `mxi show`; no separate JSON file. |
| In RAPD 2 | A pipeline exists (`src/pipelines/mxi/`, created 2026-10-26, status "development"). It runs the steps in turn and returns an unmerged MTZ and the HTML report; merging is currently disabled (`src/pipelines/mxi/README.md`). It is offered to staff only in the re-integration dialog. Production: 19 results from 2 groups in 2026, 16 complete (production count supplied by the maintainer, 2026-11-27). |

**Inference: consequences.**

1. *For the target times.* mxi turns the end-of-run target from at-risk to plausible for ordinary datasets. That matters more now that processing starts only when the file is complete (section 11, decision 2). It does nothing for the snapshot target.
2. *For a core free of CCTBX.* mxi needs no CCTBX and installs with pip. It removes the strongest reason the first version of the design note had for carrying dxtbx and a locked conda environment.
3. *For dataset groups.* mxi covers the first of the coming tasks (joining many small datasets) with the same program that does the reduction, and its output is what xia2.multiplex would also accept after conversion. That makes "members hand over unmerged intensities in one format" easy to hold to.
4. *For the after-run row.* `mxi triage` can provide the twinning part within seconds of scaling.
5. *For risk.* The project is eight weeks old, has had frequent releases, and has 19 production results at NE-CAT. Its review document has a section on what is not there yet, and it keeps an open-issues document (`docs/outstanding.md`). Making it the default before it has a production record is a schedule risk that the replaceable-tool rule exists to contain: the XDS-based reduction should remain available as a second tool behind the same question, and shadow comparison of the two on real runs is the evidence for switching (the design note's comparison harness, its section 8.2, serves this). Decision 1 makes the arrangement the rule: the standard pipeline is a per-site setting, so changing it is a setting and not a rebuild.
6. *Snapshots and runs go to different programs.* Both NE-CAT beamlines will write NXmx (section 11, decision 2), and mxi reads it for runs. Snapshots still need a strategy program. Whether Labelit, Mosflm and BEST can read NE-CAT's NXmx snapshots without a conversion step was not verified (section 9.1, question 3).

#### 5.3.8 A job queue with nothing else to install

**Verified [Q1–Q6].** No pip-only library offers "a worker on another machine joins with an address and a token, with no central edit" without bringing a separate service. Huey's SQLite storage needs no server but its workers must share the file. Dask workers join with an address alone and secure the link with TLS certificates. RQ, Celery and Dramatiq need Redis or RabbitMQ; Procrastinate needs PostgreSQL. Prefect's server runs on SQLite by default and its workers poll over HTTP, but it brings a whole workflow product. GitLab Runner is the model for the join itself: a token created centrally, a worker that stores its own configuration and polls over HTTP.

**Inference.** Target 3 is met by owning a small jobs table behind the web server and having workers poll it over HTTP, which is what the design note recommends (its section 6.4). The difference the requirements make is that the table must work on SQLite, because target 1 excludes a database server from the default install. The decisions of 2026-11-27 add two things to that table: each job has a kind and goes only to a machine that takes that kind (decision 5), and a group's extra integrations wait for the standard pipeline's job (decision 1).

---

## 6. The RAPD 2 inventory

### 6.1 What a person can do with RAPD 2 today

**How to read the table.** "Automatic" means RAPD starts it when data arrive; "on request" means a person or an agent asks. The usage column holds the maintainer's counts as *results / results with status 100 / distinct groups* for 2025 and for 2026 to 27 November (production count supplied by the maintainer, 2026-11-27), followed by what the further counts of section 6.3 add. A dash means no count was supplied for that capability; I have not guessed any. Section 6.2 explains why "status 100" does not mean the same thing for every pipeline.

The marking column is my proposal against the maintainer's decisions, including those of section 11: **FR** first release; **BC** before cut-over (structure solution); **L** later; **OUT**. Where section 11 settles a row, the decision number is given as "d1" to "d10". No row is left for the maintainer to decide; the points still open are in section 9.1.

#### A. Feedback during collection

| # | Capability | Where | Automatic or on request | Evidence of demand or disuse | Production usage | Marking |
|---|---|---|---|---|---|---|
| A1 | From one snapshot: lattice, symmetry, mosaicity, resolution, dose, and a BEST or Mosflm strategy, normal and anomalous | `src/pipelines/index/pipeline.py:454-474`, `:1877-1967`; view `MX/pipelines/index/index-b334/index-b334.component.html:195-534` | Automatic per snapshot (`src/control/controller.py:705-728`) | Core. Last behaviour change 2026-10-26 (`b3dced40`, Mosflm fallback). CI: `test-index` | 2025: 59,249 / 27,450 / 92. 2026: 53,758 / 22,790 / 91. Includes A2 and B1. Section 6.3: "could not index" 30,686 (52%) and 30,898 (57%); started and never finished 1,113 and 70. Solved answers within 30 s: 61%; within 60 s: 91% | FR |
| A2 | From a pair of snapshots: the same, using both images | `controller.py:732-738`, `:1150-1215` | Automatic when two consecutive snapshots are both named as a pair | — | Counted within A1; not separable from the counts given | FR |
| A3 | Per-image spot table for a snapshot that will not index | Dozor inside index (`index/pipeline.py:454-474`); view `index-b334.component.html` | Automatic | More than half of snapshots end this way (section 6.3) | Counted within A1 | FR as part of A1, and the basis for saying why a negative answer is negative. Raster scoring is OUT |
| A4 | Crystal re-orientation angles when the goniometer has a minikappa | XOalign inside index (`index/pipeline.py:518-521`) | Automatic when kappa angles are in the header | Dormant write-back method exists (`src/sites/site_adapters/necat.py:151-175`) | — | OUT, unless a beamline uses one (d10) |
| A5 | Reduced data for a run: cell, space group, statistics by shell, plots, MTZ and scalepack files, an archive | `src/pipelines/integrate/pipeline.py:471-517`, `:2187-2242`, `:2351-2424`; view `MX/pipelines/integrate/integrate-bd11/` | Automatic on the first frame of a run (`controller.py:545-628`); waits for the last frame at NE-CAT | Core. Last behaviour change 2026-05-01. CI: `test-integrate` | 2025: 11,271 / 9,820 / 92. 2026: 10,687 / 9,737 / 93. Includes B2. Section 6.3: failed 688 (6.1%) and 523 (4.9%), nearly all where XDS fails; started and never finished 763 and 427 | FR, started when the file is complete (d2) and produced by the site's standard pipeline (d1) |
| A6 | Statistics *during* a run | Wedge code never called (`integrate/pipeline.py:1262`); a single 10° preliminary pass for non-NE-CAT sources only (`:519-550`) | — | The earlier design note listed it as a RAPD strength; not true at NE-CAT | None: does not run | OUT (d2). Background in section 5.3.3 |
| A7 | After a run: twinning verdict, Patterson and self-rotation, xtriage summary | `src/pipelines/analysis/pipeline.py:74-80`; view `MX/pipelines/analysis/analysis-f068/` | Automatic after A5 or B6 reaches status 100 (`controller.py:1550-1555`) | Open request for more twinning detail (#107, `docs/open-issues-analysis.md:152`). No CI job | 2025: 10,054 / 7,590 / 89. 2026: 9,562 / 9,556 / 93. Includes A8. Section 6.3: 2,423 left at status 50 in 2025, none in 2026 | FR |
| A8a | After a run: does the unit cell match a known structure or a common contaminant (lookup only) | `analysis/pipeline.py:488-544`; `src/plugins/pdbquery.py:381-427`, `:664-699` | Automatic, same job as A7 | Reported to miss thaumatin (#257, `open-issues-analysis.md:599-611`). The lookup is a query to an outside web service (`pdbquery.py:64`) | Counted within A7 | FR, as an after-run check (d3) |
| A8b | After a run: each cell match tested with Phaser | `analysis/pipeline.py:559-565`, `:586-655` | Automatic, same job as A7 | Phaser has no time-out (`src/plugins/phaser.py:83`). Long Phaser jobs blocked the cluster (`docs/meetings/core-team/2025_07_10.md:21-24`) | Counted within A7 | BC, as part of structure solution (d3) |
| A9 | Radiation-damage analysis | — | — | Not present | None | FR (new) |
| A10 | Results appear on the web page as they are produced; the page can jump to each new one | `MX/services/websocket.service.ts:305-356`; `GW:1422-1483`; `FE/mainpanel/session-mx/mainpanel-session-mx.component.ts:363-427` | Automatic | Core | — | FR |
| A11 | Index and integration summaries published to the remote-access system | `src/sites/site_adapters/necat_remote.py:430-522`, `:564-668` | Automatic on every saved result (`controller.py:1543-1545`) | Live | — | FR, as the decisions channel (section 3.2) |
| A12 | A strategy written to the beamline's collection software | `src/sites/site_adapters/necat.py:125-249` | — | Switched off (`src/sites/necat.yaml:297`; `controller.py:174-175`); no callers | None: does not run | FR as a decision offered. Writing into the collection queue is OUT |
| A13 | Result archive copied to the group's processing directory with a checksum | `necat_remote.py:233-274`, `:672-698` | Automatic for every result with archive files | FASTEP results are not handled (`necat_remote.py:202-231`) | — | FR ("hands over reduced data") |

#### B. Processing on request

| # | Capability | Where | Evidence of demand or disuse | Production usage | Marking |
|---|---|---|---|---|---|
| B1 | Re-index a snapshot with a space group or a different strategy program | `MX/dialogs/mx-dialog-index-setup/mx-dialog-index-setup.component.html:44-232`; `controller.py:1609` | Ten further settings are present in the dialog but commented out (`.html:59-115`, `:233-281`). "Plan to release reindex and reintegrate to users" (`docs/meetings/core-team/2025_03_19.md:34`) | INDEX results with a parent: 55 in 2025, 13 in 2026 (section 6.3) | FR, narrow, by the same mechanism as B2 (d10) |
| B2 | Re-integrate a run with a space group, resolution limits or chosen frames | `MX/dialogs/mx-dialog-integrate-setup/`; `src/pipelines/integrate/handler.py:155-168` | "reprocessing is in!" (`2025_03_19.md:8`). Frame exclusion wanted and dropped by the launched path (#183) | INTEGRATE results with a parent: 1,770 (15.7%) in 2025, 2,274 (21.3%) in 2026. The most used requested function. 2026: median about 80 s, 77% within 2 min (section 6.3) | FR |
| B3 | Re-integrate with xia2 | `src/pipelines/xia2/pipeline.py:218-235`; view embeds the xia2 report | xia2 failures leave no result (#138). Last behaviour change 2026-03-06 | 2025: 222 / 0 / 28. 2026: 224 / 0 / 19. Every one ends at status 99, this pipeline's own "finished" (section 6.3) | FR as a further integration pipeline beside the standard one (d1). Which further pipelines are wrapped first is not decided |
| B4 | Re-integrate with DIALS, optionally looking for two lattices | `src/pipelines/dials/pipeline.py:204-325` | Marked experimental (`:33`). Finished runs shown as running at status 89 (#249). Actively changed January to October 2026 | 2025: 26 / 10 / 7. 2026: 164 / 0 / 19. In 2026: 81 at status 91 (the export of the unmerged MTZ failed, `dials/pipeline.py:622-624`), 21 at 89, 29 at −10, 28 at 1 (section 6.3) | FR as a further integration pipeline, same note as B3 (d1) |
| B5 | Re-integrate with autoPROC, fast_dp or mxi (staff only) | `src/pipelines/autoproc/`, `fastdp/`, `mxi/`; `mx-dialog-integrate-setup.component.ts:147-166` | autoPROC fails a dependency check (#235). "Do we want to have FastDP, DIALS, autoPROC" (`2025_07_10.md:37`) | AUTOPROC 2025: 53 / 0 / 3; 2026: 53 / 0 / 9; 29 and 14 of these never reported back. FASTDP 2025: 14 / 0 / 4; 2026: 40 / 0 / 6. MXI 2026: 19 / 16 / 2; the other 3 at −2 (section 6.3) | mxi: FR, as the probable standard pipeline at NE-CAT. autoPROC, fast_dp: further pipelines the interface allows (d1); not needed for the first release unless one is chosen as the XDS-based second pipeline |
| B6 | Merge several datasets of one session: cluster, choose, merge | `src/pipelines/merge/pipeline.py:526-657`, `:1125-1134`; `MX/dialogs/mx-dialog-merge-setup/` | Two open requests for multi-crystal processing (#233, #251). Options partly exposed (#209). No CI job | 2025: 282 / 210 / 26. 2026: 283 / 223 / 27. 57 and 59 of these never reported back (section 6.3) | FR as the first processing for dataset groups (d6 for how groups form) |
| B7 | Run one dataset through four integrators and compare them (staff only) | `src/pipelines/mintegrate/pipeline.py:234-262`, `:1112-1135` | Status "development". Not a multi-dataset pipeline | 2026: 28 / 0 / 3 | Not carried over as a pipeline. Several integration pipelines on one dataset (d1) with the comparison view (C8) do the same thing |
| B8 | Molecular replacement with a PDB entry, an uploaded model or an AlphaFold model by UniProt identifier | `src/pipelines/mr/pipeline.py:457-538`; `MX/dialogs/mx-dialog-mr-setup/` | Result display reported as unintelligible (#256). Multiple ensembles requested (#204). Long Phaser jobs blocked the cluster (`2025_07_10.md:21-24`). The space group set in the dialog is dropped (`mx-dialog-mr-setup.component.ts:344-354`) | 2025: 321 / 289 / 33. 2026: 337 / 309 / 35. 30 and 22 of these never reported back (section 6.3) | BC. Started automatically from the project's information, and also on request (d3, d4) |
| B9 | Difference map and list of unmodelled density from a known model (DIMPLE) | `src/pipelines/dimple/pipeline.py:309-357` | Thumbnails stored and never shown (#194). No CI job | 2025: 105 / 105 / 13. 2026: 176 / 176 / 11 | BC, as the difference-map step for ligands (d4) |
| B10 | Experimental phasing with SHELX, optional AutoSol building | `src/pipelines/sad/pipeline.py:310-434` | Made available February 2026. No CI job | 2026: 32 / 23 / 5; 7 at status 60 and 2 at 1 (section 6.3) | L; does not hold up cut-over (d4) |
| B11 | Fast phasing scan over space groups and site counts (FastEP) | `src/pipelines/fastep/pipeline.py:254-315` | Merged October 2026 | 2026: 1 / 1 / 1 | L, with B10 |
| B12 | Upload a search model and reuse the group's earlier uploads | `MX/components/upload/upload.component.ts:55-128`; `BE/services/upload/upload.service.ts:54-179` | Virus-scan result is not acted on (`upload.service.ts:73-88`) | — | BC as an input to B8, taken from the project: the Authenticator's project record holds reference models and uploaded files (section 3.5). Whether rapd3 also takes an upload of its own is not stated |
| B13 | Upload outside diffraction or reflection data | — | No page, dialog or command exists. Agent equivalents await decisions (#260, #261) | None | L (decided) |
| B14 | Process a dataset directly from the command line | `src/pipelines/*/commandline.py` | The path the agent's local RUN tools use (`src/agent/ops/run.py`) | — | FR (d10) |

#### C. The record

| # | Capability | Where | Evidence of demand or disuse | Production usage | Marking |
|---|---|---|---|---|---|
| C1 | List sessions, newest first, filtered by support person or group name; open one | `FE/mainpanel/sessions/mainpanel-sessions.component.html:26-131` | Group scoping done in the browser | — | FR, with real search |
| C2 | A session's results as Snaps and Runs, grouped by run, sorted, with failed, re-processed, pinned and junked marked | `FE/mainpanel/session-mx/mainpanel-session-mx.component.html:98-341` | "Group by sample" disabled | — | FR |
| C3 | A result page per pipeline: statistics, plots, expandable logs, raw JSON | `MX/pipelines/*/` | One hand-written page per pipeline; several views commented out | — | FR, generated from the common shape |
| C4 | Run and image header details for a result | `MX/dialogs/dialog-run/dialog-run.component.html:1-160` | — | — | FR |
| C5 | Display a diffraction image | — | Not present | None | FR (new; decided) |
| C6 | Download one result as an archive | `MX/bars/mx-action-bar/mx-action-bar.component.ts:126-146`; `RS:1379-1452` | The only download form | — | FR, plus group and session bundles (new) |
| C7 | Share one result by a read-only link valid for 7 days, no sign-in | `BE/share/share.service.ts:46-105` | Links for FASTDP and MERGE results lead nowhere (`FE/app.routes.ts:89-125`) | — | L (d10). Sharing within a group under the access rules is FR |
| C8 | Compare integrations across a session in one table | `MX/reports/integration-summary/integration-summary.component.ts:78` | Unreachable: toggle commented out (`mainpanel-session-mx.component.ts:371-374`) | None: unreachable | FR (decided: compare side by side). It is also where a group's several integrations of one dataset are compared (d1) |
| C9 | Projects: collect results from several sessions under a name, with protein, ligand and sample fields; act on them from the project page | `FE/mainpanel/project-mx/mainpanel-project-mx.component.html:37-1014`; `GW:477-511`, `:1151-1175` | "New Project" button on the projects page is dead; fields cannot be edited; Remove has no handler. Roadmap item in April 2025 (`2025_04_24.md:26-29`) | — | Replaced by the Authenticator's projects (d8, d10). FR as a read-only view of results by project, from rapd3's copy; no project editor |
| C10 | Pin or junk a result | `mx-action-bar.component.ts:200-282` | — | — | FR (d10) |
| C11 | View a model and maps in 3D | `MX/components/uglymol/` | — | — | BC, with B8 and B9 |
| C12 | Search across sessions by sample, space group or resolution | — | Not present | None | FR (new; decided) |
| C13 | Provenance of a result | Partial (section 3.4) | Record model unsettled across five open issues (`open-issues-analysis.md:105`, `:167-173`) | — | FR (decided: a requirement) |
| C14 | Old results stay viewable | MongoDB | — | — | FR (carried over); in RAPD 2's own database, kept read-only, never imported (decision 26) |

#### D. Staff, agents and operations

| # | Capability | Where | Evidence of demand or disuse | Production usage | Marking |
|---|---|---|---|---|---|
| D1 | Staff see every group's recent results, sessions and projects | `FE/mainpanel/dashboard/mainpanel-dashboard.component.ts:420-457` | Live refresh half built (`GW:1444-1445`) | — | FR |
| D2 | Staff send a request's result to a chosen session | `MX/selects/target-session-field.component.html:1-29`; ADR 0005 | Added 2026-11-11 | — | FR |
| D3 | See which RAPD processes are alive | `src/agent/dashboard.py`; `src/utils/overwatch.py`; `rapd_admin_processes` (`src/agent/mcp_server.py:444`) | Admin readout requested (`2025_07_10.md:21-24`). No web page | — | FR, as the pool view: each machine, the kinds of job it takes, what it has and what it is running (d5) |
| D4 | Agents read sessions, runs, images and results | `mcp_server.py:311-434` | In use | — | FR |
| D5 | Agents submit re-processing, MR and SAD jobs, with allow-list, dry-run and confirm | `mcp_server.py:502-609` | DIALS, DIMPLE, MERGE, FASTEP not reachable (`src/agent/ops/command_builders.py:22`) | — | FR for re-processing; BC for MR and the difference map; L for SAD |
| D6 | Agents run pipelines locally | `mcp_server.py:648-729` | Local only, never remote | — | FR: kept, through the worker and the command line (d10) |
| D7 | One-command connection of Claude to RAPD | `src/agent/connect.py` | Recently completed | — | FR (carried over) |
| D8 | Sign in; see only your groups' data | `BE/auth/auth.controller.ts:45-94`; `src/agent/ops/authz.py`; ADR 0006 | Moving to Auth0 | — | FR (access rules only) |
| D9 | Administer users and groups | Placeholder page | Lives in a separate service | — | OUT |
| D10 | Jobs placed on a Slurm cluster | `src/launch/launcher_adapters/slurm.py`; `src/sites/cluster/necat.py` | — | — | OUT (decided: no Slurm). Replaced by the mixed pool (d5) |
| D11 | Scaffold a new pipeline, plugin or detector | `src/generators/` | — | — | Replaced by ease-of-use target 4 |
| D12 | Other sites and detectors: fifteen site detector modules; older site definitions for SER-CAT and others | `src/sites/detectors/`; `src/sites/sercat*.py` | Only YAML sites load today (`src/utils/site.py:232-251`): NE-CAT and the test site | — | L (NE-CAT first; decided). NE-CAT itself moves to NXmx (d2) |
| D13 | Maintenance scripts: move a session to another group, gather a session's archives, prune results | `src/utils/change_session_group.py`, `get_archives.py`, `prune_results.py` | Failed and never-launched jobs clutter the record (#206) | — | Session bundle is FR; the rest L |

### 6.2 What the production counts do and do not show

The counts are the maintainer's (production count supplied by the maintainer, 2026-11-27). The reading of the code is verified; the conclusions are inference.

**Which pipelines start by themselves.** Only three: INDEX for each snapshot and each pair; INTEGRATE on the first frame of a run; and ANALYSIS after an INTEGRATE or MERGE result reaches status 100 (`src/control/controller.py:545-628`, `:705-738`, `:1550-1555`). Every other pipeline starts only from a request (`controller.py:1605-1630`). INDEX and INTEGRATE can also be requested, so their totals mix automatic and requested runs. The count of results with a parent in section 6.3 separates them.

A consistency check supports this. If ANALYSIS runs once for each completed INTEGRATE and MERGE, 2025 should show about 9,820 + 210 = 10,030 analyses and 2026 about 9,737 + 223 = 9,960. The counts are 10,054 and 9,562.

**What the totals mean.**

| Kind | Pipelines | Results per year | Meaning |
|---|---|---|---|
| Automatic | INDEX, INTEGRATE and ANALYSIS, less the INDEX and INTEGRATE results that have a parent | About 78,700 in 2025 and 71,700 in the part year 2026 | How much was collected |
| On request, same pipelines | INDEX and INTEGRATE results that have a parent (section 6.3) | 1,825 in 2025; 2,287 in 2026 | Re-processing with changed settings |
| On request, other pipelines | All others | 1,023 in 2025; 1,357 in 2026 | How often a person wanted more than reduction |

Requested work is about 3.5% of all results in 2025 and 4.8% in 2026 (2,848 of 81,597 and 3,644 of 75,364). The first version of this section said "under 2%", because the first counts could not separate re-integration on request from automatic integration. The count of results with a parent did, and found about 2,000 re-integrations a year. An ANALYSIS that follows a requested re-integration is counted as automatic here, because nobody asked for it separately. For requested pipelines the "distinct groups" column is the better measure of demand, because one group can make many requests.

**Why fewer than half of INDEX results have status 100.** The index pipeline writes exactly three status values: 1 when it starts (`src/pipelines/index/pipeline.py:189`, `:410`), 100 when Labelit produced a solution (`:1806-1807`), and −100 when Labelit failed, with the comment "so it can be greyed out in the GUI" (`:1827-1829`, repeated at `:1970-1971`). A value of 101 appears only inside a block that is commented out. A request made from the web page creates the record with status 0 before anything runs (`MX/dialogs/mx-dialog-index-setup/mx-dialog-index-setup.component.ts:161`). So an INDEX record that is not at 100 is one of three things:

- −100: the pipeline ran to the end and Labelit could not index the image;
- 1: the pipeline started and never reported back (killed, timed out, crashed, or lost on the way);
- 0: requested and never started.

The code cannot say how the 54% to 58% divides among these. The count by status value in section 6.3 does. Almost all of it is −100: 30,686 of 59,249 results in 2025 (51.8%) and 30,898 of 53,758 in 2026 (57.5%). Status 1 accounts for 1,113 and 70. The three values add up to the totals, so no result was left at status 0. In the code −100 is a completed run with a negative answer. A snapshot with no diffraction, ice, salt or several lattices should produce that answer, and for the person collecting it is as useful as a strategy. *It should not be read as a failure rate.*

For rapd3 this matters more than as a statistic. "Could not index" is the most common outcome of the most common job, so it must be a first-class decision (`usable: no`, with the reason and the spot table), not an error state.

**Why XIA2, AUTOPROC, FASTDP and MINTEGRATE show no status 100.** These four pipelines never write 100. Their last status assignment is 99 (`src/pipelines/xia2/pipeline.py:289`; `autoproc/pipeline.py:629`; `fastdp/pipeline.py:310`; `mintegrate/pipeline.py:269`), with −1 on failure. Zero is a recording convention, not a failure rate. Three consequences follow from the code:

- Their success rate cannot be read from the first counts. Section 6.3 gives part of it: every XIA2 result ends at 99 (222 and 224), while 29 of 53 AUTOPROC results in 2025 and 14 of 53 in 2026 were left at status 1, launched and never reported back.
- The dashboard draws any value from 2 to 99 as a progress bar and reserves the tick for 100 (`FE/mainpanel/dashboard/mainpanel-dashboard.component.html:119-152`), so a finished xia2 run appears to be at "99% complete" for ever. This is inference from the template; I did not run the page.
- ANALYSIS never follows them, because its trigger needs the command to be INTEGRATE or MERGE and the status to be 100 (`controller.py:1550-1555`).

**Why DIALS shows 10 of 26 in 2025 and 0 of 164 in 2026.** The code does not settle this. The DIALS pipeline does write 100, but only if the status is still exactly 1 when it finishes (`src/pipelines/dials/pipeline.py:962-963`). Anything that changes the status on the way prevents it: the indexing sanity check sets 89 and stops (`:351`, `:462`); every failed command sets a value, including late optional steps whose failure the code elsewhere treats as survivable (export failures set 91 or 92, a failed report sets −12 or −6; `:603-633`, `:641-646`). The pipeline was changed repeatedly between January and April 2026 (space-group handling, two-lattice mode, the status 89 path), and an open issue says finished runs are shown as running at 89 (#249). A recording difference and a real failure rate are both possible. Section 6.3 shows which. In 2026 the usual end value was 91 (81 of 164), with 21 at 89, 29 at −10 and 28 at 1. Status 91 is what the pipeline's `dials_failure_status` returns when the `dials.export` step that writes the unmerged MTZ fails or leaves no file (`dials/pipeline.py:553-555`, `:589-591`, `:622-624`). So about half of the 2026 DIALS runs scaled and merged their data and then stopped at that export. Why the export fails was not investigated (section 9.1, question 9).

**Other points in the counts.**

- ANALYSIS completed in 75% of cases in 2025 (7,590 of 10,054) and in 99.9% in 2026 (9,556 of 9,562). The code as it stands does not explain the 2025 figure. The core-team note of 2025-04-24 says "Analysis is running but not connected" (`docs/meetings/core-team/2025_04_24.md:21`), which suggests the early part of 2025 differs from the rest. Section 6.3 adds that 2,423 results were left at status 50 in 2025 and none in 2026.
- DIMPLE reports 100% complete in both years. Its status is taken from its own progress messages (`src/pipelines/dimple/pipeline.py:587-595`), so this is what the code would give for any run that reached its end.
- The INTEGRATE completion rate (87% in 2025, 91% in 2026) is the nearest thing in the counts to a true success rate, because that pipeline has distinct failure values (−1 to −5). Section 6.3 breaks down the rest: 6.1% and 4.9% failed, nearly all where XDS fails, and 6.8% and 4.0% started and never finished.

**One lesson for rapd3 (recommendation).** A status number that each pipeline defines for itself cannot be counted. rapd3's job record needs one outcome vocabulary shared by every pipeline (queued, running, succeeded, succeeded with a negative answer, failed, lost, cancelled), separate from a progress figure, so that the question the maintainer has just had to ask of the code can be answered by the record.

### 6.3 Three further production counts (added 2026-11-27)

The maintainer ran the three counts that the first version of this document asked for as an open question, on the production `results` collection on 2026-11-27. They answer most of what section 6.2 left open, and section 6.2 now cites them. 2026 is a part year.

**Outcome of each result (count by status value).**

| Pipeline | Year | Total | Finished (100) | Negative answer | Failed (negative status) | Started, never finished |
|---|---|---:|---:|---:|---:|---:|
| INDEX | 2025 | 59,249 | 27,450 (46.3%) | 30,686 (51.8%), status −100 | none recorded | 1,113 (1.9%), status 1 |
| INDEX | 2026 | 53,758 | 22,790 (42.4%) | 30,898 (57.5%), status −100 | none recorded | 70 (0.1%), status 1 |
| INTEGRATE | 2025 | 11,271 | 9,820 (87.1%) | not applicable | 688 (6.1%): −2 644, −3 41, −4 2, −1 1 | 763 (6.8%): status 1 426, 50 262, 99 75 |
| INTEGRATE | 2026 | 10,687 | 9,737 (91.1%) | not applicable | 523 (4.9%): −2 438, −3 73, −4 11, −1 1 | 427 (4.0%): status 1 159, 50 268 |

- More than half of all snapshots end with "Labelit could not index". The counts cannot say how many of those were images with no usable diffraction and how many were crystals another method would have indexed.
- In the code, INTEGRATE's −2 and −3 are set where XDS fails and −4 where Pointless fails (`src/pipelines/integrate/pipeline.py:980`, `:1230`, `:2048`, `:2099`).
- A result left at status 1 was launched and never reported back. Besides the rows above, that is 29 of 53 AUTOPROC results in 2025 and 14 of 53 in 2026, 57 of 282 MERGE results in 2025 and 59 of 283 in 2026, and 30 of 321 MR results in 2025 and 22 of 337 in 2026.
- ANALYSIS left 2,423 of 10,054 results at status 50 in 2025 and none in 2026.
- DIALS in 2026: 81 at status 91, 21 at 89, 29 at −10, 28 at 1, and 5 at other negative values. It has no 100 because its usual end value that year was 91. *Corrected 2026-11-28:* this bullet first said that status 91 is not assigned in `src/pipelines/dials/pipeline.py` and that its meaning was not traced. It is returned at `:624`, when the `dials.export` step that writes the unmerged MTZ fails or leaves no file (section 6.2). Why that step fails is open (section 9.1, question 9).
- XIA2 ends at 99 in every case (222 and 224). MXI: 16 at 100, 3 at −2. SAD: 23 at 100, 7 at 60, 2 at 1.

**Reprocessing on request (results that have a parent).**

| Pipeline | Year | With a parent | Without |
|---|---|---:|---:|
| INTEGRATE | 2025 | 1,770 (15.7%) | 9,501 |
| INTEGRATE | 2026 | 2,274 (21.3%) | 8,413 |
| INDEX | 2025 | 55 | 59,194 |
| INDEX | 2026 | 13 | 53,745 |

- Re-integration on request is the most used requested function by a wide margin: about 2,000 a year, more than every other requested pipeline together (1,023 in 2025, 1,357 in 2026). Requested work is therefore about 3.5% of all results in 2025 and 4.8% in 2026, not under 2% as section 6.2 first estimated. Section 6.2 has been corrected.
- Re-indexing on request is rare.

**Time from job creation to the last write of the result.** The result id is created by `rapd.control` when it builds the job (`src/control/controller.py:1287`), so this includes queueing and launching: it is the delay a receiver experiences.

| What | Year | Results | Within 30 s | Within 60 s | Within 90 s | Within 120 s | Within 180 s | Within 300 s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| INDEX, solved, automatic | 2025 | 27,406 | 61.3% | 91.2% | 97.0% | 98.5% | 99.9% | 100% |
| INDEX, solved, automatic | 2026 | 22,782 | 60.7% | 91.7% | 97.2% | 98.5% | 99.9% | 100% |
| INDEX, could not index, automatic | 2025 | 30,681 | 75.6% | 90.9% | 96.0% | 97.3% | 100% | 100% |
| INDEX, could not index, automatic | 2026 | 30,893 | 77.4% | 91.8% | 96.3% | 97.7% | 100% | 100% |
| INTEGRATE, requested (complete data) | 2025 | 1,467 | 5.7% | 34.7% | 58.8% | 72.9% | 82.2% | 85.1% |
| INTEGRATE, requested (complete data) | 2026 | 2,043 | 0.5% | 26.6% | 58.6% | 76.6% | 89.4% | 95.8% |
| INTEGRATE, automatic (includes collection) | 2025 | 8,353 | 0.7% | 1.4% | 4.1% | 16.1% | 48.0% | 82.4% |
| INTEGRATE, automatic (includes collection) | 2026 | 7,694 | 0.1% | 0.2% | 0.7% | 9.9% | 32.3% | 66.4% |

What these say about the target times (inference):

- **Snapshot under 30 seconds.** Today about 61% of solved snapshots arrive within 30 seconds and about 91% within 60. The median is close to 27 seconds, which agrees with the code comment cited in section 5. Meeting 30 seconds dependably needs roughly a halving of today's time for the slower half. About 61% of "could not index" answers arrive within 15 seconds, but about 2.5% take two to three minutes and almost none longer, which looks like a time limit being reached.
- **Final data within 2 minutes of the last frame.** Requested re-integration runs on complete data, so it is the best available measure of processing time alone, with the caveat that a request may cover fewer frames or skip steps. With NE-CAT's present multi-node reservation, the 2026 median is about 80 seconds and 77% finish within 2 minutes (73% in 2025); reaching 90% takes 3 minutes. On one machine this target is not met by RAPD 2's method.
- **First integration answer within 60 seconds of run start (a target since withdrawn; section 11, decision 2).** Today the median wait from the start of a run to any statistics is about 3 minutes in 2025 and about 4 minutes in 2026, and under 2% of runs have an answer within 60 seconds.
- Automatic integration was slower in 2026 than in 2025 (66% within 5 minutes against 82%). The counts do not say whether runs became longer or processing slower.
- In 2025, 178 requested integrations (12%) took more than 30 minutes; in 2026, 19 did. Not explained.

---

## 7. What other facilities offer, and what is worth taking

Statements here are verified from the owners' sources unless marked *excerpt only*. "Worth taking" lines are recommendations.

### 7.1 Feedback consumed by automated collection

| Facility | Decisions returned to collection | Form and channel | Stated timing | Source |
|---|---|---|---|---|
| ESRF MASSIF-1 | Best position from a Dozor-scored mesh; crystal size; unmount when there is no signal; an EDNA/BEST strategy; a new detector distance; a default collection when characterisation fails; beam aperture; number of positions | A workflow engine calls the control software; the per-sample request (a "diffraction plan" with required resolution and other thresholds) comes from ISPyB and every step's result is shown there | 440 s mean per sample, of which characterisation 25 s; autoprocessing 330 s mean after the last image | [S1][S3][S4] |
| Diamond unattended collection | Per crystal: centre of mass, bounding box, spot counts; unload when nothing diffracts; number of collections | Recipes over a message broker; the collection side subscribes to a results queue and waits up to 180 s; results are also stored in ISPyB tables | 110 to 120 s per collection, about 70 s of it centring | [D1][D4][D5][D7] |
| NSLS-II AMX and FMX | Best raster position; EDNA strategy | Jobs started over ssh; results written to ISPyB and shown in SynchWeb | 15 s for characterisation; 18 to 25 samples an hour | [N1] |
| APS GM/CA | Strategy values and a ranking score, exported to a run by the user | Grid Engine jobs; a database; tabs in the control program | Final result 70 s after collection | [G1] |
| SLS | Strategy; live quality statistics | Message queue; results in a database behind a REST interface; a web tracker that updates by server-sent events | First half of a 360° run processed 80 s before collection ends | [P1s] |
| EMBL (CRIMS) | Not verified | — | — | — |

**Worth taking.**

1. *A request record per sample that carries thresholds.* ESRF's diffraction plan and ISPyB's `DiffractionPlan` (required resolution, completeness, multiplicity, forced space group) are what let processing answer "usable or not" against the user's intent and not a fixed rule [I1]. rapd3's `usable` decision needs the same input. For NE-CAT the Authenticator's project record already carries it: a required resolution, an expected cell and an expected space group (section 3.5).
2. *A defined fallback.* Both ESRF and Diamond say what happens when processing gives no answer. rapd3's deadline behaviour (section 3.2) is the same idea.
3. *Results both as a message and as stored rows.* Every facility above delivers the answer to the collector and also records it. That is the "decisions offered and what was done" part of the session record.
4. *What not to take:* the centring and raster parts, which are out of scope, and the message-broker stacks.

### 7.2 Joining many small datasets

| Tool | Needs from each member | What it decides or supports | What the user sees | Maintained | Source |
|---|---|---|---|---|---|
| xia2.multiplex | DIALS integrated files; XDS `INTEGRATE.HKL` after conversion. No reference | Cell filtering against the median; symmetry and indexing ambiguity by cosym; optional ΔCC½ rejection of datasets or image groups; clustering with completeness and multiplicity gates | An HTML report: cell dendrogram, orientation plots, ΔCC½ per dataset, dose and completeness plots, clusters that can be selected to generate a merge command; merged MTZ per cluster; a JSON file | Yes, releases with DIALS (3.31.0, November 2026), BSD-3-Clause | [M1][M2] |
| BLEND (CCP4) | Unmerged MTZ or XDS files | Cell-based dendrogram with a cell-variation measure; merges every node below a height, or a chosen set | Cluster table and merging statistics per node; the choice is left to the user | Not verified | [M3] |
| xscale_isocluster, xdscc12 | An unmerged XSCALE file | Clusters in a low-dimensional space; ΔCC½ per dataset or frame batch | New XSCALE input files, annotated; no report | Pages current; licence not verified | [M4][M5] |
| KAMO | Images | End to end for 5° to 10° wedges: grouping by cell, symmetry choice, clustering, up to three cycles rejecting bad frames and bad datasets, automatic choice of the best final merge | An HTML report with dendrogram and per-cluster statistics | Last commit September 2026; BSD-3-Clause | [M6] |
| mxi | Its own or DIALS files | `combine`, `symmetry` (cosym), `scale`, `correlation --write-clusters` | An HTML report; a file per cluster | New (section 5.3.7) | [MXI] |

**Facility practice.** Diamond re-merges the whole group after every member and shows the result in its web interface, with groups defined before collection [M2]. SLS re-merges at set member counts and keeps every selection attempt [M7].

**What RAPD 2 lacks.** Automatic re-merge on arrival; groups defined in advance and across sessions; scaling the members together; per-member verdicts; rejection by ΔCC½; a completeness-against-target figure.

**Worth taking.** Store each member's unmerged intensities in a form the combining tool accepts; treat each update as a full re-merge job; keep every attempt; write each member's standing back onto the membership (section 3.3).

### 7.3 Serial data at synchrotrons

**Verified.**

- xia2.ssx reports back per batch of 1,000 images, refines geometry after 250 crystals are indexed, and resolves indexing ambiguity in batches; `xia2.ssx_reduce` can re-merge already scaled batches, and merge groups can follow dose or time points [X-SSX].
- CrystFEL's `indexamajig` has an online mode that takes frames from a message stream; its documentation describes no live merging [C1]. A published real-time pipeline at PETRA III kept pace with a 16-megapixel detector at 133 frames a second on one 96-core node; merging was run afterwards, and live hit and indexing rates came from a separate monitor [C2].
- The OnDA monitor shows a running virtual powder pattern, hit rate and saturation rate with a delay of a few seconds [C3].

**Inference: what a serial dataset group must carry.** Two tiers. A seconds tier: frames received, hits and hit rate, indexed frames and indexing rate, the dominant cell against the expected cell. A minutes tier: per-batch merge figures (completeness, multiplicity, CC½ or Rsplit by shell, resolution estimate). And the reference geometry, cell and space group used, because they bias the result. The seconds tier is close to per-image scoring, which is out of scope for rapd3, so the natural boundary is that rapd3 *receives* hit and indexing counts from whatever does that work and owns the minutes tier.

### 7.4 Fragment screening

**Verified.**

- XChemExplorer keeps one row per mounted crystal with compound, data-collection outcome, refinement stage and ligand confidence, and a second table of PanDDA results. It copies every pipeline's results but uses one selected result downstream, and it states that it does not make decisions for the crystallographer [F1].
- PanDDA needs many datasets of the same crystal form, most of them without ligand, to build its background; its manual's default minimum is 40 [F2].
- Fragalysis's current data model records, per crystal: library and plate, soak time and concentration, mounting result, collection date and outcome, resolution and merging statistics, the chosen processing pipeline, DIMPLE and refinement R factors, the PanDDA run, ligand confidence and a deposition code; and per ligand observation: crystal, compound, chain and residue, with the model, map and event-map files [F3].
- FragMAXapp tracks a project as protein, library and sessions; a library is a table of compound identifiers that must equal sample names, with optional SMILES; it runs many processing and refinement combinations and selects for PanDDA by stated rules [F4].

**Inference: what the model must carry.** Per crystal: library and compound, SMILES, soak conditions, mount outcome, dataset, processing outcome and the chosen result, map statistics, event and ligand confidence. Per campaign: counts at each stage and distributions of resolution and R factors. A displayed hit rate was not found as a named figure in any source read. All of the per-crystal items hang off the sample record and its ligand. That is why samples belong in the first release even though fragment campaigns do not, and why the ligand has to move from the project to the sample (section 3.5).

### 7.5 Records, provenance and sample models

**ISPyB (verified from its schema, [I1]).** 205 tables. The parts relevant to rapd3:

- *Samples:* Protein → Crystal → BLSample, with Ligand, sample groups, and a per-sample request (`DiffractionPlan`).
- *Collection:* `DataCollectionGroup` → `DataCollection`, with snapshot screening results in `Screening*` tables down to strategy wedges.
- *Processing:* the request in `ProcessingJob`, `ProcessingJobParameter` and `ProcessingJobImageSweep` (several sweeps allowed, an `automatic` flag); the execution in `AutoProcProgram` (command line, programs, status, message, times, environment, parent program); statistics in `AutoProcScalingStatistics` as overall, inner-shell and outer-shell rows; files in `AutoProcProgramAttachment` with a type and a rank.
- A user's re-processing request and an automatic job use the same tables and differ only in the flag [D11].
- There is no program-version column on a processing run.

**SynchWeb (verified, [D12]).** Search of visits and collections, including a unit-cell search across processing results; sample registration; a live per-visit view; per-visit statistics.

**A successor at ESRF (verified from ESRF staff slides, November 2024, [S7]).** ESRF is moving MX from ISPyB to a general catalogue with MX-specific viewers and states that the new portal now exceeds ISPyB in function for MX. Whether the switch is complete was not verified. No successor announcement from Diamond was found.

**Standards.**

| Standard | What it covers | Use for rapd3 |
|---|---|---|
| NXmx [X1] and the "gold standard" for MX images [X2] | Beam, detector geometry, goniometer, sample name | The image-side metadata to read; mxi's only input format |
| PDBx/mmCIF `software` [X3] | Program name, version, classification | The target shape for provenance of programs |
| PDBx/mmCIF `reflns`, `reflns_shell` [X5][X6] | Merging statistics overall and by shell | Field names for the tool-neutral reduction summary |
| PDBx/mmCIF `entity`, non-polymer entities, chemical component descriptors [X10][X11] | Protein and ligand identity | Background for the ligand-per-sample field. The copy itself follows the Authenticator's schemas (section 3.5) |
| ISPyB tables [I1] | Request, execution, statistics, attachments | A vocabulary people from other facilities recognise |
| W3C PROV, RO-Crate | General provenance | No MX facility was found using either for processing provenance (one search only) |

**Worth taking.** ISPyB's separation of request from execution; mmCIF names for statistics and for software; program versions as first-class data, which ISPyB lacks; identifiers that mean something outside the database (the beamline's sample identifier, UniProt accession, InChIKey). The shapes of the sample and project records themselves are now settled as the Authenticator's (section 11, decision 8).

### 7.6 Changes in the field since RAPD 2 was designed

| Change | Evidence | What it means for rapd3 |
|---|---|---|
| Predicted models for molecular replacement | The AlphaFold database offers an interface that returns model files by UniProt accession [A1]. Preparing a predicted model means converting confidence to B factors, removing low-confidence residues and often splitting domains [A2][A3]. ESRF's automatic pipeline takes a UniProt identifier, checks the PDB, then AlphaFold, trimming regions below confidence 70 [S6]. Diamond runs MR with a model predicted from a sequence the user supplied [M8] | RAPD 2 already fetches AlphaFold models by UniProt identifier (`src/pipelines/mr/pipeline.py:457-517`). Automatic structure solution comes before cut-over and is to test a reference or predicted model (section 11, decision 4). The Authenticator's project has sequences and reference models but no accession field (section 3.5) |
| Difference maps minutes after collection | DIMPLE runs in about 3 minutes; Diamond's median from end of collection to a DIMPLE result is 352 s [P5][M2] | "Is the ligand there" is feasible within minutes of the reduced data. The difference-map step is required before cut-over |
| NXmx as the common image format | The gold-standard paper [X2]; mxi reads nothing else | The image path of the future is HDF5, not CBF. Both NE-CAT beamlines will write NXmx (section 11, decision 2) |
| CC½-based resolution limits | [R1]; DIALS and xia2.multiplex default to CC½ of 0.3 [M1] | The resolution rule should be RAPD's and stated with each result (section 3.1) |
| Integration on a GPU | Diamond's fast-feedback service [L4]; mxi | A worker capability to declare |
| Several pipelines per dataset, compared | Section 5.2 | The common result shape. Now the rule for rapd3 (section 11, decision 1) |
| AI agents at beamlines | Two preprints describe LLM agents for accelerator operation and for an X-ray scattering beamline [AG1][AG2]. No publication of agent access to an MX processing system was found | No published equivalent of RAPD's MCP layer was found for MX; that is an absence in one search, not proof |

---

## 8. The design note checked against these requirements

`docs/research/rapd3-rebuild.md` was written before these requirements existed. This section is the check made on 2026-11-27 against the note as it then stood, cited by the section numbers it had then. Two things have happened since, and each table says so in its last column:

- The requirements changed on 2026-11-27 (section 11). Where a point checked here is no longer a requirement, that is stated.
- The note was revised on 2026-11-28 to answer to this document. The last column of each table says where the revised note now handles the point. Its sections 2, 3, 4 and 6.2 keep their numbers; its section 5 was rewritten and extended.

### 8.1 Where its design already satisfied the requirements

| Requirement | The note on 2026-11-27 | Verdict then | In the revised note |
|---|---|---|---|
| A worker finds programs and reports what it can run (target 2) | Its worker "checks which programs it can find and reports them with versions as its capabilities", and the hub sends a job only where it can run (5.4, 6.5) | Holds | Kept; extended so that a worker also states the kinds of job it takes and its cores and GPU (5.4, 6.4) |
| Adding a computer with an address and a token (target 3) | Workers reach the hub over HTTP with an address and a token; no site file, no database credentials (5.4, 6.4) | Holds | Kept (6.4); *revised 2026-11-30 (ADR 0003):* in a pool the worker also gets a Redis user, which the hub creates and hands over when the worker joins with a one-time token (ADR 0006), so there is still no site file to edit |
| Adding a pipeline as one folder, no web code, no database change (target 4) | A pipeline is a command from a job file to a result file; a `describe` command gives its parameter schema, from which the request form and the agent tool are built; results carry display blocks (5.1, 5.2) | Holds | Kept; a tool now also declares the question it answers and returns the common result for that question (5.2) |
| No Node to run it | The hub "serves the built web UI as static files" (5.3) | Holds, once releases ship the built page in the wheel | Stated: the page is built in CI and shipped inside the wheel (5.6) |
| No Redis in the core | "Redis leaves the core"; it remains only as the NE-CAT ingest feed read by the watcher (5.3) | Holds | Kept; the Redis client is a dependency of the NE-CAT site package only (5.0); *superseded 2026-11-30 (ADR 0003, decision 19):* Redis carries the messages between rapd3's own processes, and only a single machine, which uses the local SQLite back end, needs no Redis |
| No MongoDB | PostgreSQL or SQLite inside the hub; old results frozen, then imported (5.3); *revised 2026-12-02:* frozen and never imported (decision 26) | Holds | Kept (5.3) |
| No Slurm; a pool of ordinary computers; one job per machine | Section 6 | Holds | Kept (6) |
| Built alongside RAPD 2 | Shadow running on the same input streams with separate outputs (8.2) | Holds | Kept (8.2) |
| Old MongoDB results stay viewable | Route A, then B (5.3) | Holds | Kept (5.3) |
| Agents through the existing layer | Reuse the ops layer against the hub (5.7) | Holds | Kept (5.7) |
| Access rules kept, identities elsewhere | Access policy moved into the hub; an identity adapter (5.3, 8.2) | Holds | Kept (5.3) |
| Live updates to the page | An events table read over server-sent events (5.3) | Holds | Kept (5.3) |
| Ready for new tools | "Wrapper as the only place that knows a program's command line" (4.1); one shared runner (5.2) | Holds in direction; lacked the common result shape per question | Added (5.1, 5.2) |

### 8.2 Where it conflicted

1. **Image headers through dxtbx, and DIALS, xia2 and dxtbx in one locked environment (its 5.2 and 6.5).** dxtbx, DIALS and xia2 cannot be installed with pip (section 5.3.1), and the note's own mechanism for them was pixi or conda. That contradicts target 1 if it applies to the core, and it is unnecessary: headers can be read without CCTBX (section 5.3.2), at NE-CAT the stream already carries them, and mxi needs none of this. The conflict disappears if those tools are treated as programs a worker may find, not as dependencies.
   *Revised note:* headers are read from NXmx with h5py; DIALS, xia2 and every other engine are programs a worker finds (its 5.2 and 6.5).
2. **SQLite as an optional "personal mode" (its 5.3 and its open question 4).** The note recommended PostgreSQL for a beamline and asked whether supporting SQLite was worth the cost. Target 1 answers the question: the default install must work with no database server, so SQLite is the base case and PostgreSQL the option. The note's own condition for this, that the hub is the only process that opens the database, still holds.
   *Revised note:* SQLite is the default store everywhere, NE-CAT included; PostgreSQL is an option to add when a site needs it (its 5.3).
3. **"RAPD 2's pipelines used as outside programs" as the second step (its 5.2 and 7, option B).** A worker that runs `rapd.integrate` needs the whole RAPD 2 installation: conda, CCTBX, SBGrid. The note said so. Under the ease-of-use targets that is acceptable only as a transitional arrangement on NE-CAT's own machines, and never for a machine added with "pip install plus one command".
   *Revised note:* the step is dropped. RAPD 2 serves as the reference by running in production beside rapd3, not as a program rapd3 calls (its 7 and 8.2).
4. **"Port index-plus-strategy and integrate first, because they are RAPD's distinctive science" (its 5.2, 7 and 8.1).** This rested on two points that do not hold.
   - The note said RAPD has "integration that starts while the run is still being collected" and cited `src/pipelines/integrate/pipeline.py:477-585` (its 4.8 and 10.1). At those lines the code lists the NE-CAT beamlines as the ones "where we want to wait for full data set before initiating integration rather than integrating in progress" and waits for the final image (`integrate/pipeline.py:469-517`). The job starts early; the processing does not. GM/CA, SLS and ESRF, which the note said lack this, are the ones that have it (section 5.3.3).
   - The default integrator is expected to change to mxi. Porting 3,056 lines of XDS orchestration first would spend the largest single port on the program being replaced.

   **Does the recommendation still make sense?** In part.
   - *For integrate: no.* What should be carried over is the judgement, not the orchestration: the resolution rule, the conditions RAPD 2 learned to recover from, and the shape of the statistics. These become the tool-neutral summary and the verdict code (section 3.1). The first integration pipeline to build is the mxi wrapper, because it is the probable standard and the smallest (RAPD 2's `src/pipelines/mxi/pipeline.py` is 940 lines). XDS-based reduction remains wanted as the second pipeline, for comparison and as the fall-back while mxi matures; the cheapest route to that is a thin wrapper on a maintained XDS-driving program, not a port.
   - *For index-plus-strategy: yes.* mxi calculates no strategy, and the note's own judgement that strategy "has no drop-in maintained replacement" stands. It remains the one port, with its indexing step behind the same replaceable interface so that a different indexer can be tried later.

   *Revised note:* it corrects the two facts (its 4.6, 4.8 and 10.1), does not port integrate, builds the mxi tool first and ports index-plus-strategy (its 5.2, 7 and 8.1).
5. **RAPD's place among other facilities (its 4.8, point 4).** Besides the integration point above, the note's summary of GM/CA (three XDS jobs on 25%, 50% and 100% of the images) came from a page that refused reading on 2026-11-27; the facility's 2014 paper describes re-starting from the first image as each sweep arrives [G1]. Both describe processing during collection.
   *Revised note:* corrected (its 4.6 and 4.8).
6. **Its open question 10** asked whether mxi is "part of the shared package or a site add-on". With mxi as the probable standard it is neither: it is the first tool behind the central question.
   *Revised note:* the question is removed and mxi is the first integration tool (its 5.2).

### 8.3 What it did not address

| Requirement | Status in the note on 2026-11-27 | In the revised note |
|---|---|---|
| Dataset groups, spanning sessions, with a running summary | Absent. The contract was Job, Result and Event | Group and membership records, the three ways a group forms, and a summary job created when a member arrives (5.9) |
| Samples and projects | Absent. Sessions, runs, results and projects only | Copies in the Authenticator's shapes, filled through an adapter, with the crystal within a sample held by rapd3 (5.9) |
| Machine-readable decisions and their outcome | Absent. Results carried display blocks for people; nothing was defined for the collection software | A decision record, one standard tool per site, a deadline with a defined answer, a reason on a negative answer, and an outcome reported back (5.8) |
| Response times that can be relied on | Priority was mentioned (its 6.1). Reserved capacity, deadlines and a defined late answer were not | Routing by kind of job, so that snapshot machines take no integrations; deadlines in the hub (5.8, 6.1, 6.4) |
| Integration that updates during a run | Only as something to port | No longer a requirement (section 11, decision 2). The revised note starts every job when its file is complete (5.5) |
| Provenance as a requirement | Workers reported program versions; the note did not say a result records them, the exact commands, or its inputs' checksums | Recorded by the shared runner for every program a tool runs; a result without it is refused (5.1, 5.2) |
| A tool-neutral result per question | Display blocks were generic, but nothing made two reduction tools comparable | A common result shape for each question, and one piece of judgement code (5.1, 5.8) |
| Several pip packages | Left as an open question about repositories (its 9.1, question 3) | A package table, each installable alone (5.0) |
| Search across sessions; side-by-side comparison; bundles; image display | Not mentioned | Covered (5.3, 5.6) |
| Staff view across users | "Show the pool" only (its 5.6) | Covered (5.6) |
| GPU as a worker capability | Not mentioned; needed for mxi | Covered (5.4) |
| One outcome vocabulary across pipelines | "Status values" were in the contract (its 5.1) but not defined; section 6.2 here shows why they must be | Defined (5.1) |
| Automatic structure solution before cut-over | Not a requirement when the note was written; MR and DIMPLE were RAPD 2 pipelines to call | Two tools and a trigger from the project's information (5.10) |
| Effort | Its six to nine months covered a platform plus ports of existing function. It did not include groups, samples, decisions, provenance, search, bundles, image display or structure solution | Redone for this scope, with its basis (8.3) |

---

## 9. Open questions and what could not be verified

### 9.1 Questions still open

The first version of this section asked eleven questions. The maintainer answered them on 2026-11-27 (section 11) and supplied the further counts of section 6.3. Answered and removed: which result is the answer when several pipelines reduce one run; whether the search against known structures is feedback or structure solution; the three further counts; the smaller RAPD 2 features; how a group is declared; whether RAPD 2 stays available for structure-solution requests; and whether a command-line path is in the first release. What follows is what is still open, in four sets.

**Still open from the first version, in narrower form.**

1. **Which machines, and the targets measured on them.** The pool is mixed and shares storage with the beamlines (decision 5). Still to be said: how many machines of each kind, with how many cores and which GPUs. Each timing target is then to be measured on that pool before it is promised to the collection software.
2. **What the collection software wants, exactly.** The fixed decision set is settled, and so is where decisions are held. Still to be agreed with whoever owns the collection software: the field list for a strategy; the channel; the deadline for each kind of decision; whether a late answer is wanted after its deadline; whether the collection software will report back what it did; and how it names a dataset group and a crystal within a sample when it sends a run. The Authenticator's schemas hold no decisions, so they do not answer this. The dormant adapter's field list (`src/sites/site_adapters/necat.py:125-249`) is a starting point.
3. **How rapd3 learns that a file is complete, and whether snapshots are NXmx too.** Both beamlines will write NXmx and rapd3 starts when the file is complete (decision 2). Not stated: what tells rapd3 that a run's master and data files are complete; where they are written; and whether snapshots are written the same way. The last point matters for the 30-second target (inference): RAPD 2 converts an HDF5 master to CBF before its strategy programs read it (`src/utils/convert_hdf5_cbf.py:191`), and whether Labelit, Mosflm and BEST can read NE-CAT's NXmx snapshots directly was not verified. *Answered 2026-12-22 (ADR 0020)* for completeness; snapshots were read on 2026-12-18.

**New, recorded in section 11.**

4. **Who must agree to the Authenticator schema changes?** A ligand per sample and an optional group name on the sample are to be added there (decision 9). Who approves that, and when, is not stated.
5. **Is a sample identified finely enough for the "same sample" rule?** A sample record is a puck position. Several crystals on one loop or mesh share it (decision 6).
6. **How does rapd3 read the Authenticator's records, and what form must its result ids take?** Not stated: whether rapd3 reads through an interface the Authenticator offers or from its database; whether the record is available when a run arrives; and how later changes reach rapd3's copy. Samples and projects hold result ids as MongoDB ids, so rapd3's ids must be storable there (decision 8). Only the two schema files were read for this document. *Answered 2026-12-03 (ADR 0009).*
7. **The smaller features are accepted "for now".** Re-indexing on request, the command line, marking results, share links later, minikappa out, local agent runs kept (decision 10). They are recorded as decided and open to change.
8. **Two recommendations await the maintainer's confirmation** (end of section 11). First, that "final data within 2 minutes of the last frame" is stated for a typical dataset; if so, what is typical (number of frames, detector, resolution). Second, that a negative answer says why, and whether the suggested reasons (nothing there, too weak, several lattices, the tool failed) are the right set.

**New, from the counts in section 6.3.**

9. **Why does the DIALS pipeline's export step fail so often?** Status 91 was the usual end value for DIALS in 2026 (81 of 164). It is set when the `dials.export` step that writes the unmerged MTZ fails or leaves no file (`src/pipelines/dials/pipeline.py:553-555`, `:589-591`, `:622-624`), so those runs had scaled and merged data and stopped at the export. Why the export fails was not investigated.
10. **Why was automatic integration slower in 2026 than in 2025?** 66% within 5 minutes against 82%. The counts do not say whether runs became longer or processing slower. It bears on what "typical" means in question 8.
11. **Why did 178 requested integrations (12%) take more than 30 minutes in 2025, and 19 in 2026?** Not explained.
12. **How many "could not index" snapshots had usable diffraction?** The counts cannot separate images with nothing on them from crystals another method would have indexed. About 2.5% of these answers take two to three minutes, which looks like a time limit being reached. Both points bear on the reasons a negative answer should give.

**New, found while revising this document (inference; none is recorded as a decision).**

13. **Which is built first, joining many small datasets or structure solution?** Section 3.3 gives the reasoning. If RAPD 2 is not kept for merging requests after cut-over, joining must exist by cut-over.
14. **What is the target time for automatic structure solution, and what counts as "it solves"?** No target is set. RAPD 2's Phaser step has no time limit (`src/plugins/phaser.py:83`), and with one job per machine a long search holds a machine.
15. **Where does a predicted model come from?** The project record has sequences and reference models but no field for an outside accession such as a UniProt identifier, which is what RAPD 2 uses to fetch a predicted model (section 3.5). Related: `spacegroup` is free text, and what `pdbs` may contain (PDB codes, file names, other identifiers) is not said in the schema.
16. **Where is a group's choice of extra integration pipelines recorded, and what do the project's two switches mean to rapd3?** Decision 1 lets a group have more than one integration run automatically. The Authenticator's project has `processingToggle` and `structureSolutionToggle` but nothing that names pipelines.
17. **May the after-run check depend on an outside web service?** RAPD 2's unit-cell lookup queries the RCSB's search service and takes its contaminant list from the DIMPLE repository (`src/plugins/pdbquery.py:64`, `:381-427`, `:664-699`). In rapd3 this is first-release feedback, so either the compute machines need that outside access or rapd3 keeps a local table of cells.
18. **Which measure of radiation damage?** It is first-release feedback and RAPD 2 has none. No program or statistic has been named.

### 9.2 What could not be verified or accessed

**RAPD 2 in production.**

- Why the DIALS pipeline's export step fails (section 9.1, question 9). How INDEX results divide by status, and why DIALS shows no status 100, were answered by section 6.3.
- Whether images from the second NE-CAT beamline reach automatic processing: only one beamline's monitor modules exist in the repository, though the counts cover about 92 groups.
- Which outside service writes the beamline's Redis streams and the first `images` and `runs` documents; it is not in this repository.
- How the web pages actually behave for the dead ends listed by the interface inventory; routes were read, nothing was run.
- Timings on one machine. Section 6.3 gives measured distributions for INDEX and INTEGRATE on NE-CAT's present cluster. There is no timing for ANALYSIS or MERGE, and none for any pipeline on a single machine of the kind rapd3 will use.

**The Authenticator.**

- Only the two schema files were read. How the Authenticator serves samples and projects to other programs, whether the two planned fields have been proposed there, and what `pdbs` contains in real records were not examined.
- That the `remote` database from which RAPD 2 reads projects today (`src/agent/ops/query.py:230-236`) is the Authenticator's own was not confirmed in code. ADR 0006 says the Authenticator keeps projects.

**mxi.**

- Whether it can read a dataset that is still being written. This no longer matters (section 11, decision 2).
- Timings on NE-CAT's own hardware and data, and any timing for many-crystal scaling.
- I did not open the repository's `CLAUDE.md`, which is a file of instructions for coding agents and not documentation of the program.

**Outside sources that refused reading.**

- diamond.ac.uk pages (automatic processing, xia2.multiplex, xia2.ssx, AlphaFold, unattended collection): the current list of Diamond's parallel pipelines, the "fast_dp within about two minutes" figure, and how serial results are shown live rest on search excerpts.
- journals.iucr.org; papers were read from PubMed Central copies where they exist.
- The Max Planck XDS and nXDS sites (certificate error): the XDS keyword text was read from the copy hosted with the XDS wiki; nXDS's maintenance status and both programs' licence texts were not read.
- The GM/CA autoprocessing page (403); its 2014 paper was read instead.
- JoVE (EMBL CRIMS and the HZB fragment workflow): what CRIMS tracks per crystal and what it returns to collection are not verified.
- The Methods in Enzymology chapter on xia2.ssx (not open access).

**Other gaps.**

- No published wall-clock figures for XDS on an Eiger 16M against core count, DIALS or xia2 alone, autoPROC, xia2.multiplex alone, or Labelit, Mosflm and BEST individually.
- Whether ESRF has completed its move off ISPyB.
- Whether Diamond's message broker in production is ActiveMQ or RabbitMQ; the sources disagree by age.
- Maintenance status and licence of BLEND; licences of xscale_isocluster, xdscc12, XChemExplorer and PanDDA 2.
- Whether any MX facility uses W3C PROV or RO-Crate for processing provenance (one search, nothing found).
- Whether reading scalar fields from an Eiger master ever needs the compression plug-in.
- The maintainer of the `nxmx` package on PyPI.
- MXLIMS, the community data model the design note mentions, was not examined for this note. With the Authenticator's schemas chosen (section 11, decision 8) it no longer decides anything here.
- Whether Labelit, Mosflm and BEST can read NXmx snapshots without conversion (section 9.1, question 3).

---

## 10. Sources

### 10.1 RAPD 2 code and documents

| Topic | Reference |
|---|---|
| Automatic chain: snapshots, pairs, runs, analysis trigger | `src/control/controller.py:545-628`, `:705-738`, `:1150-1215`, `:1543-1555` |
| Requests accepted | `src/control/controller.py:1605-1630`; `src/control/control_server.py:96` |
| Site adapter switched off; raster directories ignored | `src/sites/necat.yaml:255-264`, `:297`; `src/control/controller.py:171-175` |
| Dormant write-back to beamline control | `src/sites/site_adapters/necat.py:65-296` |
| What is published to the remote-access system | `src/sites/site_adapters/necat_remote.py:192-274`, `:430-522`, `:564-698` |
| Integrate: waits for the last frame; wait timing; unused wedge code; resolution rule; outputs; statuses | `src/pipelines/integrate/pipeline.py:379`, `:469-550`, `:616`, `:743-769`, `:845`, `:1118-1150`, `:1262`, `:1736-1904`, `:2159-2242`, `:2287`, `:2351-2424` |
| Integrate launched-path settings | `src/pipelines/integrate/handler.py:155-168` |
| Index: flow, outputs, statuses, time-outs | `src/pipelines/index/pipeline.py:189`, `:410`, `:454-474`, `:601-611`, `:1806-1829`, `:1877-1971`; `src/pipelines/index/info.py:98-101` |
| Analysis | `src/pipelines/analysis/pipeline.py:74-80`, `:282-298`; `src/plugins/pdbquery.py:381`; `src/plugins/phaser.py:83` |
| Analysis: the unit-cell lookup and the Phaser test, separately | `src/pipelines/analysis/pipeline.py:488-565`, `:586-655`; `src/plugins/pdbquery.py:64`, `:381-427`, `:464-477`, `:664-699` |
| DIALS failure status values | `src/pipelines/dials/pipeline.py:553-555`, `:589-591`, `:603-633` |
| Authenticator schemas (another repository; read only, 2026-11-28) | `src/samples/schemas/sample.schema.ts` and `src/projects/schemas/project.schema.ts` at commit `944e0d0e` (2026-11-23) |
| Merge | `src/pipelines/merge/pipeline.py:449-467`, `:526-657`, `:821`, `:1125-1134`, `:1556` |
| Mintegrate | `src/pipelines/mintegrate/pipeline.py:234-269`, `:1112-1135` |
| Final status values of other pipelines | `src/pipelines/xia2/pipeline.py:289`; `autoproc/pipeline.py:629`; `fastdp/pipeline.py:310`; `dials/pipeline.py:351`, `:462`, `:548-633`, `:641-646`, `:962-963`; `mxi/pipeline.py:636-637`; `dimple/pipeline.py:587-595` |
| mxi pipeline in RAPD 2 | `src/pipelines/mxi/README.md`; `src/pipelines/mxi/info.py`; `src/pipelines/mxi/handler.py:68-113`, `:164-170`; `src/pipelines/mxi/pipeline.py:271-272` |
| MR, SAD, FastEP, DIMPLE | `src/pipelines/mr/pipeline.py:457-538`; `sad/pipeline.py:310-434`; `fastep/pipeline.py:254-315`; `dimple/pipeline.py:309-357` |
| Cluster reservations and partitions | `src/sites/cluster/necat.py:65-146` |
| Result storage | `src/database/mongodb_adapter.py:466-494`, `:869-911`, `:1196-1209` |
| Run records and sample identifiers | `src/sites/monitors/run_monitors/24-ID-E.py:40-84` |
| Detectors and header reading | `src/detectors/detector_utils.py:41-43`, `:501-519`; `src/detectors/dectris/*.py`; `src/detectors/adsc/adsc_q315.py`; `src/detectors/mar/mar.py:6-10`; `src/detectors/rigaku/raxis.py:48`; `src/sites/detectors/necat_dectris_eiger2_16m.py:60-62`; `src/utils/convert_hdf5_cbf.py:191` |
| Agent tools | `src/agent/mcp_server.py:297-729`; `src/agent/ops/authz.py`; `src/agent/ops/command_builders.py:22`; `src/agent/ops/query.py:230-236` |
| Web interface: live results, session page, dashboard | `MX/services/websocket.service.ts:305-356`; `GW:286`, `:1422-1483`; `FE/mainpanel/session-mx/`; `FE/mainpanel/dashboard/` |
| Web interface: request dialogs | `MX/dialogs/mx-dialog-index-setup/`, `mx-dialog-integrate-setup/`, `mx-dialog-merge-setup/`, `mx-dialog-mr-setup/`, `mx-dialog-sad-setup/`; `BE/jobs/job-requests.service.ts:89-252` |
| Web interface: download, share, projects, upload | `MX/bars/mx-action-bar/mx-action-bar.component.ts`; `RS:1379-1452`; `BE/share/share.service.ts:46-105`; `FE/mainpanel/project-mx/`; `BE/services/upload/upload.service.ts:54-179` |
| Status as the interface reads it | `FE/mainpanel/dashboard/mainpanel-dashboard.component.html:119-152`; `MX/dialogs/mx-dialog-merge-setup/mx-dialog-merge-setup.component.ts:209` |
| Open issues and meeting notes | `docs/open-issues-analysis.md:105`, `:136-173`, `:359-469`, `:487-499`, `:599-611`; `docs/meetings/core-team/2025_03_19.md`, `2025_04_09.md`, `2025_04_24.md`, `2025_07_10.md` |
| Decision records | `docs/adr/0003-…`, `0005-…`, `0006-…` |
| Production counts | Supplied by the maintainer, 2026-11-27, from one read-only aggregation over the production `results` collection, and the three further counts of section 6.3 on the same day |

### 10.2 Outside sources

**Package indexes and installation (read directly on 2026-11-27)**
- [P1] PyPI JSON API: `https://pypi.org/pypi/<name>/json` for cctbx, cctbx-base, dxtbx, dials, xia2, fast-dp, dimple, mxi, mxi-cuda, nxmx, gemmi
- [P2] conda-forge API: `https://api.anaconda.org/package/conda-forge/<name>` for cctbx-base, dxtbx, dials, xia2, fast_dp, dimple, mxi, xds, ccp4
- [P3] <https://dials.github.io/installation.html>
- [P4] <https://github.com/DiamondLightSource/fast_dp> (README.rst and pyproject.toml on the main branch)
- [P5] <https://github.com/ccp4/dimple> and <https://ccp4.github.io/dimple/>

**mxi (read directly on 2026-11-27)**
- [MXI] <https://github.com/APS-24ID/mxi>: `README.md`, `RELEASE_NOTES.md`, `docs/review.md`, `docs/gpu.md`, `docs/commands.md`, `docs/output.md`, `docs/import.md`, `docs/process.md`, `docs/correlation.md`, `docs/triage.md`; repository and release metadata from `https://api.github.com/repos/APS-24ID/mxi`

**Image formats and readers**
- [H1] <https://pypi.org/project/fabio/> and <https://github.com/silx-kit/fabio> (source files `cbfimage.py`, `dtrekimage.py`, `marccdimage.py`, `eigerimage.py`)
- [H2] <https://pypi.org/project/h5py/>
- [H3] <https://pypi.org/project/hdf5plugin/>
- [H4] <https://pypi.org/pypi/nxmx/json>
- [H5] <https://pypi.org/pypi/pycbf/json>
- [H6] <https://www.dectris.com/en/support/downloads/header-docs/nexus/>
- [H7] <https://media.dectris.com/filer_public/71/df/71df3333-eb4d-4078-b1a8-c20d9001bbcf/pilatus_cbf_header_specification.pdf>

**Processing during collection, and timings**
- [L1] <https://wiki.uni-konstanz.de/pub/xds/XDS_html_doc/html_doc/xds_parameters.html>
- [L2] <https://dials.github.io/documentation/programs/dials_find_spots_server.html>
- [L3] <https://proceedings.jacow.org/icalepcs2019/papers/wempr001.pdf>
- [L4] <https://github.com/DiamondLightSource/fast-feedback-service>
- [G1] <https://pmc.ncbi.nlm.nih.gov/articles/PMC4248568>
- [P1s] <https://pmc.ncbi.nlm.nih.gov/articles/PMC5741135>
- [N1] <https://pmc.ncbi.nlm.nih.gov/articles/PMC9641562>
- [SS1] <https://smb.slac.stanford.edu/facilities/software/blu-ice/processing_tab.html>

**ESRF**
- [S1] <https://pmc.ncbi.nlm.nih.gov/articles/PMC4528805>
- [S3] <https://pmc.ncbi.nlm.nih.gov/articles/PMC5930350>
- [S4] <https://pmc.ncbi.nlm.nih.gov/articles/PMC3654316>
- [S6] <https://esrf.fr/UsersAndScience/Experiments/MX/How_to_use_our_beamlines/Run_Your_Experiment/automatic-data-processing>
- [S7] <https://indico.elettra.eu/event/47/contributions/1001/attachments/237/622/ISPyB_MXCube%20Nov%202024%20ELETTRA%20ESRF.pdf>

**Diamond**
- [D1] <https://proceedings.jacow.org/icalepcs2023/papers/thmbcmo34.pdf>
- [D4] <https://raw.githubusercontent.com/DiamondLightSource/dodal/main/src/dodal/devices/zocalo/zocalo_results.py>
- [D5] <https://raw.githubusercontent.com/DiamondLightSource/python-dlstbx/main/doc/zocalo/mimas.md>
- [D6] <https://raw.githubusercontent.com/DiamondLightSource/python-dlstbx/main/doc/zocalo/autoprocessing.md>
- [D7] <https://raw.githubusercontent.com/DiamondLightSource/python-dlstbx/main/doc/zocalo/per-image-analysis.md>
- [D11] <https://raw.githubusercontent.com/DiamondLightSource/SynchWeb/master/api/src/Page/Process.php>
- [D12] <https://pmc.ncbi.nlm.nih.gov/articles/PMC4453979>

**ISPyB and standards**
- [I1] <https://raw.githubusercontent.com/DiamondLightSource/ispyb-database/main/schemas/ispyb/tables.sql>
- [X1] <https://manual.nexusformat.org/classes/applications/NXmx.html>
- [X2] <https://pmc.ncbi.nlm.nih.gov/articles/PMC7467160>
- [X3] <https://mmcif.wwpdb.org/dictionaries/mmcif_pdbx_v50.dic/Categories/software.html>
- [X5] <https://mmcif.wwpdb.org/dictionaries/mmcif_pdbx_v50.dic/Categories/reflns.html>
- [X6] <https://mmcif.wwpdb.org/dictionaries/mmcif_pdbx_v50.dic/Categories/reflns_shell.html>
- [X10] <https://mmcif.wwpdb.org/dictionaries/mmcif_pdbx_v50.dic/Categories/entity.html> and <https://mmcif.wwpdb.org/dictionaries/mmcif_pdbx_v50.dic/Categories/pdbx_entity_nonpoly.html>
- [X11] <https://mmcif.wwpdb.org/dictionaries/mmcif_pdbx_v50.dic/Categories/pdbx_chem_comp_descriptor.html>
- [R1] <https://pmc.ncbi.nlm.nih.gov/articles/PMC3457925/>

**Joining many datasets**
- [M1] <https://xia2.github.io/multiplex/index.html>, <https://xia2.github.io/multiplex/multiplex_filtering.html>, <https://xia2.github.io/multiplex/intensity_based_clustering.html>, <https://xia2.github.io/multiplex/custom_clustering_via_html.html>
- [M2] <https://pmc.ncbi.nlm.nih.gov/articles/PMC9159281/>
- [M3] <https://pmc.ncbi.nlm.nih.gov/articles/PMC3727331/> and <https://legacy.ccp4.ac.uk/tutorials/tutorial_files/blend_tutorial/BLEND_tutorial.html>
- [M4] <https://wiki.uni-konstanz.de/xds/index.php/Xscale_isocluster>
- [M5] <https://wiki.uni-konstanz.de/xds/index.php/Xdscc12>
- [M6] <https://pmc.ncbi.nlm.nih.gov/articles/PMC5930351> and <https://github.com/keitaroyam/yamtbx/blob/master/doc/kamo-en.md>
- [M7] <https://pmc.ncbi.nlm.nih.gov/articles/PMC6337882/>
- [M8] <https://pmc.ncbi.nlm.nih.gov/articles/PMC10324489/>

**Serial data**
- [X-SSX] <https://xia2.github.io/serial_crystallography.html> and <https://dials.github.io/ssx_processing_guide.html>
- [C1] <https://raw.githubusercontent.com/taw10/crystfel/master/doc/articles/online.rst> and <https://raw.githubusercontent.com/taw10/crystfel/master/doc/man/indexamajig.1.md>
- [C2] <https://pmc.ncbi.nlm.nih.gov/articles/PMC11707691/>
- [C3] <https://pmc.ncbi.nlm.nih.gov/articles/PMC4886993>

**Fragment screening**
- [F1] <https://pmc.ncbi.nlm.nih.gov/articles/PMC5349439/>
- [F2] <https://pmc.ncbi.nlm.nih.gov/articles/PMC5413968/> and <https://pandda.bitbucket.io/pandda/manual.html>
- [F3] <https://github.com/xchem/fragalysis-backend/blob/staging/viewer/models.py> and <https://xchem-align.readthedocs.io/en/latest/USER-GUIDE.html>
- [F4] <https://pmc.ncbi.nlm.nih.gov/articles/PMC8171072/> and <https://github.com/FragMAX/FragMAXapp>

**Predicted models; agents**
- [A1] <https://alphafold.ebi.ac.uk/api/openapi.json>
- [A2] <https://phenix-online.org/documentation/reference/process_predicted_model.html>
- [A3] <https://pmc.ncbi.nlm.nih.gov/articles/PMC10478639/>
- [AG1] <https://arxiv.org/abs/2509.17255>
- [AG2] <https://arxiv.org/abs/2412.18161>

**Web page in a pip package**
- [W1] <https://raw.githubusercontent.com/jupyterlab/jupyterlab/main/pyproject.toml>
- [W2] <https://raw.githubusercontent.com/jupyter/notebook/main/pyproject.toml>
- [W3] <https://raw.githubusercontent.com/mlflow/mlflow/master/pyproject.toml> and <https://raw.githubusercontent.com/mlflow/mlflow/master/mlflow/server/__init__.py>
- [W4] <https://raw.githubusercontent.com/apache/airflow/main/airflow-core/pyproject.toml>
- [W5] <https://raw.githubusercontent.com/PrefectHQ/prefect/main/pyproject.toml> and <https://raw.githubusercontent.com/PrefectHQ/prefect/main/src/prefect/server/api/server.py>
- [W6] <https://raw.githubusercontent.com/gradio-app/gradio/main/pyproject.toml>
- [W7] <https://raw.githubusercontent.com/tensorflow/tensorboard/master/DEVELOPMENT.md> and <https://pypi.org/pypi/tensorboard/2.21.0/json>
- [W8] <https://hatch-jupyter-builder.readthedocs.io/en/latest/source/get_started/config.html>

**Tool interfaces**
- [T1] <https://packaging.python.org/en/latest/specifications/entry-points/>
- [T2] <https://pluggy.readthedocs.io/en/stable/>
- [T4] <https://nf-co.re/docs/guidelines/components/modules>
- [T5] <https://www.commonwl.org/v1.2/CommandLineTool.html>
- [T6] <https://docs.galaxyproject.org/en/master/dev/schema.html>
- [T8] <https://raw.githubusercontent.com/cctbx/dxtbx/main/pyproject.toml>
- [T9] <https://zocalo.readthedocs.io/en/latest/readme.html> and <https://raw.githubusercontent.com/DiamondLightSource/python-zocalo/main/pyproject.toml>
- [T10] <https://github.com/olofsvensson/edna2> and <https://raw.githubusercontent.com/olofsvensson/edna2/main/src/edna2/tasks/AbstractTask.py>

**Job queues**
- [Q1] <https://huey.readthedocs.io/en/latest/contrib.html>
- [Q2] <https://procrastinate.readthedocs.io/en/stable/>
- [Q3] <https://distributed.dask.org/en/stable/quickstart.html> and <https://distributed.dask.org/en/stable/tls.html>
- [Q4] <https://www.prefect.io/docs/v3/concepts/server> and <https://www.prefect.io/docs/v3/concepts/workers>
- [Q5] <https://docs.gitlab.com/runner/register/>
- [Q6] <https://python-rq.org/> and <https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/index.html>

---

## 11. Decisions made after this document was written

The maintainer answered the open questions of the first version's section 9.1 on 2026-11-27. Sections 1 to 10 were revised on 2026-11-28 to match the answers below, so the earlier sections and this record now agree. The numbered decisions below are kept as they were written, as the dated record of what was decided. Where it refers to "the feedback table", "the summary" or a numbered question, it means those of the first version.

1. **Which result is the answer when several tools reduce one run.** One pipeline per site is set as the standard for the collection software, and its result is the answer sent. Inside rapd3 any number of integration pipelines may exist side by side. A group can choose to have more than one integration run automatically on every dataset it collects. The standard pipeline's job runs first; a group's extra integrations run after it.
2. **No processing during collection.** Both NE-CAT beamlines will write NXmx files. rapd3 starts work when the file is complete. A live detector stream will exist, but rapd3 does not use it: the maintainer judges that the extra speed from processing while collecting is not worth the complication. This removes the "during a run" row from the feedback table in section 3 and the target of a first integration answer within 60 seconds of the run starting. The requirement at risk numbered 1 in the summary no longer applies. Final data within 2 minutes of the last frame now depends wholly on how fast the standard tool processes a complete dataset on one machine.
3. **The automatic search against known structures is split.** The unit-cell lookup against the PDB and a contaminant list is feedback and belongs to the after-run checks of the first release. The Phaser test that confirms a match by solving belongs to structure solution, later. When structure solution arrives it is an automatic task, started by rapd3 from the project and sample information (for example a known protein or reference model), not only something a person requests.
4. **NE-CAT cuts over only when structure solution exists in rapd3.** The maintainer sees no reason to put structure solution off, so it is built straight after the core and is part of what must be ready before the switch. What must exist: the automatic test of a reference or predicted model from the sample information against the data ("it solves" or "it does not"), and the difference-map step for ligands. Experimental phasing (SAD) does not hold up the switch. RAPD 2 is not kept running for structure-solution requests after cut-over.
5. **The compute pool is mixed.** NE-CAT will have several kinds of compute machine, some chosen for snapshots and some for mxi. The plan is for them to share storage with the beamlines, so image files are read in place. Consequences for the requirements: a machine joining the pool states which kinds of job it takes and what it has (programs, cores, GPU); jobs are sent only to machines that take that kind; snapshot machines are not given integrations, so snapshots do not queue behind them. Each timing target is to be measured on the actual pool before it is promised to the collection software.
6. **How a dataset group comes into being.** Three ways, in this order of authority. A group named by the collection software is used as given. Where none is named, rapd3 forms groups by a default rule of "same sample". A person can add or remove members afterwards, or make a group by hand; the summary is recalculated and the change is recorded. For fragment screening the group comes from the project: one protein, many crystals, each with its ligand. Open: whether NE-CAT's sample records identify a sample finely enough for the default rule, for example several crystals on one loop or mesh.
7. **Sample information and decisions are exchanged in a shared standard.** rapd3 and the systems around it (collection software, sample and experiment records) use a common format for sample and experiment information, not one defined by rapd3 alone and not NE-CAT's internal records. rapd3 is built so that an adapter can supply the same information at a site that is less integrated, down to a person entering it or a file. Open: which standard. This document found no settled one and did not examine MXLIMS (section 9.2), so the candidates still need to be read and compared.
8. **The shared standard is the Authenticator project's sample and project schemas.** These are NE-CAT's records of samples and projects (in the Authenticator repository: `src/samples/schemas/sample.schema.ts` and `src/projects/schemas/project.schema.ts`, read at commit `944e0d0e`, 2026-11-23). rapd3's own copy of sample and project information uses the same field names and meanings.
   - **What they already give rapd3 (verified from the schema files).** A sample has a name, a group, one project, a puck and position, a status with history (created, loaded, queued, skipped, screened, collected), and lists of session and result ids. A project has the protein sequence, reference models (`pdbs` and uploaded files), expected unit cell and space group, the heavy element, a ligand, the kind of collection (native, SAD, MAD, serial), the intended kind of structure solution, a required resolution, collection settings for automatic mode, and two switches, one for processing and one for structure solution.
   - **What they do not hold (verified absent).** No dataset group between project and sample. The ligand is one text field on the project, not on the sample, so a fragment campaign of one protein with a different ligand per crystal cannot be described. A sample is a puck position; there is no identity for several crystals on one loop or mesh. There is no place for RAPD's decisions, only the ids of results.
   - **Points to watch (inference).** The schemas are database definitions inside one application, not a published exchange format, so "shared standard" here means shared field names and meanings. Samples and projects refer to results by MongoDB id, so if rapd3 stops using MongoDB its result ids must still be storable there. Sample records are versioned (a `current` flag, one project per sample version), so rapd3's copy should say which version it copied.
9. **Where the missing pieces live.** Ligand per sample: added to the Authenticator's sample schema, and copied by rapd3. A group name declared before collection: an optional field on the Authenticator's sample; groups formed by rule or by a person afterwards live in rapd3. Crystal within a sample: rapd3, arriving with the run from the collection software. Decisions and results: rapd3, with the Authenticator keeping only ids. Not yet stated: who must agree to the Authenticator schema changes.
10. **Smaller RAPD 2 features** (accepted "for now", so open to change). Projects inside RAPD: replaced by the Authenticator's projects; rapd3 shows results by project from its copy and has no project editor. Re-indexing a snapshot on request: first release, narrow, using the same mechanism as re-integration on request. Processing data from the command line: first release. Marking results (pinning one to carry forward, hiding one as junk): first release. Public share links for people outside the group: later. Crystal re-orientation angles for a minikappa goniometer: out, unless a beamline uses one. AI agents running pipelines on the local machine: kept, through the worker and the command line.

Two further points arose from the counts in section 6.3 and are recommendations, not decisions. The maintainer has not confirmed either. They appear in sections 3.1 and 3.2 marked as unconfirmed, and in section 9.1 as question 8. First, "final data within 2 minutes of the last frame" is stated for a typical dataset, with slower cases expected and reported as such. Second, a negative answer should say why (nothing there, too weak, several lattices, or the tool failed), because more than half of snapshots end in "could not index" and automated collection needs to tell "move on" from "try again".

### 11.1 Decisions of 2026-11-29

The maintainer read sections 1 to 10 and gave these on 2026-11-29. Sections 1, 3.1, 3.5, 3.6, 5.1 and 5.2 were edited to match on the same day.

11. **rapd3 waits to be told.** It processes data when it receives a signal that they are ready. The signal can come from software that belongs with rapd3, such as a sender at a beamline or the command line, but that software is not part of rapd3's core. The maintainer's reason: building the watching of beamlines into the core is part of why RAPD 2 became unwieldy. Inference: in RAPD 2 the beamline's monitors live inside the main code (`src/sites/monitors/`), and the control process both takes their events and decides what runs (`src/control/controller.py:431-739`).
12. **Processing during collection is out for now, not for good.** Decision 2 stands for the present. Whether rapd3 later processes a run while it is being collected, or reads the detector's live stream, depends on how the processing programs develop. Nothing in the design should rule it out.
13. **SAD may never be a requirement.** Experimental phasing is no longer listed as later work. It is not planned; if it is wanted, it is a pipeline like any other.
14. **Projects span sessions.** A project is not tied to a session. Its samples, datasets and results come from as many sessions as it takes.
15. **Wrappers and pipelines.** Each crystallography program rapd3 uses has one wrapper, and pipelines use programs only through wrappers. This is the split RAPD 2 names (a plugin "wraps a single external program"; a pipeline "coordinates a series of actions": RAPD 2's `CLAUDE.md`) but does not keep, since some pipelines run their programs themselves (`src/pipelines/mxi/pipeline.py:262`).
16. **Outside systems display rapd3's results.** rapd3 has its own web page, and it also sends outside consumers, such as NE-CAT's remote system, what they need to display its information themselves: progress, results with their statistics, plots and files.
17. **A shared, permanent record that others read.** A private database inside the hub is fine, but on its own it gives too little permanence and too little interoperability. rapd3 also keeps a shared database that other systems can read but not write. Ids are kept the same across systems. Every record carries a version number for its shape, so systems can use several shapes of the same data and move from one to the next at their own pace. MongoDB can be used. This sits with section 5.1: the core still needs no MongoDB, because the shared database is written by a separate package.
18. **No Redis in the core.** RAPD 2 uses Redis to pass jobs, results, updates and heartbeats between its parts. rapd3 does not: workers talk to the hub over HTTP, and live updates come from the hub's record of events. Redis stays where a site's other systems already use it, in a site package: at NE-CAT the sender reads the beamline's streams from Redis, and rapd3's events can be written to a Redis stream for remote and the collection software if they want them there (`docs/adr/0002-no-redis-in-the-core.md`). *Superseded on 2026-11-30 by decision 19.*

### 11.2 Decision of 2026-11-30

19. **Redis carries the messages between rapd3's own processes.** Signals from senders, record changes from a site's adapter, jobs, claims, heartbeats, progress, result summaries, cancels and the hub's events travel on Redis streams read through consumer groups. The hub's store stays the record of every job, and the hub its only writer. People, the command line and agents still reach the hub over HTTP with sign-in. The maintainer's reasons: NE-CAT already runs Redis; one messaging system everywhere; and a single laptop must not need Redis. So the core has one set of message operations with two back ends: Redis for a pool of machines, and a local one on SQLite for a single machine. Ease-of-use target 1 (section 5.1) still holds. This replaces decision 18 (`docs/adr/0003-redis-for-messages-between-rapd3-processes.md`).

### 11.3 Decisions of 2026-12-01

20. **Planner rules are Python plugins.** The rules that decide which jobs follow a signal or a finished job are small pieces of Python, installed and found the way pipelines are, not rules kept as data. A rule only proposes jobs; the hub creates them and keeps every rule of the queue. Settings stay data. The reason: workflows after phase 1 need to wait for a group's members, retry with other settings and act on a whole campaign, which rules as data cannot say (`docs/adr/0004-planner-rules-are-python-plugins.md`).

21. **A group's combine jobs are limited by the machines free to run them.** For each group and combine pipeline, at most one combine job waits, and members that arrive while it waits join it. Whenever a suitable machine is idle the waiting job starts, even if an earlier combine for the group is still running; a site may set a ceiling. Combines rank below a run's standard `reduce`. An earlier combine still running is left to finish, and the group's summary shows the finished result covering the most members (`docs/adr/0005-group-combines-limited-by-free-machines.md`).

### 11.4 Decisions of 2026-12-02

22. **Workers take named pipelines and are chosen by rank.** No kinds or labels; a job qualifies for a worker by pipeline, programs and versions, storage location and minimum priority, and rank chooses among them (`docs/adr/0006-workers-take-named-pipelines-and-are-chosen-by-rank.md`).

23. **What a result holds.** Each question's summary is a versioned contract model that the hub checks; files are referenced by role; a running job reports a partial summary in the same model; display blocks are for presentation only (`rapd3-result-summary.md`).

24. **Provenance is hash-linked, like a blockchain without consensus.** Each result's record hash covers the results it was built on, and every accepted result is entered in a hash-chained ledger whose head can be published outside the hub (`docs/adr/0007-hash-linked-results-and-a-ledger.md`).

25. **One hand-over format for each file role.** Less common formats are funnelled into a few well-defined types, and only where a file fills a role, so that later steps by programs and people are simpler (`docs/adr/0008-one-hand-over-format-per-file-role.md`).

26. **rapd3's results only.** RAPD 2's results are not imported into rapd3's record. They stay viewable from RAPD 2's database, kept read-only (C14).

### 11.5 Decisions of 2026-12-03

27. **The NE-CAT feed reads the Authenticator's database directly.** A read-only role limited to six collections, change streams for each change, a full comparison at start-up and nightly, password hashes stripped by the server. rapd3 writes nothing back; remote finds rapd3's results in the shared record (`docs/adr/0009-necat-feed-reads-the-authenticators-database.md`).
28. **NE-CAT signs in through the Authenticator's OpenID Connect provider**, not Auth0. The token gives identity only; groups and roles come from the fed records (`docs/adr/0010-necat-sign-in-through-the-authenticators-oidc-provider.md`).
29. **Processing never waits for a feed.** A dataset naming a session or sample rapd3 does not yet know is processed at once, visible to staff only until the record arrives.
30. **Phase 1's records** are users, groups, memberships, sessions, projects, project files and samples; dewars, pucks and shipping stay with NE-CAT.

### 11.6 Decisions of 2026-12-04

31. **Real-data tests run on a GitHub self-hosted runner at NE-CAT,** limited to pushes, the merge queue and manual runs, in a fresh container per job. A fast set must pass to merge; the full set runs nightly and gates releases. The datasets are public NXmx data and NE-CAT staff datasets on test crystals, never users' data (`docs/adr/0011-real-data-tests-on-a-self-hosted-runner.md`).
32. **Site packages are public, site configuration private.** `rapd3-necat` is published under `sites/necat/` so other sites can follow it; NE-CAT's configuration and anything from its production data stay in NE-CAT's GitLab (`docs/adr/0012-site-packages-public-site-configuration-private.md`).

### 11.7 Decisions of 2026-12-05

33. **Hashed provenance holds no personal data, and each result has an input hash.** Who asked is a record id; names, emails and free text stay outside what any hash covers, so they can be removed without breaking a chain. The input hash covers the pipeline, settings, inputs and program versions, so the same request can be found again and differing results noticed (ADR 0007 as amended).
34. **NE-CAT chooses its machines; rapd3 measures them.** NE-CAT tests machines for speed and adds them to the pool. `rapd3 worker benchmark` runs each pipeline's timed path on the reference data, the hub keeps the result, and among workers of equal rank the faster is preferred (ADR 0006 as amended).
35. **The broadcast reaches NE-CAT's systems in phase 1b.** After the trial beside RAPD 2, remote shows rapd3's results live and on demand beside RAPD 2's, necat-stats counts them, and users get rapd3's files. Outside systems read rapd3's events and shared record; nothing is written in RAPD 2's shapes (`docs/adr/0013-outside-systems-read-rapd3s-published-outputs.md`).
36. **Snapshots are the next phase after phase 1.** Indexing and strategy come before the storage-and-pipelines goal, because RAPD 2 cannot be retired without them; that goal and those after it move one phase later.
37. **Where data are kept later is left open on purpose.** A storage location may be a directory or another kind of store, a dataset may be kept in several, and a worker needs only outbound connections to the hub, so the phase 3 storage can be whatever NE-CAT chooses.

### 11.8 Decisions of 2026-12-06

After a review of the phase 1 plan (P 8.1, decisions 28 to 37).

38. **A finished job is never lost silently, and a worker speaks only for itself.** A worker lets go of a job only when the hub confirms it has recorded the result, and the hub checks every heartbeat against what it thinks each worker is doing. Each worker reports on its own stream, which no other can write, and its HTTP credential reaches only the job it holds (ADR 0014).
39. **A dataset is one thing wherever its files are.** It has its own id and may be kept in several places (P 3.2).
40. **What a result names is kept as long as the result.** Large files go to a site's results location; other files a program leaves are kept for a set time and stay listed after they go (P 3.2).
41. **Every file of a dataset is checksummed, without slowing the answer** (ADR 0007 as amended).
42. **R-free is honest about its free set.** DIMPLE uses the free set a project's model was refined against when the project has one, and says so when it does not (P 3.3).
43. **No unauthenticated hub on a network.** Until sign-in is configured the hub listens only on its own machine (P 5).

### 11.9 Decisions of 2026-12-20 to 2026-12-23

44. **MongoDB is rapd3's database**, on one machine too, and an outlet writes what outside systems read (ADRs 0015, 0016, 0019). This changes ease-of-use target 1: a machine that runs a hub needs a MongoDB server.
45. **Records of people and samples have one home**, and a connector joins it to rapd3 (ADR 0021).
