# rapd3: the sample sheet, and entering projects, pucks and samples

*Started 2026-12-23. The records, the sheet, the web pages and the connector are built (section 10); the changes in other systems are not. It covers NE-CAT's spreadsheet of projects, pucks and samples, uploading it to rapd3, and creating and editing the same information on rapd3's website. The maintainer's decisions are in section 9; everything else is a recommendation.*

References: PS = `rapd3-people-and-samples.md`, P = `rapd3-phase1-plan.md`, W = `rapd3-web-design.md`, ADR = `docs/adr/`. Read from these commits: the Authenticator's `main` at `954266c2`, and remote2's `remote-as` at `9d48715`. Statements about their behaviour come from reading the code, not from running it. All names in examples are made up.

## 1. Summary

1. **The sheet is remote2's own template**, `remote-as/assets/samplesheet.xlsx`, version 1.2 by its hidden list tab. The Authenticator already imports it. The copy examined is blank: it has headings, lists and instructions, and no group's data.
2. **Most of it already has a place in rapd3.** Of its 24 columns (19 on the project tab, 5 on each puck tab), 22 map to fields rapd3 had. Two were added: `collection_strategy` and `collection_energy`.
3. **rapd3 keeps no puck records** (*2026-12-23*). The Authenticator keeps them at NE-CAT. rapd3 needs only the puck's name and position on each sample, as now, so P decision 21 stands.
4. **What the sheet lacks most** is a ligand for each sample and any identity that survives an edit. It also cannot carry the reference model that DIMPLE needs. The group is not in it either.
5. **Upload and web entry are one thing.** Reading a sheet fills the same draft that the web grid edits. One check says what would change, and one save writes it, all together. An error can be corrected on the page instead of in Excel.
6. **At NE-CAT, sheets can be uploaded in both places, remote and rapd3** (*decided by the maintainer, 2026-12-23*). Collection reads the Authenticator's records, and runs arrive carrying its sample ids, so what is entered in rapd3 is made in the Authenticator, through a connector that another site can replace (section 6.8).

## 2. What is in the workbook

| Tab | Contents |
|---|---|
| `Projects` | A title row over two blocks ("Data Collection", "Data Process"), headings in row 2, one project a row from row 3. Column I is a blank spacer. A text box holds the instructions. |
| `Puck1` to `Puck7` | Headings in row 1 and positions 1 to 16 in rows 2 to 17. The puck's name goes in A2, and A3 to A17 are formulas that repeat it. The tab is protected, without a password. The same instructions are in a text box. |
| `Sheet2` (hidden) | The version (1.2) and the choices: 2 collection types, 2 strategies, 118 elements, 2 experiment modes, 2 solution types, 65 space groups (exactly the 65 a chiral molecule can have) |

There are no hidden rows or columns, cell comments or named ranges beyond a leftover filter.

**Rules the instructions give:** a project name is mandatory and unique. Every sample needs a project, an experiment mode and a unique name. An empty position is written `empty`. Energy is 6,000 to 20,000 eV, 12,662 by default.

**Where the workbook is weak:**

- Excel checks a value only when it is typed. A pasted value passes unchecked, and "mandatory" and "unique" are not checked at all.
- `min_res` and `required_res` show the energy column's message, and nothing is checked.
- The text says "Automated"; the list says `auto`.
- Excel rewrites some entries itself. `1E10`, a valid form of PDB code, becomes 10,000,000,000; a sample called `3-4` becomes a date; a ligand code `004` becomes 4.
- Seven pucks at most.

**What the present importer does with it** (Authenticator, `src/spreadsheets/spreadsheets.service.ts`). These matter because the same file will be used in both places:

| Behaviour | Consequence |
|---|---|
| Every tab except `Projects` and `Sheet2` is a puck if its A2 is filled | A tab that rapd3 adds must leave A2 empty |
| The column is headed `Pdbs`, the schema's field is `pdbs`, and nothing maps one to the other | PDB codes appear to be dropped. This may be part of why no project held a model code (PS 2.8) |
| The energy check reads a column called `energy`, which the sheet does not have | Energy is never checked |
| A cell with any of its six values missing is dropped without a message | A user believes the cell was given |
| Seven of the sheet's 65 space groups are unknown to it (P4222, P42212, F4132, P432, P4232, P4332, P4132) | Refused, though offered in the list |
| A same-named puck made in the last 7 days is overwritten: its samples are marked deleted and made again | A corrected sheet can break the link between a sample and data already collected from it |
| Errors name the project or sample, not the cell | The user has to search for them |

## 3. Each column, and where it goes

"Have" means the field is on rapd3's record now (`rapd3.hub.people`).

### 3.1 `Projects`

| Column | rapd3 | State | On reading |
|---|---|---|---|
| `project_name` | project `project_name` | Have | Mandatory; unique in the sheet |
| `collection_type` | `collection_type` | Have | `Native`, `Anomalous` → upper case. The Authenticator's enum says otherwise (PS 2.8) |
| `structure_solution_type` | `structure_solution_type` | Have | `MR`, `SAD` |
| `collection_strategy` | — | **Add** | `Single point`, `Multiple point` |
| `collection_energy` | — | **Add** | eV, 6,000 to 20,000; blank stays blank, never filled with the default |
| `element` | `element` | Have | Must be an element's symbol |
| `min_res` | `min_res` | Have | Å. The poorest diffraction worth collecting automatically |
| `required_res` | `required_res` | Have | Å. Once reached, the project's remaining samples are skipped |
| `spacegroup` | `spacegroup` | Have, unchecked | Must be a space group gemmi knows; kept in the sheet's spelling, with `H3` read as `R3` |
| `unit_cell.a` … `.gamma` | `unit_cell` | Have | Six columns, one field. Angles the space group fixes are filled in, and the preview says so. Otherwise a partial cell is an error, not dropped |
| `ligand` | `ligand` | Have | The PDB's component code |
| `Pdbs` | `pdbs` | Have | Split at commas; each checked for the form of a PDB code |
| `protein_seq` | `protein_seq` | Have | One or more chains: FASTA, or split at commas or new lines. Spaces removed, letters checked |
| `comments` | `comments` | Have | As given |

### 3.2 Puck tabs

| Column | rapd3 | State | On reading |
|---|---|---|---|
| `puck_name` | sample `puck_name` | Have | Read from A2. NE-CAT's one rule for puck names applies: look-alike dashes become `-`, spaces become `_`, upper case, then only `A-Z 0-9 _ -` |
| `puck_pos` | sample `puck_pos` | Have | 1 to 16, once each in a puck |
| `sample_name` | sample `sample_name` | Have | `empty` in any case, or blank, is no sample. Letters, digits and `_` only, as remote requires, because the name goes into file names |
| `experiment_mode` | sample `experiment_mode` | Have | `manual` or `auto`; `automated` is taken as `auto` |
| `project_name` | sample `project_id` | Have | Found among the sheet's projects, then among the group's |

The rule for puck and sample names is NE-CAT's, so it is a setting of the site, not of the core.

### 3.3 A different idea of a project

The sheet calls a project "a group of samples to be collected and processed in a similar manner (e.g. replicate crystals of same ligand complex)". rapd3's glossary calls it a group's study of one target. By the sheet's meaning, a screen of 300 ligands is 300 projects, each repeating the sequence, cell and model. rapd3 keeps its own meaning, and a ligand on each sample removes the need for the other. Sheets that do use one project for each ligand still work.

## 4. Pucks: a name and a position, not a record

*The maintainer's rule, 2026-12-23:* the Authenticator keeps the puck records, and rapd3 stores information about pucks only if it needs it. An earlier draft of this note proposed a puck record in rapd3. By that rule it goes.

- **Processing does not need pucks.** A run is matched to its sample, and results are grouped by sample and project. The puck's name and position help a person recognise the sample.
- **Entering samples needs only the name and position.** A puck, for the grid and the sheet, is the group's *current* samples with the same `puck_name`.
- **A puck filled again:** the samples of the earlier filling are marked not current. They are not retired, and their data stay with them. Where a feed sends its own puck id, the sample keeps it as a plain reference (PS 4.1), which also tells two fillings apart.
- **At NE-CAT** the connector finds or makes the puck in the Authenticator from the name and position.

**What this gives up:** renaming a puck changes up to 16 samples instead of one record, saved together, and rapd3 has nowhere to keep a comment on a puck. If rapd3 later needs more about pucks, this is where to start again.

## 5. What is missing from the sheet

Judged by what rapd3 does with the information.

### 5.1 Must have

| Missing | Why | Where it should come from |
|---|---|---|
| **The group** | Every project and sample belongs to one, and it decides who sees them | Chosen when uploading, never guessed from the file |
| **A ligand for each sample** | One target with a different ligand on each crystal cannot be described. rapd3's sample already has the field | Puck-tab column `ligand`, new in version 1.3 |
| **An identity that survives an edit** | Without it a renamed sample looks like one removed and another added, and its data stay with the old one | Record ids in a hidden tab of every sheet downloaded from rapd3 |
| **The reference model** | DIMPLE runs only for a project with a model *file*. A PDB code does not start it | A file on the project's page. The preview says which projects have none |

### 5.2 Nice to have

| Missing | Use | Recommendation |
|---|---|---|
| `group_label` for a sample | Which samples' datasets belong together; rapd3 has the field | Add the column |
| `sample_priority` | Order of collection; rapd3 has the field and the Authenticator's importer already reads this column | Add the column |
| `conditions`, `comments` for a sample | Crystallisation, cryoprotectant, soak, notes; rapd3 has both | Add the columns |
| The session | Which beamtime it is for | Optional choice when uploading; goes to `session_ids` |
| A reference free set | Keeps R-free honest across a project's datasets | On the project's page, beside the model |
| The ligand's structure (SMILES or a restraints file) | A new compound has no PDB code, and fitting it needs restraints | Later, with ligand fitting |
| Fetching a model by PDB code | Saves the user a step | Later, and only on a button: it tells an outside service what the group works on |
| MAD, inverse beam, several energies; serial collection | The lists offer only MR or SAD, and native or anomalous | Leave until collection asks |
| Pin barcode, dewar, hazards | Shipping and safety | Stay with NE-CAT |

### 5.3 Given, but not yet used

The sheet's space group, cell and `Anomalous` match settings that `mxi-reduce` has (`space_group`, `cell`, `anomalous`), but today's rule proposes a reduction with the site's fixed settings and reads none of the project. Uploading a cell will not change processing until that is decided. It is separate work: an anomalous project should probably be scaled with Friedel mates apart, while forcing an expected space group could hide that a crystal is something else.

## 6. The upload

### 6.1 One path for sheets and pages

```mermaid
flowchart LR
  file["Sheet (.xlsx)"] -->|read| draft["Draft: projects, pucks, samples<br/>held in the browser"]
  grid["Web grid"] <--> draft
  draft -->|check| plan["Plan: what would change,<br/>and problems by cell"]
  plan -->|correct| draft
  plan -->|save| records["Records, history, events<br/>in one transaction"]
  records -->|download| file
```

| Call, under `/api/v1/groups/{id}/sample-sheet` | Does | Writes |
|---|---|---|
| `POST …/read` | A file → a draft, with the tab and cell each value came from | Nothing |
| `POST …/check` | A draft → the plan and its problems, with a fingerprint of the plan | Nothing |
| `POST …/save` | The draft and the fingerprint → saved. If the plan would now differ, because someone changed a record meanwhile, 409 and the new plan | Everything, or nothing |
| `GET …/download` | A sheet: blank, or holding chosen projects and pucks | Nothing |

The command line gets the same: `rapd3 samples check FILE`, then `save`. Agents can send a draft without making a spreadsheet.

### 6.2 Reading the file

- **`.xlsx` only**, read by `openpyxl` with `defusedxml` (new dependencies). A size limit applies before and after unpacking. Formulas are never run: a formula's saved value is used, and A3 to A17 are ignored in favour of A2.
- **Columns are found by heading**, not position, ignoring case, so `Pdbs` is `pdbs`. A heading rapd3 does not know is reported as "not kept". Any tab with the puck headings is a puck, so more than seven work, and so do sheets without the new columns.
- **Excel's own changes are caught.** A date where a name belongs, a number among the PDB codes, or a numeric ligand code is an error that says what happened: "Excel turned this into a date; format the cell as text".
- A numeric cell is a name too: `171` is read as `171`, not `171.0`.

### 6.3 Matching rows to records

Always within the chosen group, in this order:

1. **By id**, if the sheet was downloaded from rapd3. An id that belongs to another group is an error that does not say whose it is.
2. **Projects by name.** One match is that project; none is a new project; several is a question for the user in the preview.
3. **Pucks by name**, among the group's current pucks. If any of its samples has a dataset, the preview suggests a *new filling*; otherwise it suggests *correcting this one*. The user can switch. *As built:* ids from a downloaded sheet that are those of the puck's present samples mean the same filling, data or not. This replaces the Authenticator's 7-day rule with the fact that matters.
4. **Samples by name within that puck.** The same name in another position is a move and keeps its id. A different name in an occupied position is a different sample, unless the sheet's ids or the user say it was renamed.

ADR 0001's rule stands for feeds: they are matched by id only. Names are used here because a person sees each match before it is saved.

### 6.4 Uploading an edited sheet again

| In the sheet | What happens |
|---|---|
| The same value | Nothing is written, as for a feed |
| A different value | The field is changed, with its history |
| A blank cell, in a sheet typed from scratch | Left alone: blank means not given. The preview does not call it a change |
| A blank cell, in a downloaded sheet that had a value there | The value is cleared: the user removed it |
| A value changed both in the sheet and in rapd3 since the download | A conflict: both are shown and the user picks. The earlier value comes from the record's history at the download time |
| A project or a whole puck not in the sheet | Nothing. Absence never retires anything |
| A position now empty, in a puck that is being corrected | The sample is retired, after being listed apart in the preview. **Never a sample that has data** (*decided 2026-12-23*): it is kept and the row is reported. Data means any dataset that names it, whatever its state, or a status of `SCREENED` or `COLLECTED`. This is checked again as the change is saved, in case a run began after the preview |

### 6.5 Fitting the rules on feeds, history and retiring

- **An upload is a person's edit, not a feed.** If the sheet were a feed it would own its fields, and the web page could not then edit them.
- **Fields a feed keeps still have one owner.** Where the site's connector takes changes, as NE-CAT's will (6.8), the change is asked for there. Where it cannot, the value is reported as "kept by the feed; change it there". Either way the row's other fields, such as a sample's ligand, are rapd3's and are saved here.
- **History** gains one entry for each record changed, by the person, naming the upload. The upload is a small record: who, when, group, file name, sha256 and counts. The file itself is kept with it, readable by the group only, so that "what did we send?" has an answer.
- **Retired, never deleted**, and an upload's retirements can be restored like any other.
- **One transaction.** The hub's `create`, `edit` and `retire` each open their own today. Their bodies move into functions that take the transaction, so an upload uses the same checks. A full sheet is about 150 projects and 112 samples.
- **Events** still name fields and never values.

### 6.6 Errors, and sheets that are partly bad

Each problem carries tab, cell, the value as read, what is wrong and what would be right:

| Cell | Problem |
|---|---|
| Projects!E4 | Energy 1.0 is outside 6,000 to 20,000 eV. Was a wavelength given? |
| Projects!P5 | gamma is 90, but the space group in J5, P321, needs 120 |
| Projects!R6 | Excel turned this PDB code into the number 10000000000. Format the cell as text |
| Puck2!C7 | `lyso_04` is also at Puck1!C5 |
| Puck2!E9 | No project called `lysozime` in this sheet or group. Did you mean `lysozyme`? |

- **Errors** stop their own row. **Warnings** do not: a name used before by a current sample, no model file, an unknown heading.
- An error in a project stops the samples that name it. An error in a puck's name or positions stops that puck.
- **Nothing is ever saved in part without being asked.** With errors present, the button reads "Save the 38 good rows, leave out 3". The user may instead correct them in the page. What is saved goes in together.

### 6.7 Downloading

A sheet from rapd3 has the same tabs and headings, as version 1.3 has them (6.9), and a second hidden tab of ids and the download time. That tab's A2 is left empty, so the Authenticator's importer passes over it, and it takes only the headings it knows. By reading, one file therefore works in both places; this must be tested against the real importer before it is promised.

The sheet must not be filled in by loading and saving the template with a library. Tried with `openpyxl`, that lost every dropdown list and every instruction box, because Excel stored them in a form it does not keep. *As built*, rapd3 does not use the template at all: it makes the whole workbook, with the same tabs, headings, lists and checks, from code. Its instructions are on a tab of their own, `Help`, instead of in text boxes, and no copy of the template is in the repository. Numbers are written in full; remote2's download rounds cells and resolutions to one decimal.

### 6.8 Where the records live, and the connector

*Decided by the maintainer, 2026-12-23:* people may upload in remote or in rapd3. At NE-CAT, users, groups, sessions, projects, pucks and samples live in the Authenticator, where they are now. rapd3 may keep more about a project than the Authenticator does, where that is needed or helpful. A discrete piece of software sits at the interface between the two systems, so that another site can write its own version for its own system. *What follows is a recommendation for how.*

**A home for each kind.** Every kind of record has one home. Where a site has no other system, that is rapd3. Where it has one, rapd3 holds a copy to work from: to place a run, decide who sees it, and draw a page. The copy is never a second original.

```mermaid
flowchart LR
  pages["rapd3's pages,<br/>sheets, command line"] --> hub["rapd3 hub<br/>(copies, and rapd3's own fields)"]
  hub -->|"changes asked for"| con["Connector<br/>(one for each outside system)"]
  con -->|"records as they are,<br/>accepted or refused"| hub
  con <--> home["The records' home<br/>(NE-CAT: the Authenticator)"]
  remote["remote"] <--> home
```

**The connector is a program of its own**, run beside the hub and not inside it. It talks to rapd3 only through a published interface, over HTTP, so it can be written in any language and needs none of rapd3's code. NE-CAT's is part of `rapd3-necat`, and takes in the feed already planned (ADR 0009). The core contains nothing about the Authenticator.

| The interface | Direction | What it carries |
|---|---|---|
| **Describe** | Connector → hub | The kinds it is home to, the fields of each, whether each may be made, changed or retired from rapd3, and rules such as which names are allowed |
| **Records** | Connector → hub | A record as it now is; a record gone; the full list, for comparing. The hub has these operations now (`feed`, `feed_removed`, `feed_compared`) |
| **Fetch** | Hub → connector | One record by id, when a run names one that rapd3 lacks (PS 4.3) |
| **Changes** | Hub → connector | A record to make, change or retire, with its id, the values, and who asked. Kept by the hub until answered, so nothing is lost if either side stops |
| **Answers** | Connector → hub | Accepted, or refused with a reason in words |

**Saving at such a site.** A change to a record that lives elsewhere is asked for, not made. The hub keeps the request, the connector carries it out, and rapd3's copy changes only when the home has accepted it. The page shows "saved", "waiting" or "refused" with the reason for each row, and calls a puck ready for the beamline only when all of it is accepted. One transaction cannot cover both systems, so the single save of 6.1 holds only for what lives in rapd3. The rules the connector describes are applied in the preview, to make refusals rare.

**Fields the home lacks**, such as a sample's ligand, live in rapd3, as now. If the home gains such a field, the connector says so and it moves there.

**What rapd3 may add to a project.** Edited on the project's page and never sent to the home. Each is added when something uses it, not before:

| Addition | Use | State |
|---|---|---|
| Model files and reference free sets | DIMPLE | Have, as project files |
| Which model to use, when there are several | DIMPLE takes the newest today | Proposed |
| How to process: whether to use the expected space group and cell, keep Friedel mates apart, or set a resolution limit | The reduction's settings (5.3) | Proposed, with that work |
| Ligands with their restraints or SMILES | Ligand fitting | Later |
| Expected contents of the asymmetric unit | Molecular replacement, phasing | Later |

**What another site gets:** the interface's description, a small example connector that reads a folder of files, and a set of tests to run against its own. A site that needs only to supply records leaves out the changes, and rapd3's pages then show those fields as locked. A site without a connector uses rapd3 as the home.

**For NE-CAT's connector:**

- rapd3 makes the id of a new record and sends it, so that runs match without translation and a repeated request cannot make a second record. The Authenticator's sample form lists `_id`; that its other kinds take one too is inferred from the code and must be tested.
- It works record by record, in the order projects, pucks, samples, and never through the Authenticator's own sheet import, which marks a recent puck's samples deleted and makes them again (section 2).
- Projects and samples are changed from rapd3, and the connector makes any puck they need. *Changed 2026-12-23:* so are users, groups and memberships. Sessions are only read.

| Needed from the Authenticator | Why |
|---|---|
| A key limited to making and editing these kinds | Its one shared key allows everything (ADR 0009). The connector should not hold that |
| Accepting the sender's `_id` | One id in both |
| A look at its 7-day rule | It refuses a second puck, or sample, of the same name within 7 days, so a new filling that soon is refused |
| Setting a sample aside without deleting it | Retiring in rapd3 must not erase it there |

It also needs sign-in, so that the person who uploaded is recorded as the maker. Until the connector can carry changes, uploads at NE-CAT stay in remote.

*Built 2026-12-23: see section 10.*

### 6.9 Version 1.3 of the sheet

*Decided 2026-12-23:* one sheet for all three systems. Its version goes up, the Authenticator and remote are changed to use it, and earlier versions can still be read.

**The version** is where it was, in `Sheet2!A3`. Three are known: `1.0.0` (text, in the copy remote's front end ships), `1.2` (a number, in `remote-as`) and now `1.3`. A reader takes it as text or a number.

| Changed in 1.3 | Why |
|---|---|
| Five optional columns on each puck tab, F to J: `ligand`, `group_label`, `sample_priority`, `conditions`, `comments` | Section 5 |
| The heading `Pdbs` is now `pdbs` | It is the field's name; under the old one the codes appear to be dropped |
| Sample names, ligands, PDB codes, labels, conditions and comments are text cells | Excel leaves `1E10`, `3-4` and `004` as typed |
| `min_res` and `required_res` must be above 0 and `sample_priority` a whole number from 1, each with its own message | They showed the energy's message, and nothing was checked |
| The puck tabs' instructions are below the 16 rows and describe the new columns | The new columns need the space |

Nothing else moved: tabs, the other headings, lists and protection are as in 1.2.

**Reading each version**

- Columns are found by heading, so an earlier sheet is one without the new columns. `Pdbs` and `pdbs` are the same column.
- A column that a sheet's version does not have is *not given*, never *cleared*. Uploading a 1.2 sheet again does not empty ligands entered since.
- A version newer than the reader knows is refused, saying so. A sheet with no version is read by its headings, with a warning.

**What the Authenticator and remote need**

| System | Change |
|---|---|
| Authenticator | Read the version and either spelling of `pdbs`, split at commas; add `ligand` and `group_label` to the sample's schema; have the importer pass on both, with `conditions` and `comments`, which the schema has already |
| remote2 (`remote-as`) | The new file; the script that fills in a download copies `Puck1` and lists its own columns, so it needs the five |
| remote's front end | The new file in place of its 1.0.0 copy; the new fields in its sample dialogs |

Then a sample's ligand lives in the Authenticator, and rapd3 holds a copy (6.8). **Order:** the readers first, then the file that people download, so nobody fills in columns that are not kept.

`sample_priority` runs from low to high in remote's queue, which counts a blank as 0, ahead of 1. The instructions say to number every sample or none.

## 7. The web pages

All use the check of section 6.1, so a page and a sheet accept the same things and give the same messages.

| Page | Address | For |
|---|---|---|
| Samples of a group | `/groups/{id}/samples` | Current pucks as cards, samples in none, "New puck", "Upload a sheet", "Download" |
| Puck | `/groups/{id}/pucks/{name}`, `/groups/{id}/pucks/new` | The grid, of the puck's current samples |
| Project, editing | on `/projects/{id}`; `/groups/{id}/projects/new` | A form in two parts, as in the sheet, with the model and free set beside it |
| Upload | `/groups/{id}/samples/upload` | Choose a file; the preview; correct; save |

The project page itself is being built in other work. This adds an edit form to it and does not make a second page.

### 7.1 The puck grid

```
┌ rapd3 › Example Lab › Puck NE-901 ─────────────────────── 14 samples · 2 problems ┐
│ Name [NE-901]   Session [24-ID-C · 12 Jan ▾]   Fill: [name pattern…] [project ▾]  │
├────┬──────────────┬────────────┬────────┬────────┬───────┬──────────┬─────────────┤
│ #  │ Sample       │ Project    │ Mode   │ Ligand │ Label │ Priority │ Comments    │
│ 1  │ lyso_01      │ lysozyme   │ auto   │ NAG    │ soakA │          │             │
│ 2  │ lyso_02      │ lysozyme   │ auto   │ NAG    │ soakA │          │ thin plate  │
│ 3  │              │            │        │        │       │          │             │
│ 4  │ lyso 04    ! │ lysozyme   │ auto   │ BEN    │ soakB │          │             │
│    │ └ letters, digits and _ only: lyso_04?  [use it]                             │
├────┴──────────────┴────────────┴────────┴────────┴───────┴──────────┴─────────────┤
│ 1 new · 2 changed · 0 retired                                [Discard] [Save 13]  │
└───────────────────────────────────────────────────────────────────────────────────┘
```

For filling 16 positions quickly:

- **Always 16 rows.** A blank row is an empty position; nobody types `empty`.
- **Paste from Excel** at any cell, a column or a block. Copying out gives the same.
- **Name pattern:** `lyso_{01}` over the selected rows numbers them on.
- **Fill down** the project, mode, ligand or label, and a project for the whole puck.
- **Keyboard only:** arrows, Enter down, Tab across, undo. The project cell finds by typing and offers "New project…" without leaving the grid.
- **Move or swap** positions, keeping each sample's identity.
- **Copy a puck** as the start of the next.

Checks run as the user types, a moment after the last key. A cell shows its problem in words, not by colour alone. A field a feed keeps is locked, saying who keeps it, unless the site's connector takes changes (6.8). The draft stays in the page's memory, not in the browser's storage, and leaving with unsaved work asks first.

The grid is a table of inputs written for the site, not a grid library, in keeping with W section 9. On a phone it becomes a list, one sample at a time.

### 7.2 The upload's preview

```
┌ Upload to Example Lab ─ plate7.xlsx ──────────────────────────────────────────────┐
│ Projects  2 new · 1 changed · 4 the same      Pucks  1 new · 1 corrected          │
│ Samples   16 new · 3 changed · 1 moved · 1 to retire · 9 the same                 │
├ 3 problems ───────────────────────────────────────────────────────────────────────┤
│ Puck2!C7   lyso_04 is also at Puck1!C5                              [go to it]    │
│ …                                                                                 │
├ Please check ─────────────────────────────────────────────────────────────────────┤
│ NE-901 is already here, and 5 of its samples have data.                           │
│   (•) a new filling of the puck     ( ) correct the one that is here              │
│ To retire: lyso_09, position 9, now empty                             [keep it]   │
├ Changes ──────────────────────────────────────────────────────────────────────────┤
│ lysozyme    required_res   2.0 → 1.8                                              │
│ lyso_02     ligand         — → NAG                                                │
│ lyso_05     sample_name    lyso_5 → lyso_05   (sent to remote on saving)          │
└───────────────────────────────────── [Edit in the grid] [Save, leaving out 3] ────┘
```

## 8. Access, and the order of work

**Access.** Until sign-in and access by group are on, anyone who reaches a hub can read what is in it. These pages may be built and tested with made-up records before then, but no real sheet should be loaded into a hub that others can reach. With sign-in, members upload for their own groups and staff for any.

**Work, once the design is agreed:**

1. The two collection fields on a project, and the tighter checks on space group and element.
2. Draft, check and save, inside one transaction.
3. The sheet reader and writer, tested with made-up workbooks that contain every fault listed here, and with the Authenticator's importer.
4. The grid, the project form, then the upload page. These come after the session and project pages now being built in `web/`.
5. The command line.
6. The connector's interface, its example and tests; then NE-CAT's, supplying records first and carrying changes second, against a test copy of the Authenticator.

**On agreement, amend:** P section 3.1 (uploaded sheets), PS sections 3, 4.1 and 4.2 (collection fields), `GLOSSARY.md` (sample sheet), `GLOSSARY.md` again (home, connector), ADRs 0001 and 0009 (NE-CAT's connector makes changes in the Authenticator, through its HTTP interface only), and a new ADR for the connector. *Done 2026-12-23; the new one is ADR 0021.*

**Tell the Authenticator's maintainers:** `Pdbs` dropped, energy unchecked, partial cells dropped without a message, seven space groups refused. No issue has been filed.

## 9. Questions for the maintainer

*All answered, 2026-12-23.*

1. ~~**Where are sheets uploaded at NE-CAT?**~~ *Decided 2026-12-23:* in both places, remote and rapd3 (section 6.8). The recommendation had been remote only for now.
2. ~~**Is a puck a record?**~~ *Decided 2026-12-23:* not in rapd3, which does not need one (section 4).
3. ~~**Where do projects live at NE-CAT?**~~ *Decided 2026-12-23:* in the Authenticator too, and rapd3 may keep more detail about them (section 6.8).
4. ~~**Should rapd3 keep `collection_strategy` and `collection_energy`?**~~ *Follows from 1 and 3:* yes. They are the Authenticator's fields, and a sheet uploaded in rapd3 must reach it whole. Processing does not use them. The other collection settings, which are not in the sheet, stay out.
5. ~~**May the sheet add columns?**~~ *Decided 2026-12-23:* yes, as a new version of the sheet that rapd3, the Authenticator and remote all use, each still reading the earlier versions (section 6.9).
6. ~~**When a position is emptied in a corrected puck, retire its sample?**~~ *Decided 2026-12-23:* yes, but never a sample that has data (section 6.4).

Unless told otherwise: bad rows can be left out by choice (6.6), the uploaded file is kept (6.5), and only `.xlsx` is read (6.2).

## 10. As built

*2026-12-23: steps 1, 2, 3 and 5 of section 8.* In `rapd3.hub`: `sheet.py` reads and writes the workbook, `entry.py` checks and saves a draft, `entry_api.py` is the HTTP interface, and `samples_command.py` the command line (`rapd3 samples check`, `save` and `download`). A web grid uses the same `check` and `save`.

- **Space group and element** are checked in what a person gives, not in what a feed sends. A feed's odd value is still what its own system holds, and refusing it would lose the whole record.
- **A choice is part of the draft**: a puck's `filling`, a sample to `keep`, and `mine` or `theirs` for a field changed on both sides. So it is checked again like everything else.
- **A plan has a fingerprint** over all it would do and all its problems. Saving works the plan out again within its transaction and refuses if the two differ, as when data has come for a sample that was to be retired.
- **When rows are left out**, a sample is not retired for a new one that is not saved, and no two samples end up at one position. This can stop a good row, which is then reported.
- **A sample a sheet cannot show**, because its position is not 1 to 16 or is shared, is never retired for being absent.
- **Ids are believed only in a sheet from rapd3**, known by its hidden tab. The ids and checksums in a sheet that remote filled in are passed over, and its rows matched by name.
- **Fields another system keeps** are reported and left alone; asking for the change there waits for the connector. *Built later that day; see below.*
- **An upload is kept** when it changed something: the file, its sha256, who, when and counts. Each change in the history names it.

*2026-12-23, later: step 4, the web pages* (`web/src/app/samples/`), at the addresses of section 7, with `/samples` to choose a group and `/projects/{id}/edit` for the form.

- **A page starts from `GET …/sample-sheet/now`**: the group's projects and current pucks as a draft with the hub's time, so that a value someone else changes meanwhile is a choice between the two and is never written over unseen. It also says which values another system keeps, which the page locks.
- **The hub judges, the page shows.** A problem carries a `suggest`, which the page offers as a button, and `both` where the two sides differ.
- **After leaving rows out**, those rows stay on the page, in the puck as it now is, to be corrected and saved.
- **Emptying a position** with "Empty" makes the next sample there another one; typing over a name renames the sample that is there. The review shows which.
- **Differs from section 7:** the project cell uses the browser's own list of suggestions; on a phone all of a puck's samples follow one another, each as a small form; a sample is moved between pucks in a sheet, not in the pages.
- **Models and free sets** are added on the project's page, once the project is there.

*2026-12-23, later still: the connector of 6.8.* The hub's side is `connectors.py` and `connector_api.py`, described in `docs/connector.md`; the example is `packages/rapd3/examples/folder_connector.py`; `rapd3 connector check` tries one out against a stand-in hub; NE-CAT's is `rapd3_necat.connector`.

- **A connector describes each kind it is home to**: which fields it keeps, which may be changed, the rules for them. What it keeps is asked of it; everything else of the record is changed in rapd3 at once.
- **A record's id is made by rapd3 and sent with the request.** The Authenticator's own code was run against the connector's tests and takes it for every kind. Where a home does not, its answer gives the id, and the record has that one.
- **A save waits.** After a save the page waits up to 20 seconds for the answers, then says what is saved, what was refused and why, or what still waits. Refused values stay in the project's form. Another save for the group's projects and samples is refused while one waits, since it would be checked against records about to change.
- **Many records are sent at once**, and one that is already as sent costs next to nothing (0.04 ms, against 2 ms for one written), so everything is compared at each start.
- **For the Authenticator, still needed before going live:** the change that gives groups admins, a limited key in place of the one that allows everything, and a decision on its 7-day rule.

**Not yet checked:** a sheet from rapd3 in the Authenticator's real importer (Excel opens one well, 2026-12-23). SheetJS, the library that importer reads with, gets the right values from one.
