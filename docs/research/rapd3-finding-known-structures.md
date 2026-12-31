# rapd3: finding a known structure when nobody has named the target

*Written 2026-12-31 for the maintainer. It follows ADR 0027, which runs DIMPLE and sherd on crystals a site lists itself (`fit-known-target`). The question here: when a dataset has been reduced and no person has named its target, how should rapd3 look for a common or already solved structure, so that sherd and DIMPLE can run on it? Nothing is built here. Each statement is marked **measured** (by me, section 4), **cited** (with its link) or **inference** (mine).*

## 1. Recommendation

1. **Look the cell up in a local table of every PDB cell, then test each candidate on the intensities before any model is placed.** A cell alone is not an identification: with the test `fit-known-target` uses, half of PDB crystals share their cell with an unrelated protein (measured). A correlation of observed with calculated intensities, with no placement, separated true from false matches completely on the two crystals tried, at about 13 ms a model (measured).
2. **Search at the site, fetch the candidates from the PDB.** The table is built from two public files that are downloaded whole each week (about 21 MB each), so the cell search asks nobody. The PDB's own search service may be asked with the cell (maintainer, 2026-12-31); I propose it only as the fall-back when the table is missing or out of date (section 7.3). The candidate entries are then fetched by their codes and kept, so each is fetched once. The maintainer chose this over a mirror kept at the site (2026-12-31, section 9). The codes fetched leave the site, and with the fall-back the cell does too (section 7.4).
3. **Five tiers, tried in this order, stopping at the first that gives a model:** a person's model; the site's list; the PDB cell table with the intensity test; a contaminant search by molecular replacement; brute force over a domain library. The first three are cheap and automatic. The contaminant search runs only where something has already gone wrong. Brute force is never automatic.
4. **The cell lookup is a planner rule and the intensity test is a job.** The rule reads the cell from the `reduce/1` summary, finds candidates in the table (4 ms, measured) and queues one short job with them. That job's result names the model, and a second rule queues `dimple-refine` and `sherd-place` on it, as `fit-known-target` does today.
5. **Proof is the refinement, not the match.** The intensity test decides only what is worth 30 s of DIMPLE and sherd. The website says "already published" only when the refined model passes the tests in section 5.3, and otherwise shows the fit as not confirmed.
6. **One group's data are never tested against another group's models or results.** A group's own earlier sessions are consulted: their cells, and the models its earlier fits refined (decided 2026-12-31, section 9).

## 2. Why a cell match is not enough

**Measured** (section 4.1). For 4,000 PDB entries taken at random, I counted the other entries with the same lattice and point group and each edge within a tolerance, and split them by RCSB's 30% sequence clusters into the same protein and another protein.

| Lattice | Share of PDB crystals | Another protein within 1% | within 2% | within 5% | Nearest match is the same protein (2%) |
|---|---|---|---|---|---|
| Triclinic | 4% | 1% | 1% | 3% | 99% |
| Monoclinic C | 10% | 0% | 5% | 34% | 96% |
| Monoclinic P | 17% | 5% | 18% | 74% | 88% |
| Orthorhombic C | 5% | 2% | 16% | 82% | 90% |
| Orthorhombic P | 28% | 23% | 68% | 95% | 70% |
| Tetragonal P | 10% | 60% | 84% | 97% | 61% |
| Trigonal P | 8% | 59% | 85% | 98% | 61% |
| Hexagonal P | 8% | 52% | 88% | 98% | 60% |
| Cubic P and I | 2% | 95% | 97% | 99% | 34% |
| All | | 25% | 50% | 81% | 73% |

- The fewer free cell parameters, the worse. In a cubic lattice a 2% match has a median of 28 unrelated entries.
- Comparing Niggli cells without the symmetry, as SIMBAD's lattice search does, lets more through: 63% at 2% and 86% at 5%. It is needed all the same, for the cases in section 5.4.
- For 62% of entries, another entry of the same protein has the cell within 2%. That is the most the lookup could find among deposited crystals. What it will find among a beamline's datasets is not known (section 9).

**Cited.** McCoy, Andrews, Bernstein and Read count lattice coincidences across the PDB. With a broad cell distance the distinct lattice clusters number about half of the crystallographic entries, over a thousand clusters span different space groups, and a match is confirmed with a map correlation, not by the cell ([Scotty, Acta D 2026](https://doi.org/10.1107/S2059798326005723); [companion paper](https://doi.org/10.1107/S2059798326005711)). I have these two from a literature check and have not read them in full. The Nearest-cell paper says only that the cell gives more false positives than structure factors would ([Ramraj et al. 2012](https://doi.org/10.1107/S0907444912040590)).

## 3. Ways to find candidates

| Way | What it does | Cost | Leaves the site | Verdict |
|---|---|---|---|---|
| **Own table from wwPDB's `crystal.idx`** | Cell, space group and Z of every entry, one file, weekly ([wwPDB](https://www.wwpdb.org/ftp/pdb-ftp-sites)) | 4 ms a lookup (measured) | Nothing | **Use** |
| SIMBAD's lattice table in CCP4 | Niggli cells, each parameter within 5%, then a penalty (sum of the six differences) under 12 ([Simpkin et al. 2018](https://doi.org/10.1107/S2059798318005752); [source](https://github.com/rigdenlab/SIMBAD/blob/master/simbad/lattice/lattice_search.py)) | Under 10 s (cited) | Nothing | A fallback. The copy in this Mac's CCP4 9 is from April 2025 and lacks about 24,000 entries (measured); it has no space groups |
| RCSB or PDBe search by cell | Range queries on cell and space group ([RCSB](https://search.rcsb.org/)) | A request; not timed here | **The user's cell** | Allowed by the maintainer (2026-12-31). **Fall-back** to the table (section 7.3) |
| Nearest-cell | Reduced cell, r.m.s. difference of cell vectors over axis permutations, hits grouped by sequence family ([Ramraj et al. 2012](https://doi.org/10.1107/S0907444912040590)) | | The cell | Its server no longer answers (checked 2026-12-31). The grouping idea is taken up in section 6 |
| SAUC | NCDist, V7 and now S6 distances on reduced cells ([McGill et al. 2014](https://doi.org/10.1107/S1600576713031014); [server](https://sauc.lbl.gov/); [code](https://github.com/yayahjb/sauc), GPL) | | The cell, unless run locally | A better distance to adopt later (section 5.4) |
| DIMPLE's list | 387 cells of 64 contaminant proteins, compared within 5% when R-free ends above 0.4 ([source](https://github.com/ccp4/dimple)) | None | Nothing | Already printed in DIMPLE's log. Covered by the table plus a list of contaminant names |
| ContaMiner and ContaBase | MoRDa over 62 contaminants (78 today); 35 min for a positive, 4 h for a negative on a large cluster ([Hungler et al. 2016](https://doi.org/10.1107/S1600576716014965)) | Hours | **The data**, on its web service | Not the service. Its list of names is useful |
| SIMBAD's contaminant search | Rotation search then MR and refinement over 349 structures of 60 proteins; about 15 min on 4 cores; 9 of 10 solved (cited, as above) | Minutes | Nothing | **Tier 4** |
| SIMBAD's MoRDa search, BALBES, wide-search MR | Rotation search over about 90,000 domains; 11.6 h on 40 cores on average (cited, Simpkin et al.); [BALBES](https://doi.org/10.1107/S0907444907050172); [Stokes-Rees and Sliz 2010](https://doi.org/10.1073/pnas.1012095107) | Hundreds of core hours | Nothing | **Tier 5**, on request only |

**What other facilities do (cited, mostly from search summaries; several of their pages refused to load).** Diamond runs DIMPLE when a model is linked to the protein and MrBUMP when a sequence is. ESRF runs MR from a model or a UniProt id given by the user. NSLS-II, MAX IV and Elettra run DIMPLE with a user's model. CCP4 Cloud's automatic MR, given a sequence, runs SIMBAD first to look for a quick solution and a contaminant ([Krissinel et al. 2025](https://doi.org/10.1002/pro.70176)). RAPD 2 searches the PDB by cell through an outside service and confirms hits with Phaser (`rapd3-rebuild.md`, section 5.10). I found no facility that identifies a crystal automatically with nothing given by the user and no data sent out.

## 4. What was measured

All on the maintainer's Mac on 2026-12-31, with gemmi 0.7.5. The scripts and outputs are in the shared notes folder of this group of sessions (`finding-known-structures/`), not in the repository.

### 4.1 Cells that coincide

- **Sources:** `crystal.idx` dated 2026-12-25 (243,808 entries, 210,824 with a real cell) and RCSB's `clusters-by-entity-30.txt` of 2026-12-27.
- **Method:** 4,000 random entries as queries. An entry counts as the same protein if it shares a 30% cluster with the query. Angles within 2°.
- **Limits:** the sample is of entries, so much-deposited proteins weigh more. An entry of a complex shares a cluster with each of its parts.

### 4.2 The intensity test

- **Data:** one real merged dataset of thaumatin (P4₁2₁2, 1.5 Å) and one of cubic insulin (reduced as I23, 1.8 Å).
- **Method:** every entry with the same lattice and point group and edges within 5% is a candidate. Its protein atoms, where they lie in their own cell, give calculated intensities. The correlation is between these and the observed intensities from 10 to 3 Å, each divided by its shell's mean, under each alternative indexing of the lattice. Nothing is placed or refined.

| Crystal | Candidates within 2% / 5% | Same protein: correlation | Other proteins: correlation |
|---|---|---|---|
| Thaumatin | 193 / 289 (13 / 103 of other proteins) | 24 tried: 0.25 to 0.81, median 0.74 | 57 tried: −0.01 to 0.05 |
| Cubic insulin | 90 / 96 (5 / 10 of other proteins) | 20 tried: 0.72 to 0.83 | 10 tried: −0.01 to 0.09 |

- **Time:** 1.1 s for 85 models of thaumatin's size, all told.
- **Indexing:** insulin gave 0.79 under the right indexing and 0.16 under the other.
- **Wrong space group:** the insulin was reduced as I23 and is I2₁3. The test found it because the rule ignores screw axes, as `fit-known-target` does.
- **The low end:** the 0.25 is a thaumatin entry collected at 25 K with a cell 1.2% smaller; an electron-diffraction entry gave 0.45. A true match can therefore score low, and those cases need a rigid-body step before they are judged.
- **Not tested:** 4 of 115 models gave no number in my script. No homologue in the same crystal form, no data worse than 2 Å, no twinned or pseudo-symmetric crystal and no large complex was tried. Two crystals do not set a threshold (section 8).

## 5. False matches and what counts as proof

### 5.1 The ladder

| Step | Cost | What it shows |
|---|---|---|
| Cell and lattice match | ms | A hint. Never shown as an identification |
| Intensity correlation, no placement | 10 to 50 ms a model | Whether the same molecule is in the same place. High means go on; near zero means a coincidence or a different packing |
| Rigid body, or Phaser where rigid body leaves R high | Seconds to minutes | Done inside sherd and DIMPLE already (ADR 0027) |
| Refinement | 15 to 30 s (ADR 0027) | The proof |

### 5.2 Thresholds to start from (inference, to be set by the test plan)

- **Go on** when the best candidate's correlation is at least 0.3 and at least three times the best of any other protein's.
- **Try anyway**, the best candidate of each of up to three proteins, when the correlation is between 0.1 and 0.3.
- **Stop** when every candidate is below 0.1 and the cell is one with many coincidences. A match in a triclinic or C-centred monoclinic cell is rare enough (section 2) to be worth one fit even then.

### 5.3 Proof

**Inference**, from the thresholds the programs themselves use. A fit is shown as "already published" when all hold:

- R-free after refinement is below 0.35, with a stricter limit at high resolution to be set by the test plan. DIMPLE calls R-free above 0.4 doubtful and above 0.5 bad; SIMBAD takes 0.45 as indicating a solution (cited, section 3).
- sherd does not report that it distrusts the model.
- If Phaser placed it: a refined TFZ of 8 or more. Phaser's own guide is 8 for "definitely", 6 for the first molecule in a polar space group, and no translation score at all in P1; the log-likelihood gain should be 60 or more, 50 in polar space groups, 30 in P1, and neither guide holds with translational pseudo-symmetry ([Phaser wiki](https://www.phaser.cimr.cam.ac.uk/index.php/Molecular_Replacement); [Oeffner et al. 2018](https://doi.org/10.1107/S2059798318004357); [Oeffner et al. 2013](https://doi.org/10.1107/S0907444913023512)).

Anything else is shown as "placed, not confirmed", with its figures.

### 5.4 The hard cases

| Case | What happens | What to do |
|---|---|---|
| **Alternative settings** (P2₁2₁2 with axes permuted, I2 for C2, R3 hexagonal or rhombohedral) | The conventional cells differ, the lattice is the same | Compare Niggli cells as well as conventional ones. Reindex the data to the model's setting before the intensity test |
| **Indexing ambiguity** (point group lower than the lattice's) | Two or more ways to index, one right | Test each; the correlation shows which (measured) |
| **Enantiomorphs and screw axes** | Reduction cannot always tell P4₁2₁2 from P4₃2₁2, or I23 from I2₁3 | Match on lattice and point group only. The model's space group is taken, as ADR 0027 already does |
| **Wrong point group from reduction** (pseudo-symmetry, twinning) | The Niggli cell matches, the symmetry does not | Keep such candidates apart and hand the best to sherd, which goes to Phaser. Fewer of them, lower priority |
| **Sub- and supercells** (pseudo-translation, a doubled axis) | No cell comparison of the above kinds finds them | Not in the first version. Later: compare against derived lattices, with volume ratios 2, 3 and 4 |
| **Cells on the edge of a reduction boundary** | Niggli parameters jump for a small change in the cell, so a parameter-by-parameter test misses true matches ([McGill et al. 2014](https://doi.org/10.1107/S1600576713031014); [Andrews, Bernstein and Sauter 2019](https://doi.org/10.1107/S2053273318015413)) | Later: the S6 or NCDist distance from SAUC's code. I did not measure how many matches the simple test misses |
| **Same protein, same cell, different packing** | Correlation near zero | Falls to Phaser inside sherd, if the candidate is tried at all |
| **A different number of copies** | A model with 10 copies does not fit a cell with 5 (cited, Simpkin et al.) | Check the candidate's cell contents against the data's cell before trying it |

## 6. Choosing among many entries of one protein

Thaumatin has 180 entries within 2% of its cell (measured). One is wanted.

- **Group** the candidates by their polymer entities' sequence clusters at 95% identity (RCSB's `clusters-by-entity-95.txt`, weekly, 22.7 MB). An entry's group is its set of clusters, so a complex is not confused with one of its parts. Nearest-cell grouped its hits by sequence family for the same reason (cited).
- **Test** up to about 30 of each group, nearest cells first. At 13 ms each this is not the limit; fetching those not yet kept is.
- **Choose** within the winning group by the intensity correlation, which ranks the entries by how like this crystal they are (measured: 0.25 to 0.81 within thaumatin). Between near-equal ones prefer the better resolution, then the lower R-free. This is inference; the test plan should check it against the R-free each choice reaches.
- **Ligands and waters.** sherd takes out the model's ligands and keeps structural groups; DIMPLE keeps them (ADR 0027). For a crystal nobody has described, a ligand left in from another group's entry would be shown in a user's map as if it were there. So the job should hand both programs the model without its non-structural ligands, and say what it removed. Whether to keep waters is for the maintainer (section 9).
- **Later:** a re-refined model from PDB-REDO in place of the deposited one ([download](https://pdb-redo.eu/download)).

## 7. How it fits rapd3

### 7.1 Tiers

| Tier | Finds | Is | Cost | Runs when |
|---|---|---|---|---|
| 1. **A person's model** | What the project's model fits | Rule `dimple-after-reduce` (exists) | Fit: 15 to 30 s | Always first. Nothing below runs if the project has a model |
| 2. **The site's list** | Test crystals | Rule `fit-known-target` (exists) | The same | No model from a person |
| 3. **PDB cell table and intensity test** | A deposited crystal form of any protein, contaminants among them | A rule for the lookup, a job for the test, a rule for the fits | Lookup 4 ms; test under 30 s; then the fits | Tiers 1 and 2 gave nothing |
| 4. **Contaminant search** | A contaminant in a cell nobody has deposited | A job, low priority, on workers that can spare the time | About 15 min on 4 cores (cited) | A person's model was placed and failed the proof; or on request |
| 5. **Brute force over a domain library** | A fold | A job, on request only | Hundreds of core hours (cited) | Only when a person asks |

- **Tier 4 only on failure,** because a negative costs the full time and most crystals are not contaminants. In ContaMiner's first use, 8 of 83 submitted datasets were, and those were submitted because something was wrong (cited). When a person's model fails, tier 3 should also run, to say what the crystal is instead.
- **A group's own earlier results** are consulted before the site's list (decided 2026-12-31): if an earlier dataset of the same group has this cell and symmetry and a fit that passed the proof, its refined model is tried first, after the intensity test. It is that group's sessions only, not other groups', for now. This needs datasets tied to their groups, which the session records give.

### 7.2 Rules and jobs

1. **Rule `find-known-structure`** listens for a standard reduction that succeeded, as `fit-known-target` does, and stands aside for tiers 1 and 2. It reads the cell and symmetry from the summary, looks them up in the table it loaded at start, groups and trims the candidates, and queues one job with the merged file and the candidates' entry ids. If there are no candidates it queues nothing.
2. **Job** (a pipeline in `rapd3-pipelines`, gemmi only, no CCP4): the intensity test of section 4.2 on each candidate. Its result holds every candidate with its figures, and, if one passes, that model as a file with the ligands removed. If none passes, the outcome is negative: "no known structure fits".
3. **Rule `fit-found-structure`** listens for that job and queues `dimple-refine` and `sherd-place` with the model as an input from that result. Today both pipelines take the model only as a project file, so `needs` has to allow a result's file too.
4. The job answers `assess`, where `rapd3-rebuild.md` put the cell lookup (decided 2026-12-31). It is the first pipeline for that question, so its summary has to leave room for the twinning and anomalous-signal figures planned there.

### 7.3 Where the data live

- **The table.** Built by a command on the hub's machine, or on any machine with outside access, from `crystal.idx` and the cluster file: two downloads of about 21 MB a week, the same for every site and telling nobody anything. As six numbers, a symmetry and a group for each of 210,824 crystals it is under 10 MB. Its date goes into every result that used it. SIMBAD warns when its own table is over 90 days old (cited, source); a week is easy.
- **Models are fetched by code and kept** (decided 2026-12-31, in preference to a mirror). The first time a candidate entry is wanted it is fetched from the PDB and stored at the site; after that the stored copy is used. A mirror of the wwPDB's divided mmCIF tree would be 94.6 GB for about 266,000 entries ([wwPDB](https://www.wwpdb.org/ftp/pdb-ftp-sites); size from a listing on 2026-12-31), nearly all of it never read. A stored entry that the weekly table shows as revised or withdrawn is fetched again or dropped.
- **Table first, the PDB's search as the fall-back** (my recommendation; the maintainer allowed the search on 2026-12-31 and did not require it).

  | | Table at the site | PDB's search service |
  |---|---|---|
  | Speed | 4 ms (measured) | One request for each dataset; not timed here |
  | When the PDB cannot be reached | Works, and stored entries can still be tested | Nothing |
  | What leaves the site | Nothing | The cell and space group of each dataset |
  | How it matches | Reduced cells, so other settings of one lattice are found; 5% as decided | Ranges on the deposited a, b, c and angles, so other settings need a query each (inference) |
  | Grouping by protein | From the cluster file, in the same table | A second request, or the cluster file anyway |
  | How current | A week old at most | Current |
  | To keep up | A weekly command | Nothing |

  The search is used only when the table is missing or older than a set age, say two weeks, and the result says which was used. That keeps the weekly build from being a point of failure.
- **The hub fetches and keeps the entries** (proposed by the session that asked for this note, not decided by the maintainer). Each entry is downloaded once, the outside requests are in one place, and workers need no outside access for this: the hub gives the worker the files as it gives project files. Workers do have an outside connection (maintainer, 2026-12-31), so a job fetching for itself into a shared store is possible too.
- **If the PDB cannot be reached,** the job tests the candidates already stored and says in its result which it could not get. It does not fail the dataset.
- **Contaminant models** for tier 4 come with CCP4 (429 model files in this Mac's copy, 114 MB, measured).

### 7.4 Privacy

- **What leaves the site: the codes of candidate entries, the first time each is wanted, and, when the fall-back search is used, the dataset's cell and space group.** Never the data. The maintainer decided both on 2026-12-31: the fetches, and that the PDB's search may be asked with a cell. With the table as the first choice a cell leaves only when the table cannot be used.
- **What the fetches tell.** The PDB sees the site ask for a set of entries that share a cell, so it can infer that a crystal with about that cell was collected there (inference). It is not told which candidate passed, since all are fetched before the test, nor whose crystal it was. As the store fills, common crystals cause no requests at all.
- **No other web service is sent a cell, and none is sent data:** not SAUC's server, not ContaMiner's. RAPD 2's lookup calls an outside service for every dataset (`rapd3-rebuild.md`); rapd3 asks the PDB only as the fall-back.
- **Across groups.** A dataset is tested against public entries, the site's list, and its own group's models. Never against another group's models, results or cells, with or without a match being shown: a match would tell one group what another is working on, and a miss tells it something too.
- **Telling a group what its crystal is.** For most users the answer is welcome: they are collecting a known protein with a new ligand, and this gives them a map without their uploading anything. When a crystal matches a PDB entry the result says "already published" (maintainer, 2026-12-31): "already published: these data fit PDB entry X (name), R-free …". The word "contaminant" is not used to users; the maintainer did not choose it. It is the fit that is reported, not a judgement of the project.
- **The website is open to the beamline network today.** A page that names the protein in a user's crystal says more than the cell it already shows. The maintainer has decided that identifications are shown as other results are (2026-12-31); sign-in will narrow both together.

### 7.5 What is recorded, and what the website shows

- **In the job's summary:** the table's date; the tolerances; each candidate's entry id, group, cell difference, symmetry and correlation under each indexing; which was chosen and by which rule; what was removed from the model. Provenance then links each fit to this result by its record hash, so "why this model" can always be answered.
- **In each fit:** the model's source is the entry id and the result it came from, not a project file.
- **On the website:** one line on the dataset, in one of three states. "Already published: thaumatin (entry X), R-free 0.19" when section 5.3 holds. "Placed, not confirmed" with the figures and sherd's reasons when it does not. Nothing on the dataset's own line when no candidate passed; the candidates and their figures stay in the job's result for staff.
- **A weak match is never worded as a finding.** It is listed as a candidate that was tried.

### 7.6 When to give up

- No candidate in the table: stop. Nothing is queued.
- Candidates, none passing the intensity test: one negative result. At most three fits of doubtful candidates (section 5.2).
- A fit that fails the proof: shown as not confirmed. No further search by itself.
- Tier 4 has a time limit, and ends as negative at the limit. Tier 5 never starts by itself.
- Data too poor to judge are left alone. Where that line is, by resolution and completeness, is for the test plan.

## 8. Test plan

| What | On what | Aim |
|---|---|---|
| The lookup's speed | The whole table | Under 50 ms in the rule |
| Test crystals found | Every dataset the site has of thaumatin, insulin, lysozyme and the like | All found, right protein, right indexing |
| Recall | 200 deposited datasets with structure factors, spread over lattices and resolutions, each with its own entry left out of the table and another entry of the same crystal form in it | 90% reach "identified" |
| False identifications | The same 200 with every entry of their own protein left out | None shown as "already published"; under 5% reach a fit at all |
| Thresholds | The correlations from the two sets above, true against false | A gap between them, or the range where rigid body is needed first |
| How the test falls off | Same protein with cells 1 to 5% apart; homologues at 90, 70 and 50% identity; data cut to 2.5, 3 and 3.5 Å | The limits written into the rule |
| Hard cases | At least two each of: an indexing ambiguity, a wrong enantiomorph, a permuted orthorhombic setting, I2 against C2, a wrong point group, a doubled cell | The first four found; the last two recorded as known misses |
| Choice of entry | 20 proteins with over 20 entries each | The chosen entry's R-free within 0.01 of the best any entry of its group reaches |
| Whole job | 30 candidates | Under 30 s from the reduction ending to the fits being queued |
| Tier 4 | SIMBAD's own examples and five local negatives | Positives found within 30 min on 4 cores; negatives end at the limit |
| The site's past data | The cells of a season's standard reductions, looked up offline with nothing sent out | A count: how many have a candidate, how many pass the test |

The deposited data for the second and third rows are about 200 structure-factor files, well under 1 GB, from the PDB.

## 9. Decisions and what is still open

Answered by the maintainer on 2026-12-31:

| Question | Answer |
|---|---|
| Who sees an identification before sign-in? | Shown as other results are |
| A PDB mirror of about 95 GB at the site? | Allowed, but not wanted: searching at the site and fetching candidates by code is preferred (sections 7.3, 7.4) |
| Do workers have an outside connection? | Yes |
| Which question does the job answer? | `assess` (section 7.2) |
| May the PDB's search service be asked with a cell? | Yes, it is viable. Not required: proposed as the fall-back to the table (section 7.3) |
| Where does the intensity test live? | In rapd3, not in sherd |
| What is a user told on a match? | "Already published", with the entry. "Contaminant" was not chosen and is not said |
| Should tier 3 also run when a person's model fits badly? | Yes |
| Waters in the model handed over? | Not known which is better: the job handles both, by a setting, and the test plan compares them |
| How wide a match? | 5% |
| The site's past cells and results? | Consulted, within the same group only, not across groups for now (section 7.1) |

Still open:

1. **Table first and search as the fall-back** is my recommendation; the maintainer has allowed the search but not said which comes first.
2. **The hub fetching and keeping the entries** is a proposal, not the maintainer's decision.
3. **Contaminants.** Tier 4 places a published protein in a cell nobody has deposited, so "already published" is true of the protein and not of the crystal form. What that result says to a user is not decided; it need not be until tier 4 is built.
