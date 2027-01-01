# rapd3: what a result holds

*Written 2026-12-02 in an interview with the maintainer. It fills in the contract's result (`rapd3-rebuild.md` section 5.1, "D 5.1" below): the summary for each question phase 1 builds, file roles and their hand-over formats, results in progress, display blocks and provenance. Two decisions have their own ADRs: hash-linked provenance and the ledger (ADR 0007), and hand-over formats (ADR 0008). P4 of `rapd3-phase1-components.md` is decided here (section 1).*

A **result** is what a finished job produced: its summary, display blocks, files and provenance. It is kept as it was made and never rewritten. The terms are in `GLOSSARY.md`.

## 1. Summaries are versioned contract models

- Each question's summary is a Pydantic model in the contract, named with its version: `reduce/1`, `fit-ligand/1`. Every result stores `summary_version`.
- **What makes a new version.** Adding an optional field keeps the version. Renaming or removing a field, changing its meaning or its units, or adding a required field makes a new one.
- **Old results are never rewritten.** Readers read every version they meet; the page has a renderer for each.
- **The hub checks.** It validates each summary against its model when the job finishes. A summary that does not validate makes the job `failed` with the reason "summary invalid", so a bad pipeline cannot put a malformed summary into the record.
- **A new question is a contract release,** not a change to the hub: its summary model, its file roles and its view. This decides P4 of `rapd3-phase1-components.md` section 5.1.
- **Shared parts.** Pieces used by more than one summary are models of their own: `Statistics`, `Resolution`, `CellSymmetry`, `Processing`, `Negative` and `FileRef`. A new version of a shared part is a new version of every summary that uses it.
- **Fixed units.** Lengths in Å, angles in degrees, completeness in percent, R values and correlation coefficients as fractions, B factors in Å², times in seconds.
- **`extras`.** Program-specific figures, such as XDS's ISa, go in `extras`, keyed `<program>.<name>`. Nothing reads them automatically; they are shown, and a figure that a consumer comes to depend on moves into the summary in a new optional field.
- **An unreported figure is `null`,** never zero or absent.

## 2. Which summaries phase 1 defines

Only `reduce/1` (mxi) and `fit-ligand/1` (DIMPLE). `characterise/1`, planned for phase 2, was added on 2026-12-22 (ADR 0018) (mxi, on snapshots): each image's angle and spots, the lattice with its alternatives, a resolution estimate from the spots and, later, a strategy (ADR 0018). The other three questions, `assess`, `combine` and `solve`, keep their one-line sketches in D 5.1 and get their shape when their first pipeline is built, under the rules here. Shapes written now would be guesses that the first real pipeline would break. `combine/1` will reuse `reduce/1`'s `Statistics`, `Resolution` and `CellSymmetry` unchanged and add the members, their standing and the clusters (ADR 0005), so merged data from one dataset and from a group compare in one table.

## 3. `reduce/1`

A reduction ends with merged data. `mxi-reduce` runs mxi and then `mxi merge`; there is no separate merge job. It runs no CCP4 program: if `mxi merge` writes no `FreeR_flag` column, `mxi-reduce` adds one with gemmi, and anything else DIMPLE needs is prepared in the DIMPLE job (*revised 2026-12-06*, P 8.1 decision 31; before, a CCP4 step here was allowed). Free-R flags in `reduce/1` are made fresh.

### 3.1 Statistics

`statistics.overall`, `statistics.inner` and `statistics.outer` are always present; `statistics.shells` is a list from low to high resolution. Each has the same fields, named after PDBx/mmCIF `reflns` and `reflns_shell`:

| Field | Meaning |
|---|---|
| `d_res_low`, `d_res_high` | The shell's limits, Å |
| `number_obs`, `number_unique` | Observed and unique reflections |
| `percent_possible` | Completeness, percent |
| `percent_possible_ellipsoidal` | Optional: completeness within an anisotropic cut's surface, percent |
| `multiplicity` | |
| `mean_i_over_sigma` | ⟨I/σ(I)⟩ after merging |
| `r_merge`, `r_meas`, `r_pim` | Fractions |
| `cc_half` | Fraction |
| `anom_percent_possible`, `anom_multiplicity`, `cc_anom`, `anom_slope` | The anomalous figures; `null` without anomalous pairs |

### 3.2 Resolution

| Field | Meaning |
|---|---|
| `d_high` | The limit used |
| `rule` | What set it: `cc_half` with its threshold, `i_over_sigma` with its threshold, `detector_edge`, `requested`, or `program_default` naming the program |
| `estimates` | Where CC½ falls to 0.3 and I/σ to 2.0, and any others the program gives |
| `anisotropic` | Optional: the limits along the principal directions |

The rule is a pipeline setting a site may set; the default is the program's own.

### 3.3 Cell and symmetry

| Field | Meaning |
|---|---|
| `cell` | a, b, c, α, β, γ, each with its standard uncertainty |
| `space_group` | Number and Hermann–Mauguin symbol, in the setting of the merged file |
| `reindex` | The operator applied, if any |
| `laue_group`, `laue_confidence` | The program's own figure; shown, not used for ranking across programs |
| `ambiguous_screw_axes` | Axes whose screw component the data could not settle |
| `alternatives` | Other space groups considered, best first, with their scores |
| `pseudo_symmetry` | Optional, when the program reports it |

These sit together under `cell_symmetry` in the summary (*2026-12-13*, as built).

Twinning belongs to `assess`.

### 3.3a A second treatment

`anisotropic` (*added 2026-12-24, optional*) holds the same measurements cut a second way: `program` (as `STARANISO`), its `version`, and a `statistics` and `resolution` of their own. The summary's other parts, and the `merged` file, are of the first treatment; the second's merged file is an `other` file with a label.

### 3.4 Processing

| Field | Meaning |
|---|---|
| `images_used` | First, last and count |
| `images_rejected` | Ranges, with reasons where given |
| `fraction_indexed` | 0 to 1 |
| `mosaicity` | `{value, unit, definition}`, the definition naming the program's meaning, such as `xds.reflecting_range_esd` or `dials.sigma_m`. Shown; not compared across programs |
| `geometry` | Refined distance (mm), beam centre (mm, NXmx frame) and wavelength (Å), each beside the header value it started from. Staff can see drift, and the pool page can flag a beamline whose refined centre keeps moving |
| `wilson_b` | Å², or `null` |
| `timing` | Wall-clock seconds for each step: the figures M0 and the 30-second target are measured with |

Anything else goes in `extras` until a consumer needs it.

### 3.5 Negative results

A job whose crystal says no is `negative`; software trouble is `failed`, with no summary.

- `negative.reason` is one of `no_diffraction`, `too_few_spots`, `could_not_index`, `could_not_integrate`, `too_few_reflections`, `scaling_failed`, `no_signal`, `merge_failed`.
- `negative.message` is a sentence for a person.
- `no_signal` (added 2026-12-22): the data scaled, but CC½ in the lowest-resolution shell is below the limit that cuts the resolution (0.3 unless set), so no resolution would pass; or, where there is no CC½, the mean I/σ(I) is below 1. The summary keeps its statistics and gives no resolution.
- The summary is filled as far as the job got: a dataset that indexed but would not integrate still has its cell.
- A new reason is a new optional value. A reader that meets a reason it does not know shows it as "other" with the message.

### 3.6 File roles

| Role | Required | Hand-over format |
|---|---|---|
| `merged` | On success | MTZ with a `FreeR_flag` column |
| `unmerged` | On success | Unmerged, scaled, multi-record MTZ with batches |
| `integrated` | No | The program's integrated reflections, when kept |
| `log` | Yes | UTF-8 text |
| `report` | No | Self-contained HTML |
| `other` | No | Any, with a label |

## 4. `fit-ligand/1`

DIMPLE places the project's model in the new data, refines it and lists the density the model does not explain. The summary reports figures and density; it does not judge whether anything bound.

| Part | Fields |
|---|---|
| `model` | Which project model was used (sha256 and the project file it came from), and how it was placed: `rigid_body` or `molecular_replacement`, naming the program |
| `refinement` | `r_work` and `r_free`, each `before` and `after`; RMS deviations of bonds and angles; `d_high` used; number of cycles; program and version |
| `free_set` | `reference`, with the sha256 and project file of the reference free set whose flags were copied and extended, and optionally how many reflections were `copied` and `extended` (*added 2026-12-14*), or `fresh`, the flags from the reduction. With `fresh`, R-free is shown as "free set not matched to the model", because the model was refined against another free set (*added 2026-12-06*, P 8.1 decision 31) |
| `blobs` | Ordered by score, largest first, up to a site limit (default 10). Each: `position` (orthogonal Å), `peak_sigma` (mFo–DFc), `volume` (Å³), `score`, and `nearest`: up to three residues as chain, number and name, with distance in Å. An empty list is a valid success |

- **No verdict on binding.** A rule that decides whether a ligand or fragment bound belongs later, to planner rules (ADR 0004) or the fragment-screening phase, where it can be tested against known hits. Until then people and later steps judge from `blobs`.
- **Negative reasons:** `no_model` (the project has none), `cell_mismatch` (the model's cell is too far from the data's), `model_did_not_fit` (R-free after refinement above a site threshold, default 0.50).
- **File roles:** `model` (required on success; mmCIF), `map_coefficients` (required on success; MTZ with 2mFo–DFc as `FWT`/`PHWT` and mFo–DFc as `DELFWT`/`PHDELWT`, REFMAC's labels, *2026-12-13*), `log`, `report` (optional), `other` with a label (blob pictures, a Coot script).

## 5. Files and hand-over formats

- **A file is referenced by role.** `files` is a list of `{role, name, sha256, size, format, where}`, where `where` is the hub and a URL, or a storage location and a path (P 3.2). Consumers ask by role, never by name: DIMPLE's input is "job <mxi>, role `merged`", and `job.offer`'s artefacts carry the role.
- **One hand-over format per role** (ADR 0008). rapd3 funnels the less common formats programs write into a few well-defined types, and only where a file fills a role:

  | Role | Format |
  |---|---|
  | `merged` | MTZ with `FreeR_flag` |
  | `unmerged` | Unmerged scaled multi-record MTZ with batches |
  | `model` | mmCIF |
  | `map_coefficients` | MTZ with 2mFo–DFc and mFo–DFc |
  | `log` | UTF-8 text |
  | `report` | Self-contained HTML |

- **Conversion lives in the wrapper** of the program that produced the file, and is recorded in provenance (section 8).
- **Native files are not uploaded.** They are copied to the site's results location, kept for a site-set time (30 days by default), and listed in provenance (P 3.2, decision 30). *Not yet built (2026-12-24):* the files stay in the job's folder, and none are listed.
- **Each role's definition includes its required columns and labels,** and the hub checks them when the job finishes. A missing column makes the job `failed`.
- **No extra convenience formats** in phase 1.

## 6. Results in progress

- Each `job.progress` for a finished step carries `summary_partial`: the same versioned model as the final summary, with only the fields reached so far. After indexing, `cell`, `space_group` and `processing.fraction_indexed`; after integration, mosaicity; after scaling, `statistics` and `resolution`.
- The hub checks types only, since any field may be missing mid-job, and keeps the latest partial on the job. The final summary in `job.finished` replaces it and gets the full check.
- The page and outside systems show a running job with the same renderer as a finished one, labelled "in progress, after <step>". A new pipeline gets live display without page code.
- **A partial is never a result.** If the job fails, its last partial stays on the job record for staff and is not written to the outlet's result records.
- Display blocks and files are not sent mid-job, except a log tail.

## 7. Display blocks

A small, fixed, versioned set of block types, defined in the contract:

| Type | Holds |
|---|---|
| `keyvalue` | Labelled values with units |
| `table` | Columns with units, and rows |
| `plot` | A Plotly figure as a plain object: data and layout, no scripts |
| `image` | A file of the result by role, or `other` label, with a caption |
| `text` | Short plain text: a log tail, a warning |
| `viewer3d` | A `model` role and a `map_coefficients` role |

- Each block has `type`, `title` and `version`. A new type is a contract release.
- An `image` may also hold what the page draws over the picture, so that a person can switch it off *(added 2026-12-31; optional, so its version stays 1)*: `marks`, a list of `{label, points}`, each point `[x, y]` as fractions of the picture's width and height from its top left corner, at most 5000 points in all; and `rings`, a list of `{label, centre, radius}`, the centre likewise but perhaps outside the picture, the radius a fraction of its width.
- All blocks of one result together are at most a site limit, default 256 KB. Larger data goes in a file.
- A reader that meets a type it does not know shows the title and "cannot display this block", and carries on.
- **Blocks are presentation only.** Anything a later step, a ranking rule or a search needs is in the summary or a file role, never only in a block. A pipeline need send no blocks; its question's renderer shows the summary.

## 8. Provenance

D 5.1's four parts stay: the request, the execution, the lineage and the inputs. They gain:

- **Execution: conversions.** For each hand-over file made from a native one, the native file's name, sha256 and format, and the conversion: program and command line, or `internal` with rapd3's function name.
- **Execution: natives.** What the program left, each with name, size and sha256, and its storage location and key on the results location. Enough to fetch one while it is kept, and to know it existed after it is cleaned.
- **Inputs.** An input from another job is `{job_id, role, sha256}`, not a path; lineage is taken from those job ids, so the two cannot disagree. Diffraction images stay as master file and image range. A project file, such as DIMPLE's model, is `{project_id, file name, sha256}`.
- **Settings.** The request records the settings as given and the complete settings after site and pipeline defaults. A rerun with the second set repeats the job; the page shows only what differs from the defaults.
- **Who asked, by id only (2026-12-05).** The request names the person or system by record id (`requester_id`) and never by name or email. Free text a person adds, such as a note on the request, is kept beside the result as an annotation, outside the hashed content (section 9).
- **Checks.** The hub refuses a result whose provenance lacks a part, whose input sha256 does not match the file it handed out, or whose converted role file has no conversion record. Each is `failed` with the reason.

## 9. Hash-linked results and the ledger

Decided with ADR 0007. The maintainer asked for a blockchain-like approach to provenance; rapd3 takes the two properties that matter and leaves out distributed consensus, which a single hub does not need.

- **`record_hash`.** sha256 over the canonical JSON (RFC 8785) of the summary, the file references with their sha256, the provenance, and the `record_hash` of every input result. *Widened 2026-12-13 by the maintainer, when the contract was built:* it also covers the display blocks, so a result's tables and plots cannot be changed unnoticed, and the result's ids, `question`, `summary_version` and `supersedes`. It is taken over the whole stored document except `record_hash` itself and `annotations`. Diffraction inputs enter through the sha256 of every file of the dataset, master and data files alike, with the image range used. *Made definite 2026-12-06 (P 8.1 decision 33):* the first worker to read a dataset hashes its files alongside the job, so the answer is not delayed; the record hash and the ledger entry follow when hashing is done, and the dataset keeps the checksums for later jobs. M0(a) measures the cost.
- **What the hash is computed over (2026-12-06).** The stored document as written, in canonical JSON. It is never recomputed by passing a stored result through a newer summary model, which would add fields as `null` and change the hash; `rapd3 verify` recomputes from the stored bytes. Annotations, copied display values such as names, and any copy of a record written in a second shape version during a transition are outside the hash. Results form a Merkle DAG: a DIMPLE result's hash covers the mxi result it used, and through it the data.
- **`input_hash` (2026-12-05).** sha256, by the same canonical JSON, over what the job was asked to do: the pipeline and its version, the complete settings after defaults, the `record_hash` of each input result, the checksums of the diffraction inputs and of any project file, and the program versions the worker reported. It leaves out where, when and for whom the job ran. Two jobs with the same `input_hash` were asked the same thing, so:
  - **it is a cache key.** The hub can find an earlier result for the same request. Whether a planner rule or a person may take that result instead of running the job again is a policy for later; the hash only makes it possible.
  - **it shows non-determinism.** Results with the same `input_hash` but different summaries are expected (GPU arithmetic and thread order differ between runs), but they are listed for staff with the fields that differ, so that a large difference is noticed.
  - It is part of the provenance, so the `record_hash` covers it.
- **No personal data in hashed content (2026-12-05).** What a hash covers can never be changed without breaking every hash after it, so it holds ids, settings, figures and checksums only. Names, emails and free text are kept outside it: in the people records, or as annotations on the result, which can be corrected or removed when a person asks or when data were taken in by mistake. An annotation's change is recorded, but it touches no hash.
- **The ledger.** The hub appends each accepted result's `record_hash` to an append-only ledger of `{seq, record_hash, prev_entry_hash, time}`, kept in its database.
- **Anchoring.** The hub publishes the ledger's head (seq and hash) as an event daily and on demand. A site may copy it somewhere it does not control (remote, a mailing list, a public timestamp service), so that not even the hub's operator can rewrite history unnoticed. Optional, per site.
- **Corrections** never edit a result. A newer result supersedes the older with a `supersedes` link; both stay in the chain.
- **`rapd3 verify <result>`** recomputes hashes back through the lineage to the data, checks the files still on storage against their sha256, from a machine that can read their location, and checks the result's place in the ledger. The hub records the sha256 a worker reports for a file on storage but does not claim to have checked a file it cannot read; the copier checks each file's sha256 as it copies.
- **What it does not promise.** A deleted file cannot be recovered, only shown to be missing. A matching hash shows a result is unchanged, not that it is right. A rerun will not reproduce a `record_hash`, because outputs are not byte-identical between runs; "reproduced" means the same `input_hash` with a summary within tolerance. Signatures by individual workers wait until a site asks for them.

## 10. rapd3's results only

The record holds only results rapd3 made, each with full provenance and in the ledger. RAPD 2's results are not imported. This amends ADR 0001 and decision 5 of the phase 1 plan.

- When RAPD 2 is retired, its processing stops and its MongoDB database becomes read-only and is kept. A small read-only viewer serves the old results (RAPD 2's present result pages, cut down, or remote's display); their files stay where they are. This is how requirement C14, "old results stay viewable", is met.
- Remote and other consumers resolve a result id by looking in rapd3's record first and then in RAPD 2's database. That code lives in remote. The ids cannot collide: both are fresh MongoDB object ids.
- A person who wants an old dataset in rapd3 asks rapd3 to process it again, if the images still exist. The new result is an ordinary rapd3 result.
- `rapd3-legacy`, the import step and its effort are dropped from D 5.3, D 7 and D 8.3.
