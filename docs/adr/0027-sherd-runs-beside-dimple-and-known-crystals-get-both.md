# sherd runs beside DIMPLE, and crystals the site knows get both

*Proposed on 2026-12-31. The maintainer asked for sherd beside DIMPLE, and for both to run by themselves on thaumatin, in preparation for running on targets users identify.*

sherd is NE-CAT's own program, in early development. Like DIMPLE it places a model in merged data, refines it and lists the density left over; it is meant to replace DIMPLE in time. Until its results have been compared on many crystals, rapd3 runs both.

- **One question, one summary.** `sherd-place` answers `fit-ligand` with `fit-ligand/1`, from the same inputs as `dimple-refine`. The website, the copier and share links need nothing new. What only sherd says (what each site looks like, and why it does not trust a model) is in display blocks.
- **Figures that compare.** R and R-free are sherd's on all reflections, not Servalcat's on those above 2σ, which read lower. Peak heights and nearest residues are measured by rapd3 with the same code for both. Scores do not compare: DIMPLE's is find-blobs' own, sherd's is electrons.
- **DIMPLE's figures are still the ones shown outside.** The dataset summary that remote shows (ADR 0019) has DIMPLE's R and R-free where there are any. Otherwise they would change program when the second job ended.
- **sherd waits its turn.** It is queued one step below DIMPLE in priority, and only if some worker takes it. It took 17 s on a thaumatin dataset where DIMPLE took 14 s, so it need not be kept off the fast machines, as the comparison integrations are (ADR 0024).
- **A known crystal is recognised by its cell and symmetry, not by its name.** The rule `fit-known-target` compares the standard reduction's with those of the targets the site lists, within 2% on each edge, in the same lattice and point group. In December's data one of seven runs with thaumatin's cell did not have it in its name.
- **What a person says comes first.** If the dataset's project holds a model, `dimple-after-reduce` places that, and the known targets are not looked at.

## Considered Options

- **Recognise thaumatin by the file or sample name.** Rejected: names are free text, and a wrong one would place the wrong model, or none.
- **Keep the site's model in the hub's own project.** Rejected: until datasets are tied to their samples' projects, every dataset has that project, so thaumatin would be placed in all of them. The models have a project id of their own.
- **Run sherd from inside `dimple-refine`.** Rejected: one failing would lose the other's result, and the two could not go to different workers.

## Consequences

- **A user's crystal with thaumatin's cell and symmetry would be fitted with thaumatin.** R-free shows that it is not. The result names its model, and the rule that asked for it.
- **For targets that users identify,** what remains is `project_of` following a dataset's sample to its project, and a way to give a project its model on the website. The jobs that follow are these.
- sherd's version number rarely changes, so provenance gives its commit too, which is known only when it is installed from git.
