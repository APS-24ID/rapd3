# DIMPLE's pictures are drawn by a job of their own

*Decided by the maintainer on 2026-12-31, with the design of the detailed result pages.*

DIMPLE can draw its two largest sites with Coot and Raster3D. Its result page shows such pictures. They are not drawn by `dimple-refine` but by a second pipeline, `dimple-pictures`, which a planner rule queues when DIMPLE has succeeded and found something.

- **R-free does not wait.** At NE-CAT DIMPLE runs first on a Mac, where CCP4's Coot, an Intel program, does not run. Sending DIMPLE to a Linux worker instead would put its answer behind whatever long comparison that worker is at.
- **Nothing is refined twice.** The job draws from the finished model and maps, in the views DIMPLE uses. It takes seconds.
- **It draws what DIMPLE cannot.** Raster3D has a fixed limit on detail, and on thaumatin at 1.5 Å three of DIMPLE's own six pictures failed on it. This shows the maps to 12 Å about the site, and to less for a view that is still too much. Any that cannot be drawn are counted, and the page says so.
- **It answers a question of its own,** `picture-fit`, so that its result is not taken for another fit. The website shows its pictures on the DIMPLE result they were drawn from, which the job names as its input.
- **sherd needs none.** Its report has the whole model and maps to turn. The website shows it in a frame that cannot act as the person signed in.

## Considered Options

- **`dimple -f png` in `dimple-refine`.** Rejected for the reasons above.
- **The website draws the model and maps itself.** Added the same day (ADR 0029), for any fit without a report of its own. The pictures stay: they are there at a glance, on a phone and where a browser cannot draw in 3D.
