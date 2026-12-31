# The website draws a model in its maps, with GemmiMol

*Proposed on 2026-12-31. The maintainer asked for a viewer to turn DIMPLE's model in its maps.*

A fit's result page shows its model in its maps, to turn, zoom and recontour, going from one unmodelled site to the next. A program that brings a report of its own, as sherd does, is shown by that instead.

- **GemmiMol draws it** (MIT licence; its Gemmi in WebAssembly is under MPL 2.0). It is the successor of UglyMol, was made for looking at DIMPLE results at a beamline, moves like Coot, and reads the two files a fit hands over, mmCIF and MTZ, as they are. The maps are calculated in the browser, in under a tenth of a second each for thaumatin at 1.5 Å.
- **It tells nobody what is in the crystal.** GemmiMol asks GitHub for the definition of each ligand it does not know, by name. That is turned off, and the viewer's page has a content policy that lets it connect only to the hub, so an update that brought the request back would be stopped. Without a definition a ligand's bonds are found from its atoms' distances.
- **It has a page of its own, in a frame.** A GemmiMol viewer cannot be taken down again, and listens to the whole window. The result page gives it the files by message.
- **It is read only when wanted.** Its 2.4 MB are fetched when the page has nearly been scrolled to it, and are no part of the site's first load.
- **Neighbouring molecules are shown** from the start: without them, their density looks unexplained.

## Considered Options

- **3Dmol.js,** which sherd's report uses. Its contours are thin, and sherd computes its own; that work is sherd's.
- **Mol\*.** Far larger, and made for looking at structures more than at density.
- **Pictures only** (ADR 0028). They cannot be turned, and a site is judged by turning it.
