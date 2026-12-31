# Known structures are found by cell, told apart by their intensities, and proved by refinement

*Proposed on 2026-12-31. The maintainer asked for it after the research in [Finding known structures](../research/rapd3-finding-known-structures.md), and decided the points marked there.*

When a dataset has been reduced and nobody has said what the crystal is, rapd3 looks for a structure already solved that is packed the same way, and fits it.

- **The group's own earlier results come first.** Models refined on earlier datasets of the same group, on a crystal of the same cell and symmetry, with an R-free of 0.35 or less. No other group's are read, and nothing leaves the site.
- **Then the PDB, by cell and symmetry.** The hub keeps a table of the cells of all the PDB's crystals (about 211,000, 6 MB), made anew each week from two public lists. An edge may differ by 5%. The PDB's search service is asked only when there is no table, or it is over 14 days old.
- **The hub looks and fetches; a rule only asks.** A rule calls no other system (ADR 0004), so it returns a `FindStructures`, and the event `structures.found` answers it. Entries are fetched when first wanted, and kept as project files of a project of their own. No mirror of the PDB is needed.
- **A cell match proves nothing.** Half of the PDB's cells are shared with something unrelated. The pipeline `find-structure` compares each candidate's intensities with the data's, where it lies in its own cell, which takes a fraction of a second for forty. The same protein gave 0.25 to 0.83, and others 0.10 at most.
- **It answers a new question, `assess`,** with `assess/1`: what the merged data say of the crystal beyond their statistics. Twinning and anomalous signal can join it.
- **The best candidate is fitted by sherd,** not DIMPLE, as the maintainer decided, and its R-free decides. sherd's fit also says whether a model somebody gave has failed. A worker that takes `sherd-place` is needed. The page says "Already published" only for a fit with an R-free of 0.35 or less that sherd does not doubt; otherwise "Placed, not confirmed".
- **What was bound in the entry is taken out of the model,** so that nobody sees another crystal's ligand in their map. Cofactors, metals and sugars stay. Its waters stay too, which gave a better R-free on both test crystals with DIMPLE, and is still to be tried with sherd (thaumatin 0.179 against 0.254, insulin 0.225 against 0.248); a setting takes them out.
- **What a person says still comes first.** A project's model, or a known target, is fitted before anything is looked for. The search follows if that fit fails, or leaves R-free above 0.40.

## What leaves the site

The hub asks nothing of the outside unless it is started with `--find-structures`. Then it fetches the two lists, which say nothing, and the entries it wants, by their ids. A crystal's cell and space group go to the PDB's search only when the table cannot be used. Data, names and results never do.

## Considered Options

- **A mirror of the PDB.** Rejected by the maintainer: fetching is enough.
- **Searching the PDB each time.** Rejected as the first way: it sends every crystal's cell outside, and needs the network each time.
- **The worker looks and fetches.** Rejected: workers may have no way out, and each would keep its own copies.
- **Placing every candidate.** Rejected: a wrong one costs minutes, and the intensities tell them apart first.

## Consequences

- Only the same packing is found. A known protein in a new crystal form needs molecular replacement, and is not looked for. Nor is a crystal whose reduction chose the wrong point group, or a cell that is a multiple of the entry's.
- An entry is kept as it was first fetched. A later revision is not.
- At most four entries of one protein are compared, and forty in all. In a trial on 3,000 PDB crystals this kept one of the right protein in 99.7% of the searches that had one.
- The limits (0.10 for a fit, 0.30 and three times any other protein for a clear match) rest on two test crystals. They are settings, to be set anew once more crystals have been seen.
