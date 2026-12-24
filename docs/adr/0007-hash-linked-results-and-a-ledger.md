# Results are hash-linked and entered in a ledger

*Decided by the maintainer on 2026-12-02, who asked for a blockchain-like approach to data provenance. Details in `docs/research/rapd3-result-summary.md` section 9.*

Every result carries a **record hash**: sha256 over the canonical JSON (RFC 8785) of its summary, its file references with their sha256, its provenance, and the record hashes of the results it was built on. Diffraction inputs enter through checksums of their master file and image range. Results therefore form a Merkle DAG, as commits do in git: a DIMPLE result's hash covers the mxi result it used, and through it the data.

The hub appends each accepted result's record hash to a **ledger**, an append-only list of `{seq, record_hash, prev_entry_hash, time}` kept in its store and copied to the shared record. The hub publishes the ledger's head as an event daily and on demand, and a site may copy it somewhere it does not control. A correction never edits a result; a newer result **supersedes** it, and both stay. `rapd3 verify <result>` checks a result's hashes back to the data, its files against their checksums, and its place in the ledger. _Not yet built (2026-12-24): the head can be read at `/api/v1/ledger/head`._

There is no distributed consensus, proof of work or second party that must agree.

_Amended 2026-12-05:_ two additions after a review of the idea.

- **No personal data in hashed content.** Provenance names who asked by record id only. Names, emails and free text are kept outside what any hash covers, in the people records or as annotations on the result, so they can be corrected or removed without breaking a chain. Immutability applies to ids, settings, figures and checksums, never to personal data.
- **An input hash beside the record hash.** Each result also carries an `input_hash` over the pipeline and its version, the complete settings, the input results' record hashes, the data and project-file checksums and the program versions, leaving out where, when and for whom it ran. It finds an earlier result for the same request, and it shows when the same request gave different results. It sits inside the provenance, so the record hash covers it. A rerun matches the input hash, not the record hash, because outputs are not byte-identical between runs.

_Amended 2026-12-06:_ what is hashed, made definite after a review of the phase 1 plan (P 8.1 decision 33).

- **Every file of a dataset is hashed**, master and data files, with sha256. The first worker to read the dataset does it alongside the job, so the answer is not delayed; the record hash and the ledger entry follow when it is done, and the dataset keeps the checksums for later jobs. _As built (2026-12-24): the result waits for the hashing if that takes longer than the job, and each job hashes the files again._
- **A record hash is computed over the stored document as written**, in canonical JSON, never by re-serialising a stored result through a newer summary model. Copied display values and any second-version copy of a record are outside the hash, like annotations.
- **Files on storage are checked by whatever can read them**: `rapd3 verify` from a machine that reads the location, and the copier as it copies. The hub records the checksums workers report but does not claim to have checked files it cannot read.

_Amended 2026-12-13:_ when the contract was built, the maintainer decided that the record hash also covers the **display blocks**. A result is written once, so hashing its blocks costs nothing, and without them a page could be shown altered tables or plots under a hash that still checks. The hash is taken over the whole stored document except `record_hash` and `annotations`, so it covers the result's ids, question, summary version and `supersedes` as well.

_Amended 2026-12-22:_ how a result comes to supersede another. A job is queued with `supersedes`, naming a wrong result on the same dataset that answers the same question; its own result, success or negative, carries that id under its record hash. A result is superseded once. If the job gives no result, nothing is superseded. A reader leaves a superseded result out: the outlet neither shows it in a dataset's summary nor counts it (ADR 0019), and rapd3's pages show it with a link to the one that corrects it.

## Why

Provenance listed beside a result shows how it was made, but not that the result, or anything it was built on, is unchanged since. A record hash that covers its inputs' hashes shows both: changing any earlier result breaks every hash after it. The ledger adds what the hashes cannot: that no result was removed, reordered or slipped in later. An anchor published outside the hub extends that to the hub's own operator.

What a blockchain adds beyond these two properties is agreement among parties who do not trust each other. rapd3 has one hub and one writer of its record (ADR 0001), so that part would add cost and machinery and buy nothing.

## Considered Options

- **Provenance as listed facts only** (D 5.1 as written). Rejected: it cannot show that a result or its lineage has not changed.
- **Record hashes without a ledger.** Rejected: a removed or back-dated result would leave no trace.
- **A public or permissioned blockchain.** Rejected: consensus among several parties solves a problem rapd3 does not have, at the cost of a network to run and slower writes.
- **Signing each result with a key per worker.** Deferred until a site asks. It would show which machine made a result, but needs keys on every worker and a way to revoke them.

## Consequences

- Results cannot be edited. A fix is a new result that supersedes the old, which ADR 0001's "never rewritten" already implied.
- Every field that enters the hash must serialise the same way everywhere, so the contract fixes canonical JSON and the hub computes the hash, not the worker. _As built (2026-12-13): the worker's runner seals the result, and the hub computes the hashes again and refuses one that differs._
- Imported results would sit outside the chain, which is one reason RAPD 2's results are not imported (ADR 0001 as amended 2026-12-02).
- A deleted file can be shown to be missing, not recovered. Keeping files is a matter for storage and backups, not for the ledger.
- A request to remove someone's personal data is met by editing people records and annotations, never results (amended 2026-12-05).
- Reusing an earlier result with the same input hash is possible but not yet a policy; it is decided with the planner rules that would use it.
- `rapd3 verify` needs the files and the lineage to be reachable; a result whose inputs live on storage it cannot read is reported as partly verified.
