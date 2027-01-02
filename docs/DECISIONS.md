# Decisions

Newest last. A decision is changed by a new entry that names the one it replaces. An entry
marked **to confirm** is a proposal until the owner has answered it.

## D1 · Purpose and scope (owner, 2026-12-19)

Build the target-state API for NCI Thesaurus and caDSR content that the NCI SIP MCP project
specifies: terminology, registry, the bridge between them, and the platform functions they
share. `spec/operations.yaml` is the scope. Its sources are the brief of 7 December 2026 and
the harmonization milestone of `CBIIT/nci-sip-mcp`; where they differ, the tracker wins,
because the brief is older.

Later parts, each its own milestone: a browsing interface; a curator interface to propose new
NCIt concepts and map them to other terminologies (Uberon, ICD-O-3 and ICD-O-4); and the MCP
face of the brief, generated from the catalogue.

Not a goal: deriving atomic concepts automatically. That work stays in the ONTOPRISM
repository, which is left as it is.

**What the first version does not give the MCP server.** Of its 30 tools (28 when this was written; counted again on
1 January 2027), 8 depend on operations that are not `in`, and two are served in part:

| Tool | Depends on | Reason |
|---|---|---|
| `resolve_stored_value` | B10 | no source for code maps (A10, the maps in the release, is in since D50) |
| `match_data_elements`, `match_value_meanings`, `harmonize_data_dictionary` | S2, S3 | caDSR's matching models cannot be mirrored |
| `get_form` | B8 | no source for forms |
| `get_code_map` | B10 | no source for collections |
| `get_permissible_value` | B4 | the export has no permissible-value identifier |
| `resolve_registry_release` | B1 | excluded by tracker D-1 |
| `list_mapsets`, `list_mapset_entries` | A10 | the two sets of D50; the others need a licence or a source each (D47, D51) |

## D2 · Local installation first, cloud second (owner, 2026-12-19)

The first version runs on one workstation. A cloud version follows later. Part 3 of the brief
proposes its design, but the tracker has not adopted it (D-9, #1167: "deferred"; ARCH-1 to
ARCH-8 are open), so the cloud target is undecided. The local design keeps the three
properties that any such design depends on:

- content is built once per content state and never changed afterwards;
- services keep no state and only read;
- a new content state is loaded beside the old one, and one switch makes it current.

## D3 · No registry state; references are checked against a named NCIt release (to confirm)

The project does not build a caDSR registry release, as-of reads or item revisions (tracker
D-1, #1160). A registry answer names the export it was loaded from.

caDSR does not record which NCIt release a concept reference was made against; it confirmed
this on 10 December 2026, and the request for a release on each reference was withdrawn
(`docs/upstream/cadsr.md` in nci-sip-mcp; the remaining need is tracked there in #924). So:

- A concept reference is served as `{system, code, role, order}` with the primary flag where
  the source supplies it. `systemVersion` is absent, because caDSR does not supply it.
- Beside it the answer carries `checkedAgainst {terminology, version, status, replacement}`:
  whether the code is active, retired or absent in one named NCIt release, and its replacement
  where NCIt names one.
- The release is the one the request names with `terminology=ncit@<version>`. Without it, the
  release is the default that the builder recorded for the loaded export. That default is a
  fixed release, not a moving alias, so an unnamed read is still reproducible. (Replaced by D37: the current
  release, always named.)
- "Active" does not mean "unchanged". A code can stay active while its definition is rewritten
  or the concept is split; this check does not see that, and every answer says so (#924
  records 537 rewritten definitions and 563 splits between 21.01d and 26.11e).

**Question for the owner.** This reads "pin the NCIt release in the associated concepts" as a
release chosen per read, with a recorded default. The other reading is a pin stored with each
data element's associations and changed only by a curator. That would need a place to store
it and a rule for who sets it; it is not planned here.

**Owner's answer (2026-12-19).** The details of pinning are still to be determined. One idea to
research: derive the NCIt release of a component's concept association from the start or end
date in the record, by relating that date to the monthly NCIt release of that time.

**Research so far** (2026-12-19):

- The export of 1 July 2026 holds only two kinds of date, both on permissible values. Of
  740,002 permissible values, 727,573 have a `PVBEGINDATE` and 2,102 a `PVENDDATE`, counted
  over all 14 members. No other element of the export is a date. Data elements, data element
  concepts, value domains, object classes, properties and concept references carry none. So the
  idea can be tried for permissible values only.
- A permissible value's begin date says when the value entered the value domain. That it is
  also when its concepts were associated is not established, and the dates suggest otherwise in
  part. They run from 2002 to 2026: about 123,000 fall before 2008, and 146,870, a fifth of all,
  fall in 2018 alone. A spike of that size looks like a load date.
- fairdata's parser reads `BEGINDATE`, `ENDDATE`, `DATECREATED` and `DATEMODIFIED` on a data
  element (`fairlib/src/fairlib/repositories/cadsr/parser.py:416-419`). The export of 1 July
  2026 has none of them, so those fields are always empty there. Whether another published
  caDSR file, or an older export, carries such dates is the open research question.
- Which archived NCIt releases can be downloaded is not established. The EVS file server
  answers a request for a missing file with HTTP 200 and an HTML page (`text/html`, 2,873
  bytes), so a status of 200 proves nothing; a real file answers `application/zip` with its
  size. For `archive/<v>_Release/Thesaurus_<v>.OWL.zip` that holds for 26.09d, and does not
  for 08.01d, 10.01d, 12.01d, 15.01d, 18.01e and 21.01d. Older releases may use another file
  name; the archive's index page is built by a script, and its list was not read.

## D4 · Sources: published files only (owner confirmed the sources, 2026-12-19)

Content comes from files that EVS and caDSR publish: NCIt release files and the public caDSR
XML export. The live EVS and caDSR APIs are not harvested.

**The export of 1 July 2026**, checked on 2026-12-19 (14 XML members, 122 MB):

- 81,209 data element rows, of which 79,835 are distinct pairs of public id and version, for
  79,157 public ids. 589 pairs are repeated. The builder keeps one row per pair and fails the
  build if two rows of one pair differ.
- Each row embeds its data element concept (with object class, property and conceptual
  domain), its value domain (with representation and permissible values), reference
  documents, classifications and alternate names.
- A permissible value has no identifier of its own. Its concepts arrive as three joined lists
  (codes, origins, display orders), with no primary flag.
- Counted on 2026-12-21 (#29, #31): 627 public ids have more than one version, and 54 rows
  exceed 1 MB as XML. The plan review's figures for the concept lists (422 unequal, 2,220
  without origin, 14,433 compound, 3,830 non-NCIt `C<digits>`) were not reproduced on any basis.
  Over the 109,418 distinct value meanings:
  - 35,311 have no concepts, and 74,107 have them, with 110,144 code tokens.
  - In 702 the lists differ in length. In each the origin list is the shorter, and 537 have none.
    The missing origin is not always the last, so origins are paired by place only when the
    lists have one length. 1,066 tokens have no origin.
  - 1,700 tokens are compound codes (`C45255::22`).
  - 919 `C<digits>` codes are labelled CTCAE.
  - 544 tokens have the form of a UMLS CUI: 543 without an origin, 1 labelled NCI Thesaurus.
  - 1,199 tokens are neither `C<digits>` nor compound.

**Consequences:**

- Forms, collections and models have no source (`needs-source` in the catalogue).
- Only the item versions the export contains can be served.
- Only a standalone code whose origin is NCI Thesaurus or CTCAE (the second since D52) is checked against NCIt.
  Everything else is passed through with its source label, or as `unknown`.
  - A standalone code is `C` followed by digits and nothing else, after the text is trimmed. A compound code
    (`C45255::22`) is not one, and neither is free text.
  - The rule is the same for structured concepts (of an object class, property or representation) and value meaning
    tokens: an NCIt reference has the origin NCI Thesaurus or CTCAE (D52) and a standalone code. Until 2026-12-29 a structured
    concept also needed the `EVS_SOURCE` `NCI_CONCEPT_CODE`; D36 took that back.
  - A structured concept's code in concept usage is trimmed, as a value meaning's tokens are. Its item keeps the
    export's text. A compound structured code has the limit `compound`, as a value meaning's has. The build's count
    of `compound` counts it once per distinct item's concept, beside the value meanings' tokens.
  - A code of that form which the release checked against does not hold is told `absent`, whatever label the export gave
    it (#162, advisor's ruling of 2026-12-29). C1000093, a UMLS identifier labelled NCI Thesaurus, is the case today;
    NCIt's own codes have at most six digits. The day NCIt issues codes of seven, this is looked at again.
  - Added 2026-12-23 (#69, advisor's ruling): the builder had marked 81 compound, 6 untrimmed and 3 free-text
    structured codes as NCIt references.
- The live caDSR API supplies what the export lacks (permissible-value ids, a source and a
  primary flag per concept). Using it as a second source is the owner's decision, and caDSR
  will require authentication (tracker D-4).
- Matching and search by meaning are this project's own, and every such answer says so.
  caDSR's CDE Match and CDE AI Engine are not reproduced.

**Licence.** NCIt is published under CC BY 4.0, and every terminology answer carries that
attribution (rule X8). The public files themselves contain identifiers of licensed code
systems (MedDRA, SNOMED CT and LOINC labels in the export; ICD-O-3 codes in NCIt). Proposal:
serve such identifiers as the public file publishes them, with their source label, and serve
nothing else of a licensed code system. The tracker's question on this is open (D-6, #1164).

**Owner's answer (2026-12-19).** EVS and caDSR content is loaded only from the files they
publish. The live APIs may later be queried for equivalence testing, not yet; each such use
still needs the owner's approval first (`AGENTS.md`). The licence proposal above stays open.

**Checked 2026-12-19:** NCIt 26.09d can still be downloaded. On the EVS file server,
`archive/26.09d_Release/Thesaurus_26.09d.OWL.zip` answers `application/zip`, 45,866,376 bytes,
and `ThesaurusInf_26.09d.OWL.zip` answers `application/zip`, 49,763,211 bytes.

**Not verified:** which NCIt file (stated, inferred or flat) reproduces the hierarchy that EVS
serves; whether older registry exports exist in an archive folder.

## D5 · Local infrastructure (to confirm; its read store replaced by D13)

| Function | Local |
|---|---|
| State store | a directory of immutable, checksummed files |
| Items and precomputed lists | OpenSearch, behind an item-store interface |
| Search and completion | OpenSearch, one node, one index set per content state, an alias for `current` |
| Encoder for search by meaning | none in the first version (S1 is lexical only) |
| Triple store | chosen with the SPARQL face, not before |
| Service | one FastAPI process (Python 3.14) |
| Gateway and edge | none; the service sets status codes, problem details, validators, request identifiers and cross-origin headers |
| Builder | a command-line build per content state |
| Curation | PostgreSQL, added with the curator interface |

Reasons:

- OpenSearch serves lexical search and completion from one index, EVS's release notes name it,
  and `datatables-backend` reads it directly for the browsing tables.
- One store keeps the installation small. Items and lists sit behind an interface, so that
  another store can serve them later without touching the operations.
- PostgreSQL holds only what people write. Served content is never read from it.

The item-store interface is fixed now, because its limits shape the data:

- three calls: get by key, batch get, and one page of a list by key and cursor;
- a stated maximum item size, with long lists (permissible values, descendants, usage) stored
  in chunks and never nested inside their parent;
- the status of each referenced code per NCIt release in its own small index, so that loading
  another NCIt release does not re-index the registry.

Known limits:

- `datatables-backend` on OpenSearch reads the first and the last pages of any result, but
  refuses a page in the middle of a result larger than the index's result window (10,000 by
  default) with `page_out_of_range` (its `docs/rules.md`, "Paging past the window"). The
  browsing tables must filter or search to reach such a page; this is settled with that
  milestone.
- A response time measured on this store says nothing about another store.

Not verified: build time and index size for one NCIt release and one registry export on this
workstation, and the OpenSearch client on Python 3.14 under this project's load. Milestone 0
measures them before more is built on them. Partial evidence for the client: the live
OpenSearch tests of `datatables-backend` run on Python 3.14 against OpenSearch 3.10.0 and
2.19.7, and passed on its main branch on 2026-12-19 (run 50516842787). That covers that
library's queries, not a build or a bulk load.

**Owner's answer (2026-12-19).** "If OpenSearch is the best option locally (and in the cloud)
then lets use it. Howver I think It might be more expensive that postgresql and pgvector."

**Recommendation (advisor, coordinator agreeing; to confirm by the owner): PostgreSQL first.**
Items, precomputed lists and the browsing tables go into PostgreSQL in any case. Search and
completion go there too, unless the check below fails; then OpenSearch is added for search and
completion only.

- Most operations in scope are keyed reads, paged lists and joins, not search: A1 to A7, A9,
  B2 to B4, B6, B7, S4, S5, S7 and P1. In PostgreSQL they are tables, joins and keyset cursors.
  In OpenSearch they need the item-store layer above (maximum item size, chunked lists, a
  separate status index) and joins in application code. That layer mirrors the brief's cloud
  design, which puts items and precomputed lists in DynamoDB and search in OpenSearch (page
  42); the tracker has not adopted that design (D2).
- One system instead of two: curation needs PostgreSQL anyway (the table above). PostgreSQL
  has no result window, so D8's paging limit and `page_out_of_range` do not arise.
- The data is small: about 930,000 searchable names, synonyms and definitions of NCIt, and
  about 80,000 data elements. Prefix queries of PostgreSQL's full-text search state A15's rule
  almost word for word, and one row per name or synonym says what matched. The tracker asks for
  stated ranking and tie rules (nci-sip-mcp #1211, #1212), which an explicit order states.
- Cost. AWS's public price list for us-east-1, published 2026-12-10, shows a provisioned
  OpenSearch node costing the same as or less than RDS PostgreSQL with the same memory: for
  example 8 GiB, $0.135 an hour against $0.168. The cost that counts is the second system, since
  OpenSearch never replaces PostgreSQL here, and a JVM needs more memory for the same data.
  The cloud target is undecided (D2).

The coordinator first proposed OpenSearch, for its native BM25, completion and hybrid scoring.
Two points weaken that argument. `datatables-backend` plans vectors on pgvector and OpenSearch
alike (its #553). And nci-sip-mcp's hybrid weights were calibrated on SQLite's BM25, so they
need a new evaluation on either engine.

**The check that can fail**, early in milestone 0, on a full NCIt 26.09d in PostgreSQL:

- A15's rule, with what matched, at a 95th percentile under 200 ms;
- A8's match types, with stated order and ties, under 1 s, compared with nci-sip-mcp's
  recorded search answers (D6);
- the descendants of C3262 paged by cursor to the end, and S4's join for a broad concept, under
  300 ms a page.

The queries are named in the milestone 0 plan before the run, taken from nci-sip-mcp's
recorded search requests, so the set cannot be tuned afterwards. The check fails if a time
limit is missed, or if, without an explanation, a concept that a stated match type must
include is missing from an answer or one it must exclude is present. An order that differs
from a recorded EVS answer is listed and explained; it is no failure by itself, since EVS's
ranking does not define the match types.

If the search parts fail, OpenSearch comes in for search and completion. Items and lists stay
in PostgreSQL, so nothing built is discarded. Until the owner answers, this entry stays a
proposal, and `ARCHITECTURE.md` is unchanged.

## D6 · How a change is accepted (2026-12-19)

- **Contract.** `spec/openapi.yaml` is written by hand from the catalogue. The suite fails if a
  route line of an operation with `scope: in` is missing from it, or if the contract the
  service serves differs from it.
- **Rules.** Each rule is one test applied to every route in scope, with the exceptions in
  `rule_notes` of the catalogue. A rule deferred there is not tested.
- **Terminology content.** The first release loaded is the one the nci-sip-mcp fixtures were
  recorded on (26.09d, if it can still be downloaded), at a pinned commit of that repository.
  Recorded answers are compared field by field; a difference is explained or fixed. Known
  difference: the recorded `level` of a descendant is not always the shortest path.
- **Registry content.** The loaded registry is compared with the export itself: every pair of
  public id and version is present, and a sample of rows is compared field by field. The
  recorded caDSR answers of nci-sip-mcp come from the live API at a later date and are not an
  oracle for the export.
- **Two releases.** A test loads two NCIt releases side by side, switches the alias and
  switches it back, and checks that a code retired between them is reported as such.
- **Response times.** Item read 300 ms, completion 200 ms, search 1 s at the 95th percentile,
  measured locally on one process. The brief defines them under a load model that is not
  reproduced here.

## D7 · Reuse datatables-backend and sveltedt; roles and quality bar (owner, 2026-12-19)

The owner's words: "The goal is to reuse datatables-backend (which will get semantic search
ability), we also want the GUI from ontoprism (or better) but leveraging the sveltest package."
"sveltest" means `@coding_doc/sveltedt` (owner, 2026-12-19, through the advisor).

- **Browsing interface.** It reuses `datatables-backend` (PyPI) and `@coding_doc/sveltedt`
  (npm). Its look and its pages start from the ONTOPRISM frontend (`ontoprism/frontend`:
  SvelteKit, Svelte 5, Tailwind 4), which is copied from and never changed there.
- **Roles.** A coordinator manages the implementation, executing tasks itself or delegating
  them. An advisor advises, gives a second opinion and breaks ties; where the two disagree the
  advisor decides, and the owner can overrule either. `AGENTS.md` states how.
- **Quality bar.** Top quality for production code, tests and documentation; standard tooling,
  best practice and industry standards; a clean architecture (KISS, DRY); test coverage above
  95 % without padding; no flaky tests; every test shown to test what it claims; no overkill
  custom solution. Simple but effective wins.

## D8 · Where datatables-backend fits (coordinator, advisor agrees for the first version; to confirm)

An assessment of D7's goal, for the owner to confirm, since it narrows a goal the owner stated.

`datatables-backend` serves the browsing tables and no operation of `spec/operations.yaml`.
Its answer is DataTables' wire contract, which differs from the catalogue's rules in what they
are about, not in detail (its `docs/rules.md` and `docs/PRD.md`, read 2026-12-19):

- paging is by offset (`start`, `length`); X4 asks for cursors;
- a user's mistake is HTTP 200 with `error` and `errorCode`; X2 asks for the status code and a
  problem detail;
- the request is DataTables' column, order and search model; the catalogue's operations take
  their own parameters;
- an OpenSearch page in the middle of a result larger than the index's result window is
  refused (D5, known limits).

The alternative, the library underneath catalogue operations with an opaque cursor wrapping an
offset, inherits that refusal and so breaks X4 on any list longer than the window, such as
the descendants of a broad concept: for Neoplasm (C3262) Shared SI counted 15,863 on
7 December 2026 (the brief, page 23). The browsing routes are the
interface's own, outside the catalogue; they read the same indexes of a named content state
and show which.

**Cost.** Two query paths over the same indexes: the service's and the tables'. Rule: the
index mappings and field names are declared once, in this project, and both paths import
them; the tables get no mapping of their own.

**Search by meaning.** `datatables-backend` has no semantic search today; no issue, branch or
document of that repository describes it (checked 2026-12-19). Changes to it are made in its
own repository. **Question for the owner:** search by meaning will exist in
`datatables-backend` for the tables. Should the API's search by meaning (S1, `semantic` and
`hybrid` modes, now `later`) share that implementation, and where should the shared part live?
Without an answer the project ends with two searches by meaning. The answer also bears on D5's
encoder line.

**Owner's answer (2026-12-19).** Wait for `datatables-backend` and `sveltedt` to implement
search by meaning, then use it. S1's `semantic` and `hybrid` modes stay `later` until then.

## D9 · Licence: Apache-2.0 (owner, 2026-12-19)

The repository's code is licensed under the Apache License 2.0, as ONTOPRISM and
`CBIIT/nci-sip-mcp` are. This covers the code only: content built from NCIt releases stays
CC BY 4.0 with its attribution, and licensed code systems follow D4.

## D10 · The code that builds the NCIt semantic index comes from nci-sip-mcp (owner, 2026-12-19; replaced by D12)

The owner: the NCIt semantic index infrastructure, meaning the code that creates the index, is
lifted wholesale from `CBIIT/nci-sip-mcp`. Its content is built here, from the release files.

What that code is (read 2026-12-19 at nci-sip-mcp `84b2dce`, `docs/ncit-semantic-index.md`):

- `src/ncit_index`: six modules and a one-line `__init__`, about 1,825 lines, Apache-2.0 as
  this project is. At import time it needs only the standard library and `sqlite3`. Every
  vector operation needs NumPy (its `index` extra: `numpy>=2.5,<3`), and a real model needs
  `sentence-transformers` and `huggingface_hub`.
- It embeds each concept's preferred name, synonyms and definitions as separate field vectors,
  and stores them in SQLite as float32 with an FTS5 table beside them; search is an exact scan,
  and hybrid ranking is `0.55 * BM25 + 0.45 * vector`. Builds carry ids and are evaluated before
  an atomic activation; the model, its dimensions and its revision are checked at serving time.
- Its recorded model is `cambridgeltl/SapBERT-from-PubMedBERT-fulltext`, 768 dimensions,
  revision `090663c3ae57bf35ffe4d0d468a2a88d03051a4d`.
- Its build downloads release-pinned EVS search pages from the live API, and the extraction of
  the records from those pages lives outside the package (`src/nci_sip_mcp/evs.py`). Neither is
  lifted: this project feeds the same records from the NCIt release files (D4).
- Lifted files keep their notices and say where they came from (repository and commit) and
  that they were changed (Apache-2.0, section 4).

**Question for the owner.** Today's answers point at two implementations of search by
meaning: the one `datatables-backend` will offer (D8), and this lifted index. Which of the two
serves S1's `semantic` mode for NCIt? If both stay, what is each for? This is the "two
searches by meaning" that D8 warns about.

**Open:** the index keeps its own SQLite store and its own activation, beside the read store
of D5; it is built with S1's `semantic` mode, which is `later`.

**caDSR's model, as far as it is known** (owner: "figure out what model they are using"):

- caDSR's CDE AI Engine is the likely successor of CDE Match. On 17 December 2026 caDSR
  reported one embedding model, fixed until replaced (nci-sip-mcp #686).
- Its contract names model variants, and its request example uses `"CDEMeta-SapBERT"`. The
  variant record describes the model family with examples such as MiniLM, MPNet and SapBERT.
- The operation that lists the variants, `GET getEmbeddingVariants`, needs authentication;
  nci-sip-mcp recorded 401 on production and staging.

Which model caDSR uses is therefore not established. Two ways to learn it: an answer from caDSR
in nci-sip-mcp #686, where this project does not write; or an authorized call to
`getEmbeddingVariants`, which is a live call and needs the owner's approval and a credential.

## D11 · Content updates: easy, from the files (owner, 2026-12-19; the method to confirm)

The owner: it must be easy to update the EVS and caDSR content, either incrementally or by
refreshing all of it from the files.

What the owner's other projects do (read 2026-12-19 by two search agents; the claims with a
file below were checked by hand):

- **ONTOPRISM:** a full rebuild from the files every time. A new NCIt store is built as a
  candidate beside the active one and checked against count bounds
  (`ontolib/.../ncit/sibling_store.py`, `CandidateValidationPolicy`). An activation journal
  then swaps it in, with rollback states (`ontolib/.../ncit/activation.py`). A caDSR candidate
  file replaces the active one by an atomic rename (`scripts/data_build.py:497`). A conditional
  download (HTTP 304) only avoids fetching an unchanged file again (`ncit/owl_download.py`). A
  release-delta report explains what changed between two releases and loads nothing
  (`scripts/release_delta.py`, `ontolib/.../ncit/release_delta.py`).
- **fairdata:** a full rebuild, cleared first and in place (`cadsr/database.py` deletes every
  table's rows), with no switch for readers. The one per-record comparison is in the caDSR
  embeddings: a data element is re-embedded only if its version, modification date or text hash
  changed, and embeddings of removed elements are deleted (`cadsr/vector_sync.py`). Its
  modification date is always empty on this export (D3).

Neither loads content incrementally.

**Proposal:**

- Every update is a new content state: a full build from the files of one source, loaded beside
  the current state and made current by one switch, with the switch back as rollback (D2,
  `ARCHITECTURE.md`).
- The first version: one command per source, a full build, and no build when the source's
  file has not changed, by checksum.
- Once embeddings exist (D10), an unchanged record's embedding is reused by content hash, as
  fairdata does.
- A published state is never patched (`AGENTS.md`). An "incremental" update therefore means a
  build that reuses unchanged work, never a change to served content.
- Milestone 0 measures a full build. Incremental machinery beyond reuse is built only if the
  measured full build is too slow for the update cycle (EVS publishes monthly).

## D12 · Search by meaning comes from datatables-backend (owner, 2026-12-19; its reading and its second bullet replaced by D14)

Replaces D10's plan to lift the index code into this project, and answers D10's question.

The owner: "oncospec and the nci-sip-mcp serve are 2 separate projects." And:
"datatable-backend package should absorb all functionality provided in nci-sip-mcp - if the
current issues or codebase miss functionality send a message to the datatables-advisor".

- **Reading, to confirm:** "all functionality" is read as nci-sip-mcp's search by meaning (its
  NCIt index: providers, model checks, field vectors, lexical, semantic and hybrid ranking,
  builds, activation and evaluation), not the MCP server's 28 tools.
- So this project builds no index of its own. S1's `semantic` and `hybrid` modes use what
  `datatables-backend` provides, once it exists. The two projects share no store and no
  service.
- **State in `datatables-backend`** (read 2026-12-19). Its #547 is open: an app hands a table
  up to 256 ranked keys, because "the library cannot run that search itself"; the issue's body
  records the owner's decisions of 2026-12-19 on the argument's name, the cap and the
  requirements' wording. Its #553 is planned on demand: a vector search inside the table's
  query, on pgvector and OpenSearch k-NN, where the app supplies the embed function and "the
  library never calls a model itself". Neither covers providers, model checks, field vectors, hybrid
  ranking, builds or evaluation. The coordinator sent that gap list to `dt-backend-advisor`,
  which takes the scope to the owner, since it changes that library's purpose and the design
  of #547 and #553.
- **What this project needs from it**, as sent: search with filters applied inside the
  neighbour search and paging past the first 256 hits for the browsing tables; for S1, a call
  outside the DataTables wire contract (D8) that returns ranked keys with scores, the matched
  field and the model identity; and its engine on PostgreSQL if D5 is confirmed.
- **`dt-backend-advisor`'s answers** (2026-12-19). These are its picks, not plans; the owner
  has not decided the scope:
  - It sees PostgreSQL with pgvector as one of the first two engines, ranking text with
    PostgreSQL's own full-text ranking (`ts_rank_cd`), not BM25. The library creates no
    database extensions, and BM25 on PostgreSQL needs one. nci-sip-mcp's hybrid floors were
    calibrated on SQLite's BM25, so they are measured again on whatever is chosen.
  - Its picks also include a Python call of its own: a search that returns hits (key, score,
    matched field) and the model identity, needs no DataTables request, and serves the tables'
    `fetch` too. S1 would call it and keep its cursors and problem details here. No such call
    exists today, and it would be new public surface for its owner to decide.
  - Cursors over an approximate neighbour search are not as stable as X4 asks; deep paging by
    relevance is exact only on a full scan. This binds S1 on either store and is the first
    question of its #553 spike.

**caDSR's model** (owner: "is it possble to find out via api call whether they are using
sentence-transformers/all-mpnet-base-v2?"):

- Yes, with one authorized call. caDSR's recorded contract declares, for each variant that
  `GET getEmbeddingVariants` returns, `model_base` ("Underlying model name or checkpoint"),
  `model_family` and `fine_tuned`. Unauthenticated calls and nci-sip-mcp's staging credential
  get 401. The call needs a working credential and the owner's approval (`AGENTS.md`).
- **Owner (2026-12-19):** wait. No call to caDSR is possible until the project has its
  credentials.
- The evidence on file points away from all-mpnet-base-v2. The brief describes the CDE AI
  Engine as "a retrieval and reranking pipeline on a customised SapBERT model" (page 35; team
  information of 8 October 2026 on page 48), and the contract's request example names the
  variant `CDEMeta-SapBERT`. Both models produce 768 dimensions, so dimensions cannot tell them
  apart.
- What the answer is worth: if `fine_tuned` is true and the weights are not published, knowing
  the base model does not reproduce caDSR's vectors. D1 already says caDSR's matching models
  cannot be mirrored.

## D13 · The read store is PostgreSQL first (owner, 2026-12-19)

Replaces D5's read store, its item-store interface and its known limits. The rest of D5's
table stands. The owner: "yes, PostgreSQL first", confirming the recommendation recorded in D5
with its check and its fallback. The owner decided the store, as the table states. The bullets
below are the design that follows from it: the coordinator's, with the advisor agreeing.

| Function | Local |
|---|---|
| Items, precomputed lists, browsing tables | PostgreSQL |
| Search and completion | PostgreSQL full-text search, unless D5's check fails; then OpenSearch for these alone |
| Vectors for search by meaning | with `datatables-backend` (D12), expected on pgvector; not in the first version |
| Curation | PostgreSQL, a database of its own, added with the curator interface |

- **One server, separate databases.** Served content and curation share the server, not a
  database. The curator interface never writes served content (`ARCHITECTURE.md`).
- **Content states.** Each content state is loaded into a schema of its own, beside its
  predecessor. A small table names the state that `current` resolves to; changing that row
  is the switch, and changing it back is the rollback. A loaded schema is never changed (D2).
- **Lists** (descendants, permissible values, usage) are tables read by keyset cursors with
  a total order, the code or key being the last key. No maximum item size and no chunking are
  needed.
- **Reference status per NCIt release** (D3) needs nothing stored: it is a join of the
  registry's references with that release's concepts. Whether to precompute it, in the check
  state's own schema, is decided with D3 and by measurement.
- **No result window.** D5's known limit for `datatables-backend` on OpenSearch does not arise.
  So one of D8's reasons, that wrapping its offset paging in a cursor inherits that refusal,
  no longer applies. D8's conclusion now rests on the wire-contract differences alone: offset
  paging, errors as HTTP 200, and DataTables' own request model. D8's rule, restated: the
  tables are declared once in this project, and both query paths use that declaration.
- **The check** in D5 runs early in milestone 0 and decides whether OpenSearch enters. Its
  result is recorded here when it has run.

**The store as built (milestone 0.2, coordinator, advisor agreeing).** PostgreSQL first is the
owner's decision; what follows is design.

- PostgreSQL 18.7, the official Debian image pinned by digest in `compose.yaml`, from which CI
  starts the server too. Not 19.0: a .0 release, nothing in 19 is needed here, and a later
  switch is a reload from the files.
- UTF8 with the builtin locale provider and `C.UTF-8`, set once at `initdb`, so text sorts the
  same on every platform and every database inherits it.
- A catalogue schema `oncospec` holds the loaded states (terminology, version, table layout,
  manifest and its checksum) and, per terminology, the state `current` names. Each state is a
  schema `state_<id>`, its name derived from the row's integer id, so no request or release
  text becomes an identifier. A load is one transaction and never activates the state.
- The loader checks the manifest's format and every file's checksum while the rows stream to
  the server (client-side COPY), so the bytes checked are the bytes sent and the server never
  reads the state directory.
- A state already loaded is refused, and so, for now, is another build of the same version; a
  correction under the same version needs a rule of its own when one is needed.

**D5's check on the full release (milestone 0.3, run 3, 2026-12-20; coordinator, confirmed by the
advisor on 2026-12-20).** `scripts/check_d5.py` on NCIt 26.09d (`docs/evidence/m0.3-d5-26.09d-run-3.json`,
raw), with the query set fixed in the M0.3 plan before the run: PostgreSQL 18.7 in the podman VM
`oncospec-vm` (4 CPUs, 8 GiB) on an Apple-silicon workstation (the report's CPU count is the
host's), one warm-up pass, 20 timed passes, one connection, sequential. The store functions are
timed (one round trip each, `search` two with a filter); A2 through HTTP on `oncospec serve`.

| Part | Limit | Measured (ms) |
|---|---|---|
| A15, 54 texts × 20 | p95 under 200 | p50 0.55, p95 107.5, p99 214.1, max 219.7 |
| A8, 47 runs × 20 | p95 under 1,000 | p50 0.70, p95 223.4, p99 299.1, max 309.4 |
| A4, C3262 to its last page (159 pages of 100) and C4817 within depth 2 | each page under 300 | max 1.19 |
| A2 full view, 165 recorded and the 10 largest concepts × 20 | p95 under 300; max against `A2_LIMIT` 2 s | p50 1.28, p95 1.48, p99 2.17, max 2.49 |

Run 3 is the check with the fifth reason; the query set and the limits are those of runs 1 and 2
(`docs/evidence/m0.3-d5-26.09d-run-1.json`, `…-run-2.json`), whose p95s differ from these by at
most 15 ms. Run 2 was the first after review: A8's 8 second-page runs whose recorded
first page has no further page are listed in the report as "no second page" and not timed; run 1
timed them as copies of page 1. Runs 1 and 2 failed only on the 13 absences below.

- Every answer equals the reference evaluation over the state's files
  (`scripts/reference_queries.py`): hits, order, totals and next keys, for every completion text,
  every search run and every descendants page. C3262's 159 pages hold its 15,808 descendants
  once each. The closure equals a recursive query over `parents` for C3262's descendants (15,808
  rows) and for the recorded concepts' ancestors (1,512 rows).
- The limits are met. Per query, completion of a single letter is the slow case: `a` p95
  216.6 ms, `t` 174.8, `e` 109.4; every other text is under 30 ms. The limit is on the part's p95,
  as fixed before the run, so it is met. A15's route adds HTTP and JSON, measured when it is built.
- Measured by the advisor outside the fixed set, so not part of the check (`oncospec_full`, one
  connection, p50): completion of `c` 241 ms, `s` 190, `a` 211, `t` 173; search by prefix `c`
  with status Retired_Concept 819 ms, `c` with P319 825 ms, `a` with status Retired_Concept
  745 ms; no text with P319 227 ms. So one-letter texts are the open point for both routes. A15's
  milestone decides between a minimum of two characters and the precomputed top-N table of the
  plan's risks; A8's milestone evaluates a filter once per concept, not once per matching names
  row (the filter's correlated `exists` runs for each matching row). Neither is a reason for
  another engine.
- Every concept EVS returned that our results lack has a reason from the closed list
  (27 in all: any-one-word 12, part-of-word 2, similar-word 13). `similar-word`, the fifth reason
  (advisor, 2026-12-20): a name word and a term word, not equal, share their first five
  characters; the report names both words. The 13 are EVS's `contains` for "transgender
  identity", whose names have "Identifier" (12) or "Identification" (1). How EVS matched them is
  not established: their Porter stems (ident, identifi, identif) are not equal, and a stem used
  as a prefix would fit, but EVS's code was not read. The reason says what the words share, not
  how EVS matched.
- The build of 26.09d takes 35.6 s and 2.4 GB at its peak; the load, with its indexes and
  statistics, 13.4 s.
- `scripts/compare_recordings.py` on the 165 recorded concepts
  (`docs/evidence/m0.3-recordings-26.09d.json`) agrees in every compared field: parents with the
  defining parents 135 of 135 (the stated `subClassOf` edges alone 118), children 75, leaf 165,
  roles as own and ancestors' 84, associations 79 (with 2 memberships EVS computes left out),
  inverse associations 4, inverse roles 1. So D4's stated file reproduces EVS's hierarchy, roles
  and associations on the recorded sample; the inferred file is not needed on this evidence.

**Decision (coordinator, confirmed by the advisor on 2026-12-20):** PostgreSQL stays the engine for
search and completion; OpenSearch does not enter.

**The registry state in the store (milestone 0.5, #32; coordinator, design on #32).** Design within the owner's
decision above.

- **The catalogue names a state by kind and source.** `oncospec.states` has `kind` (`terminology` or `registry`) and
  `source` (`ncit`, `cadsr`) where it had `terminology`, and `oncospec.current` is keyed by `source`. The kind comes
  from the manifest, which names either a `terminology` or a `registry`. The catalogue is created where it is missing
  and never altered: the loader and the service refuse one of the earlier shape and name the remedy, a new database.
- **Layout 3** is the first registry layout; layout 2 stays NCIt's, so a state's layout alone names its tables. One
  table per file of the caDSR state (format 1), each keeping the line as `document` with the columns a read queries
  generated from it: every item keyed by its public id and version (text, as the export writes them), the permissible
  values by their place in the file (so a value domain keeps the export's order) and indexed by value domain, concept
  usage indexed by code and by data element. Statistics are taken in the load.
- **Reads by kind.** A1 lists terminologies only, and a registry read through a terminology route is an unknown state;
  P1 lists every state with its kind and source. `activate cadsr@<version>` makes an export current, as for NCIt.
- **The full export** (`cadsr@2026-07-01`, 79,835 data elements, 1,172,448 concept usage lines) builds in 47.6 s
  (1.48 GB at its peak) and loads in 8.3 s, with its indexes and statistics (one run on the workstation of
  2026-12-22, into the local PostgreSQL 18 beside the full NCIt 26.09d, which loaded in 14.2 s). Rebuilt after #69
  on 2026-12-23 it took 73 s (1.49 GB) and loaded in 10.7 s into a new database, which then replaced the old one.
  The workstation was under other sessions' load.
- **The loaded export equals the export (D6, #33; re-run for #69 and for D36).** `scripts/compare_registry.py` reads the
  export with its own parser and finds no difference (`docs/evidence/m0.5-registry-2026-07-01.json`, the run of
  2026-12-29 with D36's rule). Each change of the builder's rule was built again and loaded into a new database; no
  state loaded before was changed. The loaded state was built from
  this zip and holds every item key of every kind. Its counts are the builder's (81,209 rows, 79,835 pairs, 589
  repeated, 195,987 permissible values, 1,172,448 concept usage lines, and the limits 702, 1,066, 2,259 and, since D36,
  1,422 of `other-source`), and so
  are all concept usage lines and every value meaning's parsed concept lists. The 533 data elements sampled (the
  fixture's 33 limit cases and the 500 of lowest SHA-256) agree leaf by leaf, and each limit case of the issue is
  shown by at least one of them, but a code in UMLS CUI form labelled NCI Thesaurus. Paired by place, the export has
  that only in three MedDRA code elements (3292830@1, 4337066@1.1, 4337095@1.1), which the licensed-content rule
  keeps out of the fixture; their concept usage lines are among those compared. The run on 2026-12-23 after #69
  took 89 s (71 s for the export, 18 s for the store) at 547 MB, on the workstation (Apple M4 Max, 16 cores,
  128 GB) with PostgreSQL 18.7, while other sessions' work ran (load average 13 to 16). The first, before #69, took
  64 s.
- **S4's join keeps D5's limit on an unloaded run, and misses it for the broadest root under load (#34, re-run for
  #69 and for D36).** `scripts/check_s4.py` ran `queries.usage` on `ncit@26.09d` and `cadsr@2026-07-01`. Its query set was fixed
  by rule, every page equalled the reading of the state files, and it timed 5 passes in pages of 100.
  - **The run with D36's rule** (`docs/evidence/m0.5-s4-26.09d-2026-07-01.json`, 2026-12-29, 21:30 to 21:46 PST, at a
    load of 4) found no failure. Over all 15,110 pages p95 was 160 ms (p50 11 ms, max 738 ms).
    - **More data elements are found,** as D36 says: C20189 Property or Attribute 67,628 (43 more than before), C3262
      Neoplasm 7,577 (101 more, 93 of them by the object class). Of the ten codes used directly by the most data
      elements none has more.
    - **C20189's** p95 was 169 ms over 677 pages, C3262's 81 ms (by one role at most 86), the ten codes' at most 16 ms.
      Two walks had a page that took over half a second (738 and 593 ms); the limit is for 95 of 100 pages.
  - **The order of versions changed with #181** (2026-12-30): they sort as decimal numbers (D37), where they were two
    counters. One pass over all pages (`docs/evidence/m0.5-s4-order-26.09d-2026-07-01.json`, 12:14 to 12:21 PST, at a load
    of 4 to 6) found no failure: p95 156 ms over 3,022 pages, C20189's 164 ms. A run at a load of 48 at its start had
    the right content and missed the limit for C20189 (362 ms). Asked in turn at a load of 4, the old and the new order
    both took 163 ms for it.
  - **The run after #69** found no failure. It used the export
    built again after #69, in a new database. Over all 15,095 pages p95 was 155 ms (p50 11 ms, max 481 ms).
    - **C20189 Property or Attribute** is the root whose code and descendants the most data elements use: 67,585
      of 79,835. Over its 676 pages, p95 was 162 ms (p50 150 ms, max 481 ms).
    - **C3262 Neoplasm** (7,476 data elements): p95 79 ms; per role at most 85 ms.
    - **The ten codes used directly by the most data elements** (6,608 to 18,999 each): p95 at most 17 ms.
    - **Both rule-4 codes** were within the limit too.
  - **The two runs before #69** missed the limit for C20189 alone: p95 690 ms (at fed8916) and 357 ms (at
    9bb3751). Other sessions' work loaded the workstation then: the load average was 12 to 17 just after the first
    run. This run started at a 1-minute load average of 7.7, which fell to 5.4 by its end. Two sessions had paused
    their work for it, but Time Machine and Spotlight still ran.
  - **What #69 changed in the answers:** C20189's total rose by 3 data elements. The structured concepts' NCIt
    codes with a trailing space are now trimmed, so they now count. The spread between the runs was not measured
    apart from the load, so C20189's margin on a loaded machine is not known.
  - **The cost:** each page counts and orders every data element of the query again, which for C20189 means about
    400,000 usage lines.
  - **No index added:** a covering index on `concept_usage` (code, `ncit`, role, with the data element's key),
    measured in a scratch database, gained nothing, so layout 3 is unchanged.
  - **Conditions:** the run took 16 min at 1.76 GB on the workstation (Apple M4 Max, 16 cores, 128 GB), with
    PostgreSQL 18.7. The runs before #69 took 27 and 39 min.
  - **Unbounded entries:** an entry's uses have no upper limit. The largest is a data element with 1,204 uses below
    C20189 (78,222 bytes as JSON); C3262's largest has 1,014, all through its value meanings.
  - **Uses that cannot be read:** 10 codes marked as NCIt references, on 36 usage lines, have no concept in 26.09d.
    All are `C<digits>` codes the release lacks, and `usage` refuses them, as A4 does. Before #69 there were 100
    codes on 785 lines. The other 90 were structured concepts' codes that the builder marked `ncit` without D4's
    standalone-code test: 81 compound, 6 NCIt codes with a trailing space, and 3 free texts.
  - **No decision for the owner now** (advisor, 2026-12-23). The limit is met with room at a load of 5 to 8. The
    question whether D5's limit holds for a root concept on a loaded machine, or the route bounds such a query (by
    role or depth, or by a total it does not count), comes back when the route is built and timed through HTTP.
    Nothing was changed to pass.
- **A4's parents and children through HTTP keep D5's limit (#35).** `scripts/check_a4.py` walked both lists of 185
  concepts on `ncit@26.09d` through `oncospec serve` (`docs/evidence/m1.1-a4-parents-children-26.09d.json`):
  - **The set** was fixed by rule: the 165 recorded concepts, plus the ten with the most children (C107687 the most,
    3,234 in 33 pages) and the ten with the most parents (C160108 the most, 40).
  - **No failure.** Every page equalled the reference reading of the state files: codes, edges, summaries, total
    and cursors. The parents of the 135 recorded concepts that record parents, and the children of the 75 that
    record children, equal EVS's recordings.
  - **Timing:** 5 timed passes after one untimed walk, on one kept-alive connection.
    - parents: 925 pages, p50 8.4 ms, p95 22.6 ms, max 108 ms;
    - children: 1,700 pages, p50 13.5 ms, p95 34.0 ms, max 131 ms.
  - **Conditions:** the run took 28 min, most of it the reference reading the 336 MB concepts file per page, on the
    workstation while other sessions' work ran. The load average was 40 at the start and 57 to 71 during the passes,
    so the margin to 300 ms is wide even under load.
  - **The time limit:** `TIME_LIMITS['A4']` is 2 s for these two lists. #36 and #37 confirm it or split it once
    their worst cases are measured.
- **A4's ancestors and descendants through HTTP keep D5's limit too (#36).** `check_a4` walked the four lists by rule
  on `ncit@26.09d` (`docs/evidence/m1.1-a4-ancestors-descendants-26.09d.json`):
  - **The walks:** the parents and children above; C3262's descendants to their end (15,808, 159 pages); C4817's to
    depth 2; C7057, which has the most descendants (51,038, 511 pages, 21 deep), whole and within depth 21; and the
    ancestors of the ten concepts with the most (C187393 has 83) and of the recorded concepts.
  - **No failure.** Every page equalled the reference reading, and the pages held each total once.
  - **Timing,** p95 a page: parents 24.0 ms, children 34.0, ancestors 22.3, descendants 62.4 (5,910 pages, max 184).
  - **The worst pages, judged apart** (the advisor's ruling on #36): C7057's pages that hold its widest depth, depth 9
    with 10,396 rows, had a p95 of 74.3 ms over 525 timed pages. Its walk within depth 21 had 66.7 ms. No index was
    added to the closure.
  - **Conditions:** the load average was 44 to 62, from other sessions' work. So `TIME_LIMITS['A4']` stays 2 s for
    these four lists; #37 confirms it for paths.
  - **The order changed with #36:** A4's lists are ordered by depth, then code number, where descendants were by code
    as text. The M0.3 evidence (`m0.3-d5-26.09d-run-*.json`) keeps the text order it was run with, and `check_d5`
    now pages by the new order.
  - **15 concepts are deprecated without the status `Retired_Concept`** (D23), listed in the evidence.
- **A5's relationships through HTTP keep D5's limit on 26.09d (#38).** `check_a5` walked 500 lists by rule on
  `ncit@26.09d` (`docs/evidence/m1.1-a5-relationships-26.09d.json`): each recorded concept's relationships unfiltered,
  outgoing and incoming, and the worst case of each kind of walk.
  - **No failure.** Every page equalled the reference reading, and the pages held each total once. EVS's recordings
    agree on every field they hold: associations (79 concepts), inverse associations (4), inverse roles (1) and roles
    (84). EVS's roles are the concept's own and its ancestors' (`roles_exact` 84 of 84); A5 serves the own ones. The
    owner decided on 2026-12-24 that the first version serves only those, said in the docs and in the contract
    (`getRelationships`); inherited roles, if wanted later, would come from the published inferred file
    (`ThesaurusInf_*.OWL.zip`).
  - **Timing,** p95 a page: 104.7 ms over 15,590 timed pages (max 328). The worst cases: C61410's incoming
    relationships (33,183, 332 pages) 109.3 ms, and all of them 115.9; C1909's outgoing (4,262) 58.2; C14225's
    incoming R41 (1,423) 63.9; C97735's outgoing R131 (123) 92.8.
  - **The first run missed,** at 513 ms over every page and 522 and 625 ms for C61410. The query joined the concepts
    before it picked the page; e6b4bb8 picks the page first, and the run above was made on it. No index was added.
  - **Conditions:** the load average was 24 to 31, from other sessions' work. So `TIME_LIMITS['A5']` is 2 s.
- **A4's paths through HTTP keep D5's limit on 26.09d (#37).** `check_a4` walked the paths of a set fixed by rule
  on `ncit@26.09d` (`docs/evidence/m1.1-a4-paths-26.09d.json`), in the same run as A4's four other lists, which
  passed again:
  - **The walks:** the ten concepts with the most paths to a root (C162272 has the most, 2,061 paths on 21 pages; the
    tenth, C226506, has 1,182), the concept with the longest path (C36209, 24 concepts, the lowest of the concepts
    whose longest path is that long), and the recorded concepts.
  - **No failure.** Every page equalled the reference reading, with its paths, its concepts, its total and its cursor,
    and every walk held its total, each path once.
  - **Timing,** p95 a page: 115.9 ms over 1,600 timed paths pages (max 236). C162272's pages, judged on a line of
    their own against the same limit (the advisor's pass rule on #37): 178.5 ms over 105.
  - **The cost** is the number of partial paths, the sum of the paths' lengths; C162272's is also the largest,
    28,481. Each page builds all of a concept's paths, so its last page costs what its first does.
  - **The cursor holds an offset,** the number of paths served: a content state never changes and the cursor is bound
    to its release. A keyset would carry a whole path, up to 24 codes. An offset is accepted only as a positive
    multiple of 100 below the total.
  - **Cycles:** the builder refuses a cyclic parent graph (`ncit_parents.closure`), so every path ends. Since #40 it
    also refuses a release in which one concept's paths sum to more than `ncit.MAX_PATH_WORK` (300,000) concepts.
  - **Conditions:** the load average was 20 to 99, from other sessions' work. So `TIME_LIMITS['A4']` stays 2 s for
    paths too.
- **NCIt state format 3 and table layout 4 (#40).** The builder adds `kinds.jsonl` (the declared roles and associations,
  with their labels) and `history.jsonl` (D27). It keeps NHC0 as an entry and types every entry by the label its
  property is declared with. Layout 4 adds the tables `kinds` and `history` and an index on `roles (target)`. Layout 3
  is caDSR's, so NCIt's new number is 4. The service reads layout 4 only, and every NCIt state is rebuilt and loaded
  into a new database. Figures on 26.09d (2026-12-24; the build with the history file took 169 s at 2.56 GB
  peak): the index on `roles (target)` cuts A5's incoming walks from a median of 16 to 21 ms to 6 to 7 ms at one
  client, over three rounds of 795 queries
  (`docs/evidence/m1.1-layout4-roles-target-index-26.09d.json`); check_a5 passes, p99 111 ms and max 223 ms over
  15,590 timed pages under a load of 26 to 59 (`m1.1-layout4-a5-26.09d.json`; layout 3 had p99 160 ms, max 328 ms);
  check_a4 passes (`m1.1-layout4-a4-26.09d.json`); the recordings comparison is unchanged; #85's reader finds every
  field equal on every route for all 213,524 concepts, its only differences six 503 answers in one burst at a load
  of 64 to 84, each 200 when asked again (`m1.1-layout4-reader-26.09d.json`). D5 holds on layout 4
  (`m1.1-layout4-d5-26.09d.json`, 2026-12-25, load 6 to 8, 20 timed passes): A15 p95 116.5 ms, A8 p95 248.0 ms, A4's
  3,200 pages max 14.7 ms, A2 p95 1.8 ms and max 7.7 ms, every answer equal to the reference. An earlier run at a load
  of 55 to 78 missed the 300 ms limit on 3 of 3,200 descendants pages (C3262, unbounded). Those were pauses of the
  checker's own garbage collector over its in-memory reference, not the store, so `check_d5` now times each pass with
  Python's collector off (#97). The build bounds the closure as a whole at `MAX_CLOSURE`, 16,000,000 rows (about ten
  times 26.09d's 1,640,321), refused while it is computed with the count reached, beside `MAX_PATH_WORK` for one
  concept's paths, since the closure of a chain grows as the square of its length. A4's children page costs about
  N log N in a concept's children, every page alike (57 ms at 50,000 children and 260 to 290 ms at 200,000 on a loaded
  machine, 2026-12-25), against 3,234 at most in 26.09d; it is
  not bounded, as a wide root is real content in other terminologies (D20), and stays within A4's limits there.
- **A3, A6 and A9 through HTTP keep D5's limit on 26.09d (#46, #40, #45).** Each check ran alone, one after the other,
  through `oncospec serve` on layout 4 (2026-12-25, 22:19 to 22:22 PST). No failure in any of them:
  - **A3, the batch read** (`docs/evidence/m1.3-a3-26.09d.json`): every result equals A2's answer for the same concept
    and view. p95 21.1 ms over 45 timed answers (max 21.3). The largest answer a batch can have, the 100 concepts with
    the largest full view, is 1,389,387 bytes, under the 2 MB bound. Twice and four times the 100 keys are refused in
    under 1 ms.
  - **A6, the kinds** (`docs/evidence/m1.1-a6-26.09d.json`): 97 roles, 53 associations and the parents' entry, 151 in
    all, equal the release file; 14,692 bytes, p95 2.1 ms over 200 reads (max 2.5).
  - **A9, the value sets** (`docs/evidence/m1.3-a9-26.09d.json`): the ten value sets with the most members, the recorded
    ones and those without a member, of 2,844, equal the reference reading on every page. p95 13.9 ms over 11,600 timed
    requests (max 23.6); C61410, the largest with 33,183 members on 332 pages, 14.7 ms.
  - **A9 at 4N** (D26, `docs/evidence/m1.3-a9-4n-26.09d.json`): a members page counts the whole set each time, so its
    cost grows with the set. C61410's first page had a p95 of 18.6 ms at its 33,183 members and 44.4 ms at 132,732,
    the second page 18.7 and 45.1, over 200 rounds asked in turn. The larger set is C61410 with further concepts of the release as members, in a scratch copy
    of the database that is no content state.
  - **Conditions:** the 1-minute load average was 12.5 at the start, above 10, from other sessions' work; it was 10.2
    after A6, 7.6 when A9 started and 2.9 at the end. So `TIME_LIMITS` stays 2 s for A3, A6 and A9.
- **A7's two routes equal the release's own files on 26.09d (#48).** `scripts/check_a7.py` read `Thesaurus.owl` and the
  history zip on its own and compared the history and the replacements of all 214,851 codes that either holds through
  HTTP: no difference (`docs/evidence/m1.3-a7-26.09d.json`, 2026-12-29, 22:50 to 23:07 PST). 1,327 codes have rows and
  no concept, 50 concepts have no row; 2,303 codes have a replacement; seven have two, six of them the same concept on two
  dates; and 18 replacements are themselves retired. Two codes with one, C141271 and C153410, are active.
  - **The times:** p95 was 4.7 ms over 95 histories (max 6.1) and 22.0 ms over 20 batches of up to 100 codes (max 23.1), at
    a load of 3 to 5. A first run at a load of 67 to 87 had 35.6 and 78.1 ms. `TIME_LIMITS` stays 2 s for A7, as for the
    other reads.
- **M1.1's answers equal the release file (#85, row 6).** `scripts/compare_release.py` read `Thesaurus.owl` 26.09d on
  its own and compared A2's full view, A4's five lists and A5's relationships of all 213,524 concepts through HTTP,
  every page: 15,602,704 comparisons, no difference (`docs/evidence/m1.1-reader-26.09d.json`, made at f2573c0 on
  2026-12-25 in 29 min, four servers, a load of 21 at the start and 29 at the end).
  - **Nothing invented:** each object's members are compared as a set, so one the file does not give is a difference.
    Each of the 15,452 code numbers below the highest that no class has is answered `unknown-concept`.
  - **What it does not show** is listed in the report: A2's summary view, the filters, the content of `license`, the
    order of a concept's entries, headers, and a concept above the file's highest number.
  - **What the reader leaves out** is counted in the report: 171 `owl:disjointWith`, and 497 axioms on the
    declarations of properties, which no route about a concept serves. An axiom on a concept that it could not place
    would stop it.
  - The earlier run's six 503 answers did not come back.

## D14 · Search by meaning: the library takes the query side, this project the build side (owner, 2026-12-19)

**Its build side in this project is withdrawn by D29** (2026-12-25): OncoSpec builds no index of its own.

Replaces D12's reading of "absorb all functionality" and its sentence "So this project builds no
index of its own." The library takes the query side only, so D12's question whether "all
functionality" means the MCP server's 28 tools is closed: it means neither those tools nor the
whole index, only the query side below. What stands in D12: the gap list sent, what this project
needs from the library, and the part on caDSR's model.

The owner, asked whether `datatables-backend` takes the query side and this project's builder
the build side: "correct but check with the dt-backend-abdvisor to make sure". In
`datatables-backend`'s session the owner chose "option A" (the library takes the table side
only; the build side lives in the adopting project), and said "we want to make sure this
package stays broadly adoptable" and "we should NOT overfit this for oncospec or the
nci-sip-mcp". On nci-sip-mcp, in the same session (relayed by `dt-backend-advisor`): it keeps its
own index for now, as a temporary solution until EVS has its own, and may adopt this project's
solution later, if it is still pre-production and there is a benefit. `dt-backend-advisor`
confirmed the split on 2026-12-19.

The labels are `dt-backend-advisor`'s. OWNER: typed by the owner there. AGREED: settled between
that project's coordinator and advisor, which the owner can overrule. PICK: its
recommendation, to be confirmed by its #553 spike. INFERRED: reasoning, nothing run. Most of the
query side is PICK, so it is expected here, not decided.

**`datatables-backend`, the query side** (its #553, planned after ranked keys #548 to #552, no
date):

- neighbour search under the request's filters, PostgreSQL with pgvector first;
- fusion of a text ranking and a vector ranking by rank (PICK: Reciprocal Rank Fusion). The
  text ranking is an expression this project declares, and a table with no text half is the
  base case, so the choice of text ranking is this project's and its DDL; `ts_rank_cd` over a
  `tsvector` is only the documented example, and a BM25 extension is another. PostgreSQL's built-in ranking uses no corpus statistics, so it is measured before
  it is relied on;
- a total order with the table's key last; that two calls return the same order is not
  promised, since pgvector's results differ once an approximate index exists and the planner
  may change plan as the offset grows;
- vectors in a child table carrying the parent's key; the best child row places the parent,
  and the declared child columns come back with it, so "what matched" is a column of this
  project's table (AGREED);
- the score as a row value (PICK);
- a query vector of the wrong length refused before the query (AGREED), and nothing else about
  the model;
- a schema chosen per request.

**This project, everything else:**

- embedding providers, and embedding the search text at request time, cached per text; the
  library is handed the query vector only, per call, and never calls a model (an embed function
  could not serve its sync and async paths alike, and a table would re-embed on every page and
  sort). So when S1's `semantic` mode is built, the service needs an encoder at request time:
  D5's "no encoder in the first version" ends there, and the one stateless process then loads
  a model;
- the build from the release files, activation and rollback, and the evaluation gate, all as
  derived tables of a content state (D13), not as a separate index store;
- the model identity: name, dimensions and revision recorded per content state, compared with
  the embed function, and stated in every answer (AGREED);
- the DDL: the child table, its vector index, the `tsvector` column and its index;
- the mapping of answers: S1 reaches the library through its Python `fetch`, not through HTTP,
  reading key, score and the declared columns from the rows; cursors, truncation notices and
  problem details are this project's (AGREED as the thing to test; whether `fetch` is enough
  is a question of the spike). D8 stays right for the wire contract.

Whether to lift nci-sip-mcp's provider module or its evaluation method is decided when S1's
`semantic` mode is built. None of its SQLite storage, build ids or activation code is needed,
because content states do that (D13). D10's line on Apache-2.0 notices applies to whatever is
lifted.

Not planned until S1's `semantic` mode is built, and then decided by measurement: a reranker,
boosts for codes, typo matching. Nothing is shared as a package; that is revisited if a second
consumer of the build side appears. Open on both sides: what a count means for a scored result
and how deep it can be paged (PICK there: the first N fused hits, N being the window below).

**The seam.** This project defines the layout. The library is expected to need one vector
column of one fixed length per table (`vector` or `halfvec`), an index built for the distance
operator it queries with, and the parent's key in the child row (INFERRED). The table that says
what matched in lexical search (one row per name or synonym, with the concept's code, a kind, a
position and a `tsvector`) has the shape of that child table, and is designed with that in mind
in milestone 0.3. Nothing is built for vectors before S1's `semantic` mode.

**Cautions for S1's `semantic` mode.** These come from an adversarial review of the library's
plan by `dt-backend-advisor`, which read code, issues and documentation and ran nothing. They
are the agreed premises of that project's #553 spike, not released behaviour, and get no public
name before both parts of the spike report. The spike (two parts, about 4 to 6 agent-days)
starts after ranked keys (#548 to #552), which come after that project's release 1.5.3. S1's
design works with either outcome (relayed by the advisor from `dt-backend-advisor`,
2026-12-19).

- Results end at a window: the best N fused hits, from which the count and every page come;
  pages past N are empty. N is a bound of its own, not the table-wide bounded count, and is
  not yet named or sized. S1's answer
  says it is cut at N (X4); paging through all matches by relevance is not offered.
- Cursors over a scored result: plan for one of two until the spike measures
  reproducibility, either an exact search where the filters are narrow, or the candidate keys
  of a query kept on this side for the life of a cursor. Immutable content states remove one
  source of drift; an exact scan avoids the other two and is measured first, before any
  cursor machinery is designed.
- Every searchable row needs a vector that is not NULL and not zero, or stays out of the
  searched table. pgvector's index holds no NULL vector and, under cosine distance, no zero
  vector, so such a row is found by an exact plan and missed by the index. The builder checks
  it.
- A reranker's input is open there (two calls, a hook, or a call returning candidate keys). No
  reranker is planned here.
- What `search[value]` means when a query vector is passed is undecided there and is that
  project's owner's call; text and vector will probably be passed separately. Not fixed here.

D5's check covers lexical search only. Ranking quality for search by meaning on PostgreSQL is
unmeasured until S1's `semantic` mode is built; if it then proves too weak, the same fallback
applies as for lexical search (a search engine beside PostgreSQL, the items staying). A
consequence for the owner to see: if the lexical check fails and search moves to OpenSearch,
search by meaning through the library is not to be expected there soon. OpenSearch's own rank
fusion needs a search pipeline that the cluster's owner creates, and the library's second
engine is only prototyped in the spike's second part. PostgreSQL is the path with a plan.

## D15 · The rest of D5 is confirmed (owner, 2026-12-19)

The owner: "agreed", to the rest of D5's table: the state store as a directory of immutable,
checksummed files; one FastAPI process on Python 3.14; a command-line build per content state;
no gateway or edge; the triple store chosen with the SPARQL face, not before; and no encoder for
search by meaning in the first version. The read store and curation are D13's.

The three points the owner agreed with in view, as the advisor put them:

- The file state store is now a choice, not a necessity, since the read store is PostgreSQL.
  It is kept: every load and every recovery starts from it, and a published state can be
  checked against its checksums.
- Python 3.14 only. PyPI shows builds for 3.14 of the packages that need them (for example
  asyncpg 0.32.0); that a package installs is not yet that it runs, which each milestone shows.
- No gateway means no authentication and no rate limit. That is right for one workstation
  only; the cloud phase decides it (D2).

## D16 · The answer's shape, problem types, the licence statement, the reader role (coordinator, advisor agreeing, 2026-12-19)

Design, for every route that follows A2. The brief prescribes no field names, no envelope and no view default for
A2 (pages 10, 11 and 17), so these are this project's.

- **Envelope.** An answer is `state` (the content state read: terminology, version and the release's own date where
  it has one; for a request that said `current`, the release that alias named), `license` where the answer carries
  content, and the resource itself. A read that said `current` also names the pinned read in `Content-Location`.
- **Views.** `summary` is the default. A concept's full view drops nothing: every annotation of the release's class
  appears exactly once among `synonyms`, `definitions` and `properties`, each as the builder stored it; `name`,
  `status` and `deprecated` are projections of entries that stay in `properties`. `status` is a list, since a class
  of 26.09d holds up to three; `deprecated` is served as the file writes `owl:deprecated`, and whether a concept is
  active is the reader's conclusion from it.
- **Problem types.** RFC 9457 problems with a closed list of types, each with one fixed title and one status,
  published as an enum in the contract (tracker #1217, CRh-EVS-21): `invalid-request` 400, `unknown-route` 404,
  `unknown-state` 404, `unknown-concept` 404, `unknown-value-set` 404 (A9, #45), `unknown-registry-item` 404
  (B2, #166; B3, #163; B4, #162; D37), `unknown-map-set` 404 (A10; D51), `method-not-allowed` 405, `internal`
  500, `unreadable-layout` 501 and `store-unavailable` 503. The list grows only by decision: a route that needs a type
  of its own adds it here and to the contract's enum, in the pull request that builds the route. A type is the relative
  reference `/problems/<name>`, compared as the string given. RFC 9457 (section 3.1.1) allows relative references and
  recommends absolute URIs; the project has no host of its own, a tag or URN would need an authority it does not have,
  and a repository URL would tie the contract to where the code lives. Making the types absolute later is a contract
  change. The paths are not routes. Every problem is `Cache-Control: no-store`.
  On 2026-12-25 the list gains `payload-too-large` 413 and `unsupported-media-type` 415, for the batch read's
  body (A3, #46; coordinator, advisor agreeing). On 2026-12-26 it gains `history-not-published` 404, for a state built
  without its release's history file (A7, #48; the advisor's ruling of 2026-12-24): no code is called unknown there.
- **The licence statement.** NCIt's release file states no licence. EVS's terms of use page,
  `https://evs.nci.nih.gov/ftp1/NCI_Thesaurus/ThesaurusTermsofUse.htm`, read on 2026-12-19 at 23:54 UTC, says: "The
  NCI Thesaurus™ is released under the Creative Commons Attribution 4.0 International license (CC BY 4.0)." So
  `license` is this project's statement of that page (`statedBy`), kept in one place in the service; its attribution
  is built from the release's version and date. A7's also names the release's history file (#48).
- **The reader role.** The service connects as a login role of its own, never the loader's: not a superuser, with
  `default_transaction_read_only` on, and read access only by default privileges that the loader's role grants once
  per database (`db/reader.sql`), so the reader sees only what the loader creates. PostgreSQL's `pg_read_all_data`
  was rejected: a member reads `pg_authid`, every role's password verifier included. The service refuses to start as
  a superuser or in a session that is not read-only.

## D17 · Cache validators, trace context, cross-origin access and the time limit (coordinator, advisor agreeing, 2026-12-20)

Design, for every terminology route that follows A2 (tracker #1218, #1219, #1220; the brief, pages 11 and 49).

- **ETag.** A strong entity tag, the SHA-256 of the answer's body. The body is a function of the content state,
  which never changes (D13), and of the service's code, so the tag is the same from every process and new when either
  changes, also when `current` moves. It is strong only while the service sends one encoding: compression at an edge
  must vary it or make it weak. A 304 and a HEAD have no body, so they name the state only through
  `Content-Location` and the representation stored by the client. There is no `Last-Modified`: the release's date is
  not an HTTP-date and the load time is no change of content.
- **Cache lifetimes** (replaced by D40). A read that names its release `public, max-age=86400`, a `current` read `public, max-age=60`,
  a problem `no-store` (D16). Not `immutable` for a year: the state is immutable, the representation is not (the next
  milestones add to A2's shape, a projection may be fixed, the licence statement is this project's), and a browser
  holding an immutable answer never revalidates, so its tag cannot help it. The long lifetime comes with a stable
  contract version and an edge an operator can purge at a deploy (the brief's I8).
- **Vary.** `Vary: Origin` on every response of a terminology route, with or without `Origin`: the answer differs by
  its presence, and a shared cache must know that.
- **Trace context.** W3C Trace Context (Level 1, a Recommendation). A valid incoming `traceparent` keeps its
  trace-id; a missing, invalid or repeated one starts a new trace and is never refused. Every response, the internal
  error included, carries `traceparent` version `00` with the trace-id, a span-id of its own and the caller's
  sampled flag (every other flag zero, as section 3.2.2.5.2 has vendors set them), `00` for a trace it started.
  The response header is `traceparent`, since Trace Context Level 2 (a Candidate Recommendation Draft of 28 March
  2024) defines no response header of its own and speaks of vendors that include `traceparent` in responses.
  `tracestate` is neither read nor returned: the service calls nothing downstream. The service's own log lines name
  the trace-id and span-id. OpenTelemetry replaces this when telemetry comes, in the cloud phase.
- **Cross-origin access.** On terminology routes (the rule note of X14): any origin, without credentials;
  methods GET and HEAD; request headers `If-None-Match`, `traceparent` and `tracestate`; exposed headers `ETag`,
  `Content-Location` and `traceparent`; a preflight valid for 600 seconds. A refused preflight is the problem
  `invalid-request`. `/openapi.json`, `/platform/states` and `/platform/limits`, by those exact paths, get it too: D19
  replaces the sentence
  that stood here ("The contract at `/openapi.json`, a platform route, stays without cross-origin access for now").
- **Not HTTP.** A malformed request line or header is answered by the HTTP server (uvicorn) before the service sees
  it: a 400 in plain text, the one answer outside the contract (the rule note of X2).
- **The time limit.** One deadline per request around everything A2 asks of the store (a pooled connection, the
  state, the concept): 2 seconds, `TIME_LIMITS['A2']` in the service, where every built operation has its own
  entry (published at `/platform/limits` since #24). One deadline is the one limit per operation that X10 publishes; asyncpg's statement and acquire timeouts would bound A2 only by their sum. A read past it is 503
  `store-unavailable`, logged as late with the limit named, and its query is cancelled on the server. The pool's
  statement timeout is the longest of the limits: it bounds that cancellation, which a server that has stopped answering never
  acknowledges, so such a read is answered within about twice the limit instead of never. The value was measured on
  the full release at M0.3 (D13) and is published with P5 (#24).

## D18 · Work is tracked in GitHub milestones and issues (owner, 2026-12-20)

Asked whether not using GitHub issues was deliberate (it was not: plans lived in the git-ignored `tmp/` and open work
in the agents' handover notes), the owner chose: "yes, adopt it and then create milestones and issues (including
technical debt), issue should be resolvable in the course of hours (agent wall clock time) and not exceed a 24h LOE.
milestones should be scoped around user benefit with an approximate maximum LOE of less than 7 days and 10 days max
(aggregate of the contained github issues). None of this is an exact science, flesh out as much as is
deterministically clear and fill in the details as we progress and understand the details better. Use tags for
priority, blocked (managed actively, i.e. removed once unblocked) there might be other use full categories."

- **Milestones** are scoped by what a client or user gains. Each description says who gains what, then "Done means:"
  and the checks. The issues of a milestone sum to under 7 agent days, 10 at most. An agent day is read as 8 agent
  hours (the coordinator's reading; the owner can correct it). Issues are written ahead where the work is already clear
  (M0.4 to M1.3 at the start); the milestones from M2.1 on carry a description only, and their issues are written
  when the milestone before them closes.
- **Issues** are done in hours. None is estimated over 24 agent hours; a larger one is split. Each says what changes,
  "Done when", and its estimate, with `Depends on #n` or `Blocked by #n` where that applies. A pull request closes its
  issues with `Closes #n`.
- **Labels.** `priority: high` (next, or other work waits for it), `priority: medium` (planned in its milestone),
  `priority: low` (theme lists). `blocked` (the body names the blocker; it is removed as soon as the blocker is gone).
  `needs-decision` (the owner or the advisor decides first). `type:` feature, fix, tech-debt, research, docs or
  tooling. `area:` terminology, registry, bridge, platform or content. `size:` S (up to 4 agent hours), M (up to 8),
  L (up to 24). The type, area and size labels follow `sveltedt`'s and `ontoprism`'s use of such labels.
- **Minor findings** go to a theme-list issue, one line each (`priority: low`, no milestone), never to an issue of
  their own (the owner's global rule).
- **What stays where.** Decisions stay in this file. A pull request's description holds its evidence. The plan of a
  milestone is its issues: the advisor reviews them there before building starts. Plans in `tmp/` are no longer
  written.

## D19 · Cross-origin access for the contract and the platform routes (owner, 2026-12-20)

The advisor asked the owner: "Do you approve cross-origin access to `/openapi.json` and `/platform/limits` on those
terms?" The owner answered "approved". Asked next, "Do you want `/platform/states` to allow cross-origin access on
the same terms as the other two?", he answered "yes".

- `/openapi.json`, `/platform/states` and `/platform/limits` allow cross-origin reads on D17's terms: any origin,
  without credentials, methods GET and HEAD, the same request and exposed headers, a preflight valid for 600 seconds.
  The policy applies to those exact paths; nothing else under `/platform/` gets it.
- There is no configurable allow-list. Registry routes stay without cross-origin access (CRh-caDSR-09, #1177).
- The cross-origin policy for all routes is revisited at the cloud milestone (M6). There it is likely set at a gateway
  or by the deployment's configuration.
- This replaces D17's sentence that the contract "stays without cross-origin access for now". X14's rule note in
  `spec/operations.yaml` says the same.

## D20 · The interface: three packages, two models, world class, fast and light (owner, 2026-12-23)

The owner's words, through the advisor, on 2026-12-23 (Pacific time):

- About 07:40: "Yes the intention was to use sveltedt, sveltekg and the datatables-backend and build oncospec on top
  of them". Earlier the same day, to dt-backend-advisor: "I think oncospec will be the first app to use all 3:
  sveltedt, sveltekg and datatables-backend".
- About 07:50: "for the gui part of oncospec we want to be inspired by the fairdata combined representation of graph
  and databale but make it a lot better".
- About 07:55: "with this project we \"shoot for the stars\", we want to be worldclass. It should demonstrate the
  cutting edge of a user interface interacting with NCIt (and other terminologies in EVS) and caDSR. The API should
  still be guided to comply with the API specs managed by the nci-sip-mcp project!"
- About 08:00: "performance is a critical aspect too".
- About 08:05: "also we do not want to kill the browser with overwhelimg amount of JS or TS libraries".

What it adds to D7, and how it is read until the interface milestone's plan says more:

- **Three packages.** The interface is built on `@coding_doc/sveltedt`, sveltekg (`hniedner/sveltekg`, the Svelte 5
  graph package set up on 2026-12-21) and `datatables-backend`. D7 named the first and the last.
- **Two models.** The look and pages still start from the ONTOPRISM frontend (D7). Where graph and table are linked,
  the model is fairdata's combined graph and table view, to be surpassed. Neither replaces the other. What to keep of
  fairdata's view and what to make better is a question for the owner in that plan. fairdata is read from here, never
  written.
- **The API rule is unchanged.** The catalogue follows nci-sip-mcp's harmonization milestone (`AGENTS.md`). Reads
  that only the interface needs stay outside the catalogue, as D8 puts `datatables-backend`'s routes there, and the
  same holds for what sveltekg needs.
- **Other EVS terminologies** are not in scope yet. No catalogue value changes, and nothing is built for another
  terminology, until the owner says which ones and when; some are licensed (`AGENTS.md`). Until then, nothing in the
  store, the routes or the interface assumes a single terminology. The catalogue's `source` already allows more.
- **Performance budgets** are set in that plan before building and checked in CI or by a recorded run, as D5 did for
  the API. Examples: the time to first rows, the time to draw a graph of a stated size, and the time for a graph
  selection to filter the table.
- **Browser weight** is budgeted the same way: compressed JavaScript per route and the number of runtime
  dependencies, measured in CI on the built app. Each runtime dependency beyond Svelte, sveltedt and sveltekg is
  justified in the plan. Heavy parts, such as the graph renderer, load only on the pages that draw a graph. What
  sveltedt and sveltekg pull in is theirs to keep small; if their bundles are the bulk, that is said to their
  sessions and not worked around here.
- Nothing changes in milestone 0.5.

## D21 · tsi is the candidate for search by meaning; adoption waits for a measurement (owner, 2026-12-23)

A proposal on D14's build side. It was asked for by the multi-project supervisor session, which said the owner
approved sending the request at about 11:45 PST on 2026-12-23; neither the coordinator nor the advisor heard that
from the owner. D14's own condition for revisiting has been met: "Nothing is shared as a package; that is revisited
if a second consumer of the build side appears". Since 2026-12-21 `hniedner/terminology-semantic-index` (tsi) does
that build side, and nci-sip-mcp already runs on a pinned commit of it.

**The owner's answer** (2026-12-23, about 20:05 PST, in the coordinator's session): "PR #72: tsi as the candidate for
semantic search, pending a speed test - approved". So tsi is the preferred candidate for S1's `semantic` and `hybrid`
modes, D14's build side is not started, and adoption waits for the measured spike below. The rest of this entry is
the proposal as the owner approved it; it was written by the coordinator, with the advisor agreeing.

**What was asked of the owner:** that tsi is the preferred candidate for S1's `semantic` and `hybrid` modes, and
that D14's build side is not started. S1's `semantic` mode is not in the first version, so nothing else is urgent.
Only tsi's 1.0 freeze, expected on 29 to 30 December, has a date. For that reason three questions were sent to
tsi-coordinator on 2026-12-23 at 13:44 PST, on the advisor's go-ahead, marked "no decision yet" (below).

Adoption itself is decided by a measured spike on NCIt 26.09d against stated limits (D5's 1 s at p95 for search,
per page), as D14 says ("decided by measurement"). If the spike fails, D14 stands. (D29, 2026-12-25: it no longer
does. tsi is made faster until it meets the rule; there is no fallback here.)

**What tsi is** (read at `d842c76` on 2026-12-23: its docs, code and issues #53, #83 and #85; nothing run):

- A Python library and the `tsi` command, terminology-agnostic, Apache-2.0, with no base runtime dependency.
- A build takes records (a key, (kind, text) pairs, attributes, a JSON payload) and stores them, immutably, in a
  PostgreSQL schema we name, beside the `state_<n>` schemas, with pgvector. It stores one vector per text.
- Activation, rollback, and an evaluation gate (hit@5 and MRR@10 against floors, on query sets we write). A search
  can name a build (`Pin(build_id=...)`), so OncoSpec can pin the build of the content state it resolved.
- Word, vector and hybrid search. The PostgreSQL search is exact (no result window), with an exact total, a stable
  order, and a page that names its build and model (provider, model, revision, dimensions).
- The embedding provider is ours; tsi loads no model and calls no service.

**If adopted, OncoSpec would no longer build:**

- the index build, its tables and DDL;
- activation and rollback of a search index, and the evaluation gate's machinery;
- the model identity record;
- neighbour search and fusion. tsi's hybrid scales each score to 0 to 1 and sums them (0.55 words, 0.45 vectors),
  not by rank as D14 expected.

**It would still own:**

- **The content states (D13) and `current`.** A tsi build is made from a content state's files and is never the
  source of truth. Builds are made only for the states the owner names, not for every loaded state. A read by
  meaning of a state without a build is a stated absence.
- **S1's lexical mode,** from the `names` table, as D5 measured it. (D30, 2026-12-26: search by words is to go to
  tsi too, under D30's condition; nothing is replaced yet.)
- **The embedding provider** (a local model; nothing calls EVS or a hosted model at request time without the owner's
  approval), its cache per text, and the model's licence.
- **The records fed to tsi** (grouping `names.jsonl` by code), and the evaluation sets and floors on our data,
  measured on PostgreSQL.
- **The answer:** S1's cursor (an opaque wrapper of tsi's offset and the build pin), truncation notices, problem
  details, and the content state and model named in every answer (X1, X4, D16).
- **The time limit (X10).** tsi is synchronous over a DB-API driver, so it runs in a thread with its own driver
  (pg8000; psycopg is LGPL-3.0). `asyncio.timeout` does not cancel that thread, so the limit is held on the server:
  a `statement_timeout` on that pool, the reader role for it, and a bound on its threads. This is a condition of the
  design, not a request to tsi.
- **The browsing tables,** which stay with `datatables-backend` (D8), taking tsi's result keys through its
  `ranked=` parameter.

**The cost of a build.** NCIt 26.09d has 213,524 concepts and 913,474 name lines, so one build is about 0.9 million
vectors. At 768 dimensions that is about 4 GB, by tsi's own figure of 4.2 GB for 200,000 records and 900,000 fields.
It is also one embedding run of 0.9 million texts with the local model, unmeasured. Each release given a build costs
both, which is why only named states get one.

**What the user would see:**

- Hybrid ranks its word half by tsi's BM25 and word splitter, while lexical mode uses `names`. The same query can
  find a concept in lexical mode and miss it, or rank it otherwise, in hybrid. The spike's evaluation measures this.
- A search by meaning in the browsing table shows at most 256 rows, the limit of `ranked=` (tsi #83).

**Speed, as read.** tsi's figure of a 1.4 to 2.8 s median per vector or hybrid candidate call was measured "in a
container with 2 GB of memory on a busy laptop", with tables of 4.2 GB that did not fit in memory (its design
document). It is a worst case, not tsi's speed, but no better figure exists yet, and every page repeats the exact
scan. The spike measures it with the tables in memory.

**The questions sent to tsi** (2026-12-23, 13:44 PST, marked "no decision yet"; no feature is asked for before its
1.0; its answers are added here when they arrive):

1. **Retention:** is there, or could there be, a setting under which activation prunes no build? Does a large
   `keep` have any cost?
2. **Format:** the vector column is already a fixed-length `vector(n)`. Can an approximate index and a stated
   candidate window be added in 1.x without changing PostgreSQL format 1? Will the 1.0 notes say so?
3. **Speed:** what does the 1.4 to 2.8 s become with the tables in memory, if tsi has that figure?

tsi-coordinator's answers (2026-12-23, read from its code, not tried with many builds):

1. **Retention.**
   - `activate(build_id, keep=N)` keeps the N builds active before. There is no "all", but a large N has that effect.
   - N must be given at each activation, since one call with a smaller `keep` prunes (the deployment file sets it
     for `tsi`).
   - A build never activated is removed at the next activation, and one withdrawn by a rollback does not count.
   - The cost is disk, in full for each build (NCIt: 4.2 GB), and a slowly growing catalog document. A search
     reads only its own build.
   - A kept build is served through `Pin(build_id=...)`. Each needs an admission under the ranking searched with,
     so a change of weights means evaluating every kept build again.
   - For OncoSpec: every named state's build is activated once, always with the same large `keep`.
2. **Format.**
   - An index on the vector column is technically an addition, and a window would be named in the ranking's identity.
   - The 1.0 commitments (`docs/adopting.md`): a later 1.x reads what an earlier one wrote, may write new builds in a
     newer format, and an existing ranking keeps its rules. So approximate search can come in 1.x as another
     ranking.
   - It is not promised that format 1 stays as it is, and approximate search is not planned yet.
3. **Speed.** No figure yet. tsi's #52 run measures PostgreSQL 19 on a GitHub runner with 4 GB of `shared_buffers`,
   real NCIt and SapBERT vectors, with and without filters, expected on 2026-12-23. Every vector is compared, so the
   time grows with the build's size. The spike reads that figure first.

Whether `Hit` will name the matched text and its position can wait: JSON only gains fields after 1.0.

**What it does to `datatables-backend`.** D14 records the owner's "option A" there, and that project's #553 spike
counts OncoSpec as the consumer of its vector query side. If adopted, this withdraws that consumer.
`dt-backend-advisor` was told on 2026-12-23 after the owner's answer: tsi is the candidate, and the consumer is
withdrawn only on adoption.

**Nothing is built on this before the spike.** It changes nothing in M0.5. The catalogue's S1 note ("search by
meaning that datatables-backend provides") changes only with the owner's decision on adoption, after the spike.

**The speed half of the spike (#75, 2026-12-24, 07:03 to 07:31 PST).** Measured on tsi's NCIt **26.11e** vectors,
not 26.09d (`docs/evidence/s1-tsi-speed-26.11e.json`). Against D5's 1 s at p95 a page, with the tables in memory:
**vector search passes with one client; hybrid search misses, so the speed half is not passed as a whole; with four
clients both miss.**

- **What was loaded.** tsi's artefacts of run 51432893487 hold 879,553 distinct texts. Built as tsi builds them,
  they are 213,992 records and 931,725 fields, each field with its vector (the 931,725 noted before the run is that
  field count). The build took 295 s and passed tsi's evaluation on its 12 questions. The vectors table is 3.8 GB.
- **Where.** PostgreSQL 18.7 with pgvector 1.0.0, in a scratch container on `oncospec-vm`, raised to 8 CPUs and
  24 GiB for the run and restored to 4 and 8 afterwards. Every table and index was prewarmed. Load (1 minute) 4.1 to
  8.6 throughout, on 16 cores, with macOS's indexing busy on one to two.
- **The figures** (ms, p95 over 240 pages a mode, 20 passes of 12 rows; each with the worst row's p95):

  | Setting, driver | Vector | Worst row | Hybrid | Worst row |
  |---|---|---|---|---|
  | defaults, pg8000 | 782 | 798 | **1,465** | 1,499 |
  | defaults, psycopg | 554 | 572 | **1,212** | 1,252 |
  | tuned, pg8000 | 657 | 672 | **1,300** | 1,310 |
  | tuned, psycopg | 417 | 424 | **1,075** | 1,105 |
  | tuned, pg8000, 4 clients | **2,254** | 2,861 | **3,223** | 3,701 |
  | tuned, psycopg, 4 clients | **1,262** | 1,309 | **2,036** | 2,164 |

  Tuned is `shared_buffers` 8 GB, `effective_cache_size` 16 GB, `work_mem` 64 MB, 4 parallel workers a query and no
  JIT. pg8000 is the driver this design names (psycopg is LGPL-3.0).
- **Hybrid's miss with one client is one query.** D5's `a` (the rows `search-subset-page-1` and `-page-2`, so two of
  the twelve rows) takes 1,304 and 1,310 ms on tuned pg8000. Every other hybrid row is at most 671 ms (446 on psycopg).
- **The miss with four clients is wider.** On pg8000 every row of both modes is above 1 s except the three filtered
  to Retired concepts (5,631 records). On psycopg three vector rows (up to 1,309 ms) and four hybrid rows (up to
  2,164 ms) are above it. D5 and D6 name no number of searches at once (D6's limits are "measured locally on one
  process"), and the pass rule was fixed before the run as one client on the tuned setting. The advisor ruled on
  2026-12-24 that the rule is not moved afterwards in either direction, so four clients do not count against it;
  this miss is a finding of its own. Before adoption, the adoption spike sets a rule for several searches at once.
  The number is the owner's; the advisor recommends four clients within 1 s at p95, measured again on tsi 1.1.
- **The time limit cancels as the design needs it, but it does not bound the page.** With a `statement_timeout` of
  20 ms every search is cancelled, and tsi raises `IndexStorageError` (its message names the driver's error:
  pg8000's `DatabaseError`, psycopg's `QueryCanceled`, "canceling statement due to statement timeout"). At 1,000 ms
  nothing is cancelled, yet the hybrid search for `a` returned after 1,313 ms (pg8000) and 1,100 ms (psycopg): the
  timeout bounds each statement on the server, and tsi ranks in Python afterwards. If tsi is adopted as it is, a
  bound on the page is still owed.
- **Why it is slow**, from `EXPLAIN (ANALYZE, BUFFERS)` and tsi's `postgres_scan.py`:
  1. tsi's scan sends the score of every field to Python (931,725 rows, about 13 MB a search) and ranks there. On
     the server the exact vector scan takes 141 ms at p50 (tuned, 4 workers, all in shared buffers); the client sees
     417 to 657 ms. Ranking on the server (`ORDER BY ... LIMIT`, with the minimum and maximum that hybrid's scaling
     needs) changes the query, not PostgreSQL format 1.
  2. Hybrid's word side for a common word: `a` is in 142,113 fields, and its BM25 runs a subplan for each of them,
     683 ms on the server (tuned). A set-based score changes the query; stored per-field weights would add to the
     format.
  3. For several clients, each search reads the whole vectors table; an approximate index would be another ranking,
     which tsi said 1.x may add and has not planned.
- **Which tsi.** The figures belong to tsi `e51d020`; the candidate is `ecd6523` (1.0.0rc1). Between the two, the
  search code is the same: `postgres_scan.py` is unchanged, and the changes in `src/` are the version, the build id's
  check moved to `decoding.read_build_id`, a comment in `postgres_store.py`, and SQLite's errors.
- **What D21 means now.** tsi stays the candidate for S1. Vector search passes for one client. Hybrid search, and
  search by several clients at once, wait for tsi's 1.1. The causes were passed to tsi-coordinator through
  executive-project-supervisor on 2026-12-24, and nothing was written to tsi from here. Not sending a one-letter query
  to hybrid search was declined by the advisor: the measured cause is how common the word is (142,113 fields), not
  its length, so a length rule would remove D5's row without fixing other common words, which were not measured. It
  is not built and is not counted as a pass. Embedding the query is not in any figure, since the artefacts hold no query vectors.
  D21's adoption spike on 26.09d, with quality, is still owed.
- **Not checked against a managed PostgreSQL** (open, not a finding): pgvector 1.0.0 on PostgreSQL 18,
  `pg_prewarm` and the tuned settings were run only in a local container. Whether a managed PostgreSQL offers them
  (D24) is not known.

**The owner's rule for adoption** (2026-12-24, shortly after 08:05 PST, given to executive-project-supervisor and
relayed through `oncospec-advisor`): "yes, four users within 1 second, measured on tsi 1.1 in oncospec-advisor -
however this is for a local install. once the features are complete we will build deployment for aws". So tsi is
adopted for S1 only if four searches at once stay within 1 s at p95 a page on a local install, measured on tsi 1.1.
The words do not name the mode; the supervisor and the advisor read them as vector and hybrid both, and that reading
is theirs, not the owner's. The AWS deployment the words name is D24's.

## D22 · Which NCIt relationships exclude and which build a hierarchy (owner, 2026-12-23)

Catalogue A6 marks each relationship kind as excluding or hierarchical. NCIt does not publish this classification,
so it is set by the owner here, keyed by stable code (#39). The owner chose on 2026-12-23 at about 17:20 PST.

- **Searched, with nothing found:**
  - Thesaurus.owl 26.09d: its property declarations carry no polarity, and there is no `owl:complementOf`,
    `NegativePropertyAssertion` or `propertyDisjointWith`.
  - The EVS file server's ReadMe and ThesaurusSemantics documents, EVS Explore's documentation and the literature.
  - CBIIT/nci-sip-mcp #1210 (CRh-EVS-14), which asks EVS to publish such a classification.
  - ontoprism's D75 (2026-08-17), which keys exclusion by code and lists R135 to R142 as candidates awaiting an
    expert's decision.
  - Not read: OntylogSemantics.pdf, KindDefinitions.doc and Tbox.vsd, and the papers' full text. EVS Explore's
    documentation page did not render; only search snippets of it were read.
  - The record of the search is on #39.
- **Excluding:**
  - R135 to R142, the eight `Disease_Excludes_*` roles. Each is defined (P97) as overriding a `Disease_Has_*` role.
  - R156 `Allele_Absent_From_Wild-type_Chromosomal_Location`, defined as negating an inherited role.
- **Hierarchical:**
  - the stated parents (`rdfs:subClassOf`);
  - the source-specific parent associations A10 `Has_CDRH_Parent`, A11 `Has_NICHD_Parent`, A15
    `Has_CTCAE_5_Parent`, A16 `Has_INC_Parent`, A53 `Has_PRO-CTCAE_Parent` and A54 `Has_Ped-PRO-CTCAE_Parent`, each
    defined as the hierarchy of one source's terms;
  - A3 `Role_Has_Parent`, the hierarchy between role concepts.
- **Three hierarchies, told apart.** The answer names which of them a hierarchical link belongs to:
  - the terminology's own (the stated parents);
  - a source's (A10, A11, A15, A16, A53, A54), with the source it names;
  - the role hierarchy (A3).
  A single flag for all three would let a consumer such as `expand_cohort` walk a CTCAE parent as if it were is-a.
  The owner's list is unchanged by this; #40 carries the field.
- **Every other role and association** is an ordinary relationship.
- **Read by code, never by label.** A label is never read to decide the mark. A release that lacks one of these codes
  or labels it differently is reported, and the list is not extended until the owner decides. The answer says the
  classification is this project's, set by D22.
- **As A6 serves it** (#40, 2026-12-25; the coordinator's form, by the plan the advisor approved):
  - The first entry is the terminology's own parents, `rdfs:subClassOf` with the type `parent`, so that hierarchy stands
    beside the others in one list. Then every role and association the release declares, used or not.
  - That entry covers both of A4's edges, `stated` and `defining`, and names them. This is the advisor's reading of
    D22 (2026-12-25; the owner may overrule it): a named class in a definition's intersection is a superclass by OWL's
    meaning, the same link written in another place of the file, and EVS serves both as parents. A second entry would
    tell a client of two hierarchies where there is one. 24,164 concepts of 26.09d have defining parents alone.
  - `unmatched` is the report the entry above asks for: a listed code the release does not declare, or labels
    otherwise. A code labelled otherwise keeps its mark, for the mark is read by code. 26.09d has none.
  - A5's `kind` is held to the same declarations: one the release does not declare is refused (400), no longer an
    empty list. A declared kind a concept does not use is still an empty list.
  - On 26.09d: 151 entries in 14,692 bytes. The build fails past 1,000 declared kinds, so the list is never cut.

## D23 · A4 states whether a concept is active, by one rule (advisor's ruling, 2026-12-23; the owner may overrule)

**Replaced on 1 January 2027 by D45:** `stage` stands in place of `active`.

D16 said: "`deprecated` is served as the file writes `owl:deprecated`, and whether a concept is active is the
reader's conclusion from it". This entry replaces the part after "and" for A4's lists. Catalogue A4 asks for an
active flag on each descendant (CRh-EVS-13, "Out of scope: guessing activity from names, treating active as
current"), and a reader walking a list should not need a read per concept for it. The advisor ruled on it with
#36's design, and the owner may overrule it; the owner has not decided it.

- **The rule:** every A4 item whose concept the state holds carries `active`. It is true exactly when the release
  does not mark the concept `owl:deprecated` true. It projects that one entry: no status and no name is read, and
  `deprecated` is still served beside it, so a reader can check one against the other.
- **No concept, no flag:** an item whose code the state holds no concept of (a parent the release names but does not
  declare) carries neither `active` nor `deprecated`. The flag is never true by default.
- **What it rests on, in 26.09d** (counted from the built state for #36's design; the evidence lists the 15):
  - 5,638 concepts are deprecated, and 5,623 of them have the status `Retired_Concept`.
  - 15 are deprecated without that status.
  - No concept has `Retired_Concept` without being deprecated.
- **A2 is unchanged.** A2's concept answer has no `active`; D16 stands there.

## D24 · The local install now; a deployment for AWS after the features (owner, 2026-12-24)

The owner's words (2026-12-24, shortly after 08:05 PST, given to executive-project-supervisor and relayed through
`oncospec-advisor`): "this is for a local install. once the features are complete we will build deployment for aws".
This narrows D2's "cloud second" to AWS.

- **A plan, not work now.** After the features are complete, a deployment for AWS is built, with its own targets for
  users, speed and cost. Local figures, such as D5's and D21's, are no promise for it. Nothing is built for AWS yet.
- **Named in every pull request from now on:** any decision that would be expensive to undo on AWS. That includes a
  tie to one machine, content read from local files at run time, and a PostgreSQL extension, version or setting that
  a managed service may not offer. Naming it is not refusing it; the decision is weighed with the cost known.
- **Open from before this entry:** D21's speed half used pgvector 1.0.0 on PostgreSQL 18, `pg_prewarm` and tuned
  memory settings, none checked against a managed PostgreSQL.
- **Condition before any public deployment:** the independent check of the cost row (D28).
- **What a front door takes over on AWS** (#85):
  - slow or very many connections and oversized headers;
  - malformed HTTP and oversized request lines, which it answers itself;
  - the client's address: uvicorn's proxy-header trust is turned on only for the front door's own address
    (`oncospec serve` runs with it off);
  - trace context on stored answers: a cache in front removes or rewrites `traceparent` on the answers it stores, so
    one caller's trace-id is not handed to the next (X13). Not `Vary: traceparent`, which would end caching, nor
    `no-cache="traceparent"`, which caches support unevenly.
- **Open, settings at connect (D40):** the service names `statement_timeout` and `default_transaction_read_only` when it
  connects. They stand above a stricter value of the reader's role, and a pooler between (PgBouncer) refuses settings it
  does not know.
- **Open, the collation (#40, from #90's review):** A4's and A5's text orders follow the database's collation.
  `oncospec_full` is created builtin `C.UTF-8`. The AWS database is created the same way, or the queries say
  `collate "C"`.
- **Open, A3's answer size (#46, from its review):** A3's largest answer in bytes (`largest` in `check_a3`'s report:
  the `maxItems` concepts with the largest full view) is held against the front door's response limit (6 MB on
  Lambda), so a later change of `maxItems` is checked against it.
- **Open, the build's memory:** a release whose closure stays just under `MAX_CLOSURE` builds at about twice the peak
  of 26.09d's (4.6 GB measured on 2026-12-25 against 2.4 GB). The AWS build runs on a machine sized to the bound, not
  to 26.09d.

## D25 · MedDRA-coded rows of caDSR's public export may be shown, served and committed (owner, 2026-12-24)

The owner's words were typed in oncospec-advisor's session on Thursday 24 December 2026 and relayed by the advisor.
- At about 11:15 PST, on whether the interface shows MedDRA-coded items from caDSR's public export: "the Medra coded
  items as long as they are in the caDSR or NCIt record can be public".
- Between about 11:15 and 11:20 PST, the advisor asked: "Should that rule [licensed content is never committed] also
  be lifted for MedDRA-coded rows that come from the public caDSR export?" The owner's words: "yes, that rule should
  be lifted for MedDRA-coded rows that come from the public caDSR export".

**What follows (the advisor's reading of the scope, accepted by the coordinator):**
- **Served and shown:** what a caDSR or NCIt record itself holds may be served and shown publicly, MedDRA-coded rows
  included. Nothing is added from MedDRA itself. This settles, for MedDRA, the licence proposal left open in D4
  ("serve such identifiers as the public file publishes them, with their source label, and serve nothing else of a
  licensed code system").
- **Committed:** AGENTS.md's hard rule now has one exception, for MedDRA-coded rows that come from caDSR's public
  export. MedDRA content from any other source, and ICD-O, stay under the rule.
- **Not done here:** fixtures are unchanged by this entry. The three MedDRA code elements that D13 names as kept out
  of the caDSR fixture (3292830@1, 4337066@1.1, 4337095@1.1) may now be fixtured. That is on the theme list (#51).

## D26 · Five rules for every project: attack before a release, cost at N and 4N, a refusal for an unclear limit (owner, 2026-12-24)

The owner's words, Thursday 24 December 2026 at about 11:55 PST, given to executive-project-supervisor and relayed by
it to the coordinator: "yes, make these five rules binding for all projects now". The rules as the supervisor had put
them to the owner:
1. Two fresh testers, with only the package and its docs, try to break every release before it goes out.
2. New features at most once a week, first as a release candidate that stands for 48 hours.
3. Permanent tests for the three patterns behind the faults so far: an unclear or badly combined limit shows too
   much; two data sources share one cache entry; a small request causes huge work. Every example in the docs is
   tested.
4. An unclear limit gives an error, never more rows.
5. (Concerns datatables-backend only.)

**The supervisor's reading for OncoSpec**, which has no release yet: rules 3 and 4 apply to every route from now on,
as the cost at N and 4N of each parameter a caller controls and a refusal instead of a guess. When a milestone closes,
two fresh attackers read only the contract and the running service, M1.1 first. One page says who can send what, what
must never happen and which test holds it; the AWS deployment (D24) adds to it. No table with a limit per user depends
on a datatables-backend before 2.8.2.

**What follows (the coordinator's and the advisor's reading):**
- **Rules 1 and 2** bind from OncoSpec's first release on. There is none yet. Until then the attackers of a milestone's
  close stand in for rule 1.
- **Every route's plan names each parameter a caller controls**, and for each its refusal and its cost at N and 4N.
  A pull request that builds or changes a route gives the measured cost and the tests that hold each refusal. Merged
  routes are not exempt: A1, A2 and A4's four lists get the same before M1.1's attackers start.
- **Cases settled in writing:**
  - A filter given with an empty value is refused, never read as no filter. The two request headers the contract
    says are never refused, `If-None-Match` and `traceparent`, are the exception: an empty one is read as absent, as
    RFC 9110 and W3C Trace Context have it (#84).
  - A `limit` or a batch size over its maximum is refused, never clamped.
  - A `maxDepth` beyond any depth is a clear limit and is honoured: every row served lies within it.
  - A filter of the right form that no row matches is a clear filter: an empty list with `total` 0.
  - A4's paths cost by the sum of the paths' lengths, and every page costs the whole list. The bound is the largest
    sum in the published release (C162272's 28,481 in 26.09d), which no caller can change.
- **The cache pattern** covers `current` against a pinned release: after an activation, the same path under `current`
  is never answered from the entry of the earlier state, by `ETag` or by `Cache-Control`. A test holds it.
- **The permanent tests count work, not time.** A timing test would be flaky (AGENTS.md). A test of "a small request
  causes huge work" holds the rows the store reads, or the rows a page returns, at N and 4N on a synthetic state. The
  measured times on the full release go into the pull request.
- **Every example in the docs is tested**: the README's commands, and any example the contract gains.

## D27 · The history file as read: its form, and the three other shapes 26.09d writes (advisor's rulings, 2026-12-24)

#48's design takes the release's own `subset_cumulative_history_<v>.zip` as the second input of an NCIt build. The
advisor ruled on the points below on #40 (PR 1). It is parsing within the content rules: nothing is invented or
mapped, so no word from the owner was needed.
- **The form:** one member, `subset_cumulative_history_<v>.txt`, read as a stream and never extracted, at most 64 MiB.
  Each line is `code||action|date|reference|`. The code is a concept code of at most 10 characters; the action is
  create, merge, split or retire (the subset file holds no `modify`). The date is `dd-Mon-yy`; the reference is
  `null` or a concept code.
- **Dates** are read with English month names and never through the process's locale. `yy` is 20yy. A date after the
  release's own `dc:date` (`<Month> <day>, <year>`) fails the build.
- **A row written again** (the same code, action, date and reference, however the reference is spaced) is one row,
  where it first stood. 26.09d's 242,552 lines hold 14,995 repeats, none of them spaced otherwise than the first.
- **Three other shapes**, 359 lines of 26.09d (counted by the coordinator; the advisor counts them in the review):
  - **344 split lines** write their reference with ASCII spaces around it (`| C61523|`). The reference is read
    without spaces before and after (0x20 only, and no other field), and what remains must be a code or `null`.
    `release.json`'s `history.referencesWithSpace` counts the rows: 171, the 344 lines without their repeats.
  - **10 retire lines** write a reference that is no concept code: `K22` (7) and `ROOT` (3). It is kept as written in
    `referenceText`, never in `reference`, and never mapped (ROOT is not read as none). Its form is
    `[A-Z][A-Z0-9]{0,9}` and not a code, on a retire only. `history.referencesNotCodes` lists the 10 codes. A route
    that serves the history says that `referenceText` names no concept.
  - **5 create lines** (4 distinct) are for a UUID, not a concept: lowercase 8-4-4-4-12 hex, `create`, reference
    `null`. They are no rows. `history.unreadLines` lists each distinct line as written, with its line numbers. At
    most 100 such lines may stand, each repeat counted; past that the build fails, so a file of a new form cannot
    pass as mostly unread and the record stays small. Their dates are read and checked as a row's.
- **Every other shape fails the build**, naming the line, and so does a file with no row at all, or one whose member
  is encrypted or compressed by a method the reader lacks. A later release whose file changes form must be read
  anew: it fails, and until the reader is changed it is built `--without-history` (README).
- **At most 100 rows for one code** (26.09d: 58, C71070, then 13), repeats not counted (2026-12-26, advisor agreeing). A
  release with more is not built, so A7 serves a code's whole history unpaged and never cuts it.
- **A release without the file** is built with `--without-history`. The manifest's `history` is
  `{absent: <the file's name>}`, and `history.jsonl` is empty. The CLI refuses a build that names neither option.

## D28 · M1.1 closes with the cost row of its check open (owner, 2026-12-25)

The owner's words, first-hand in the coordinator's session (2026-12-25, about 20:40 PST): "Name the cost row of #85 as
an open exception, close M1.1 without it, and make the independent check a condition before the first public deployment
(we will reevaluate this later - but for now there is no blocker)."

- **The exception:** row 1 (cost) of `docs/THREATS.md` has not been checked by independent testers. The two started on
  2026-12-25 were stopped by the safeguards of the model they ran on before they reported anything.
- **What holds the row meanwhile,** by the project's own hand and not as a substitute: the permanent tests that count
  rows at N and 4N (D26), the bounds the contract states, the builder's bounds on a release (`MAX_PATH_WORK` and
  `MAX_CLOSURE`, D13), and the timed checks of the largest cases.
- **The condition:** no public deployment, D24's AWS deployment included, before two independent testers have checked
  row 1 and no high or medium finding is open. The owner looks at this again later. Issue #107 holds the open check.
- **What it changes:** #85's gate ("two attackers for each row") for this row alone. Every other row stands as written.

## D29 · What a package can do is developed in the package, not here (owner, 2026-12-25)

The owner's words, typed to executive-project-supervisor in the evening of 2026-12-25 and relayed by it: "I do not want
redundant development. If we can develop a performant solution within oncospec then we can develop it within tsi and use
tsi in oncospec. No effort should be wasted on oncospec that does not include the use of the 4 packages. all
optimizations that should be made of package bound features should be done in the packages !" A few minutes earlier, on
tsi and the speed rule of D21: "TSI must be tweaked until it does".

The four packages are `sveltedt`, `sveltekg`, `datatables-backend` and `terminology-semantic-index` (tsi).

**What follows** (the supervisor's reading, with which the coordinator agrees; the owner may correct it):
- **D21's fallback is gone,** and with it D14's build side. OncoSpec builds no index for search by meaning. tsi's speed
  (four users within 1 s, D21) is the main goal of tsi 1.1, after its 1.0.0.
- **What stays OncoSpec's own:** reading the releases of NCIt and caDSR and serving their content by the contract
  (states, concepts, hierarchy, relationships, value sets). No package has that subject. What M1.1 and M1.3 have begun
  is finished.
- **M1.2 (search and completion) does not start as planned.** First comes a page without code: each thing M1.2 needs
  (match types, filters, completion, totals, order, speed) against what tsi's word search and `datatables-backend`'s
  filters and full text do today; what fits, what the package lacks, and what only OncoSpec can own, with the reason.
  What is missing and general becomes an issue in the package. The owner decides on that page.
- **The same page comes before every later milestone** that touches tables, graphs or search.
- **For that page to settle:** the `names` table and the store's queries for search and completion exist here since
  milestone 0.3 and passed D5's check, but no route serves them. They stay as they are, and nothing is added to them,
  until the owner has decided. (D30: decided on 2026-12-26.)

## D30 · Search by words and completion are built in tsi, and M1.2 waits for them (owner, 2026-12-26)

The owner's words, first-hand in the coordinator's session (2026-12-26, about 16:20 PST), on the comparison page that
D29 asked for: "Yes to all three recommendations on the M1.2 page. tsi first estimates the effort, and I decide again
before anything is built there."

**The three recommendations:**
1. **The missing parts go into tsi.** Search by words and by meaning then share one rule for words. This replaces
   D21's line that S1's lexical mode stays on the `names` table.
2. **M1.2 waits for them,** and M1.3, which needs no search, goes first. Serving our own store functions meanwhile was
   the alternative: their single letters and their bound on rows read (#41, #43) would then be optimized here, which
   D29 rules out, and matching could change under users later.
3. **Our store functions for search and completion stay unserved and unchanged,** as the yardstick for tsi, and are
   removed once tsi passes D5's check. Only the list by filter alone stays and gets a route.

**The condition:** tsi estimates the effort first, and the owner decides again before anything is built there. The
coordinator's reading: the estimate is asked for now, and issues for building these parts are filed in tsi only after
that second decision.

**What tsi 1.0.0rc3 lacks for M1.2,** by its public docs (nothing measured), and what is to be estimated:
1. match rules for a search by words: all words, phrase, exact only and word beginnings, each within one text;
2. completion: word beginnings in any order, for a short list;
3. a ranking by the strength of the match, beside the present one;
4. the matched text in each hit, not only its kind;
5. speed on PostgreSQL, with D5's limits (200 ms for completion, 1 s for search, at the 95th percentile) on a whole
   NCIt release;
6. later: a build for words only, which needs no model.

`datatables-backend` needs no change for M1.2, and `sveltedt` and `sveltekg` have no part in it, since M1.2 has no
page.

**What stays in OncoSpec:** the routes and their contract, the cursor, the bounds on a text and a page, the time
limit, which releases get a build, the records handed to tsi, the refusal of a filter value the release lacks, the
list by filter alone, and the check of tsi's answers (`scripts/reference_queries.py` and D5's query set).

## D31 · The first web pages: the concept page starts before search, for curators, on the owner's computer (owner, 2026-12-26)

The owner's words, first-hand in the coordinator's session (2026-12-26, about 21:30 PST), on the page that D29 asks for
before M4: "Yes to all three recommendations. Show me the estimate before any page is built."

**The three recommendations:**
1. **The concept page may start before M1.2.** On 2026-12-24 the owner had agreed to start once M1.1 and M1.2 are
   closed; since D30, M1.2 waits for tsi. Nothing in the first step needs search to be built. The pages are not released
   to others before a concept can be found by its name.
2. **They are first for people who curate or look up NCIt concepts.** Data modellers follow with the data element page.
   Developers get the API request behind each page.
3. **They run at first on the owner's computer only,** with two or three people trying them there. Others get them once
   search is there and two attackers and a fresh tester have been through them (D26).

**The condition:** the owner sees the estimate before any page is built. It is on the issues of milestone M4 (#112 to
#119): 30 to 49 agent hours for step 1, without the attack and the repairs before a release to others.

**The word to start.** Shown the estimate and asked for the top concepts, the owner answered the same evening, about
21:40 PST, first-hand in the same session: "Start step 1, and yes to the public list of top concepts. Show me the design
with the curators' tasks before you build the first page."
- Step 1 starts. No page is built before the owner has seen the design sheet with the tasks (#112).
- **The design is approved.** Shown the sheet (`docs/CONCEPT-PAGE.md`) and a static design with real data, the owner
  answered the same evening, about 22:30 PST: "Yes to the tasks and the design. Add a button that copies the code and the
  name." The pages are built to it.
- **The catalogue gains a public read of a terminology's top concepts,** `GET /terminology/{t}@{v}/top-concepts`, as
  OncoSpec's own addition: nci-sip-mcp's harmonization milestone has no such read (its 107 issues were searched on
  2026-12-26). It comes with #113.
- **A parent and a child carry the number of their children** (`childCount`), on A4's two lists and the top concepts: also
  OncoSpec's own addition, ruled additive by the advisor the same day (#113). It is the `total` of that concept's own
  children list. The semantic type is not added: it is one property among many, and A3 reads it in a batch. (Changed by D38.)
- **The top concepts are searched for once for each state** and their codes kept in the service's memory. Finding them
  reads every edge of the release; done for each request, eight at once exhausted PostgreSQL's shared memory (#113's
  review). For AWS (D24): each process does its own search, and nothing is stored outside it.

**What the owner had answered on 2026-12-24,** partly through the advisor, and what this milestone keeps:
- The order: the concept page as a thin slice, then the data element, then the data elements of a concept.
- The mockup of the concept page is approved. Approved with it: a table that lists relations, and five arrangements the
  user chooses by icon buttons with tooltips: side by side, graph above table, table above graph, table only, graph
  only.
- Left out of what fairdata's view has (D20): centrality, communities, weighting by similarity and free resizing. A
  divider between graph and table, which the page of 2026-12-26 lists, sets their two sizes.
- **The look of the graph, changed on 2026-12-28.** Asked through the executive project supervisor with pictures of real
  concepts, the owner said yes, about 14:52 PST: the concept in the middle, parents above, children in columns left and
  right, names only; code and number of children in a line for the chosen concept. The approved drawing had boxes with all
  three, and the children below. The supervisor's condition, which the owner accepted: a parent carries a mark of its own
  that the legend explains, wherever it stands.

**An instruction of 2026-12-24 that this changes.** On #85 the rows of `docs/THREATS.md` were to be attacked again before
M4's thin slice, with the page in front of it, by two attackers a row. The coordinator's and the advisor's reading: the
owner's yes to recommendation 3 moves this to the point before others get the pages. #119's one attacker is a first
look and no substitute.

**The pages use only the public API.** What a page needs and the contract lacks becomes a public read by the contract's
rules, never a private one.

**When the arrangement changes,** graph and table both stay in the page and are hidden by style, never removed, so what a
user has set in them survives; the page restores scroll places and focus (three advisors, 2026-12-24).

**Step 1** is a start page and the concept page with parents and children, as text, table and graph. **Step 2** adds
roles and outgoing associations, once SvelteKG can write a relation's name on its line and mark a line from outside.
A gap in a package is repaired in the package (D29).

## D32 · Later also the terminologies that NCIt maps to, licensed ones as an option (owner, 2026-12-27)

The owner's words, to the executive project supervisor, who relayed them (2026-12-27, about 09:44 PST): "I also want to
emphasize that oncospec should not just provide access to NCIt and caDSR but also other terminologies mapped in NCIt (as
much as we can without specific licence restricted terminologies - even thouse should be optionally included if a licence
is provided). This must not be in the next version but is important to get the architecture right."

**What it settles.** D20 left open which other terminologies come, and when: those mapped in NCIt, and later than the next
version. D20's rule stays: nothing in the store, the routes or the interface assumes a single terminology. No value of the
catalogue changes, and nothing is built for another terminology yet.

**The design note** is `docs/TERMINOLOGIES.md`: what NCIt 26.11e maps to, mappings as records of their own, a loader for each
terminology, licensed ones off by default and loaded by the adopter, and one search index for each content state.

**Three recommendations, all agreed.** The owner's words, to the executive project supervisor, who relayed them
(2026-12-27, about 13:15 PST): "agreed to the 3 recommendations for oncospec."
1. **What comes first:** the mappings that NCIt itself holds (A10), and then ICD-10-CM, if its licence proves to be
   free; otherwise the Gene Ontology (CC BY 4.0).
2. **The codes of others that NCIt itself publishes** (ICD-O-3, SNOMED CT, LOINC) may be served on the owner's computer.
   Before a public installation, the owner asks NCI EVS whether NCIt's licence covers them. This settles D4's open
   proposal on licensed codes for the owner's computer only. D25 is unchanged: MedDRA rows of a caDSR or NCIt record
   may be public. The rule on what is committed stays as it is (`AGENTS.md`).
   *The coordinator's reading, not the owner's words:* the same holds for the other codes in NCIt that need a licence
   or whose licence is unknown (identifiers of UMLS, ICD-10, ICD-9-CM, ICD-10-CM, KEGG, CAS, OMIM, UNII and the like),
   which the service on the owner's computer serves today with NCIt's whole records. The question to NCI EVS names them too.
3. **An installation with licensed content is closed as a whole** at first. Access for each terminology within one
   installation can come later.

**Two rules to hold before the first release** have an issue each: value lists and code order in the contract (#129), and one
search build for each content state (#130).

## D33 · The cloud deployment is fully automatic and runs in an AWS account of the owner (owner, 2026-12-28)

The owner's words, to the executive project supervisor, who relayed them (2026-12-28, evening PST): "the oncospec can be
fully automatic and it looks like that I will host it in a aws project of my own when we are ready".

**What it settles.** D24 left open where the deployment runs and how it is made: in an AWS account of the owner, by one
automatic procedure. Nothing is built for it now; it belongs to M6, after the features.

**What follows from it,** as the executive project supervisor put it:
- The tool is AWS CDK in Python, as for `nci-sip-mcp`, whose design comes first. OncoSpec takes over its pattern, without the
  mode for a network of somebody else.
- One person pays for it. So it is small and cheap by default, with an alarm on its budget, and one command removes it.
- D28's condition stays (#107): no public server before two independent testers have attacked it with small requests that
  cause huge work.

**Until then** no decision is made that a managed PostgreSQL could not carry: extensions, settings, files beside the
database. What we have today and what is to be looked at, none of it checked against a managed service yet:
- **What the service demands before it starts.** `db/reader.sql` withdraws functions of the system (large objects, advisory
  locks) from everybody in each database, and the service refuses a database where they are not withdrawn
  (`service/reads.py`). If the main user of a managed service does not own them, it may not withdraw them, and then the
  service does not start. This one stops everything, so it is looked at first.
- **What a superuser sets once** (`db/server.sql`, `db/reader-role.sql`): the same functions in `template1`, and the reader's
  `temp_file_limit`. A managed service gives no superuser. That limit is one of the bounds on the cost of a request, so it
  needs a way there, or a substitute. Its sum, 6 GB, is reckoned from 16 connections and the server's 8
  `max_worker_processes`; a managed service sets those by the size of the machine, so the sum is made anew.
- **The loader** is a superuser today. A load makes a schema and a function in SQL, copies from the client, analyzes and
  takes an advisory lock. That looks ordinary, but nobody has run it as a plain owner.
- **Versions.** PostgreSQL 18 (`compose.yaml` pins 18.7), and at least 17 for the builtin collation `C.UTF-8` (D24). Search
  (D21, D30) will bring pgvector, tried as 1.0.0, and was measured with `pg_prewarm` and memory settings of our own. A
  managed service decides which versions it offers, and when it moves them. The tables of D39 also need a server built with
  ICU (the collation `und-x-icu`), to compare values without regard to capitals.

## D34 · Search by name starts on tsi 1.0.0; no code here that a package would later hold (owner, 2026-12-29)

The owner's words, about 09:23 PST, to the executive project supervisor, who relayed them; the question was whether finding
a concept by its name may start now, simpler than D30 planned: "yes, OncoSpec should be based on the tsi package and not
write code that would later be replicated in the package - this is true for all 4 packages used by OncoSpec!"

**What it changes.** D30's wait is over. The search starts with what `terminology-semantic-index` (tsi) 1.0.0 has: concepts
with any of the words, best first. Match types, completion, the matched text, plurals and filters are asked of tsi and are
added when it has them, without changing what is there. Pinned exactly, `==1.0.0`.

**The rule for the four packages** (tsi, `sveltedt`, `sveltekg`, `datatables-backend`):
- What a package lacks is asked for there and built there.
- A stopgap here is a call of the package's own function in a few lines, and names the version that removes it.
- Our own store functions for search and completion are a yardstick for tests only, never a way for a product. They go once
  tsi's match types and completion pass D5's check.

**The index is a file beside PostgreSQL,** one for each content state (#130), of tsi's SQLite store. D13 stands for the
content. The index can move into PostgreSQL when tsi is fast there. An answer names the ranking that ordered it, in
which the package names its store, since the order depends on it; it names no file and no place.
- **The speed, tried by scripts that are not in this repository** (29 December, the owner's Mac under other load, all of
  26.09d, one process, four at once as threads, which is how the service asks): 95 of 100 longer questions took at most
  0.07 s alone and 0.27 s with four at once. The worst case is far slower, because the searches of one process take
  turns: 20 questions of very common words, 100 hits each, took 0.18 s in the middle alone, and 0.96 s in the middle and
  1.37 s at most with four at once (the advisor's figures, at a load of 60 to 70). In tsi's PostgreSQL store the longer
  questions took 1.69 s and 1.82 s on 28 December (another machine and release).
- **D21's rule, four at once within 1 s for 95 of 100, holds for usual searches and not for the dearest ones.** (Changed
  by D41: it holds for both.)
  `scripts/check_a8.py`, whose floors and limit were fixed before any run, on 26.09d at a load of 3 to 7
  (`docs/evidence/m2-a8-26.09d.json`, 2026-12-29, 23:20 to 23:23 PST):
  - **The concepts are found** as the floors ask, in all seven kinds of question, and every answer is right.
  - **Longer questions** (three words of a name): 95 of 100 took at most 38 ms alone and 111 ms with four at once.
  - **Very common words** (the 1 to 20 words that stand in the most names): 307 ms alone, and with four at once only 40
    of 100 came within 1 s (95 of 100 within 1.5 s; three were refused as busy). A run 13 minutes earlier had 64 of 100.
    **The check fails for this.**
  - **Who meets it:** four people at the same moment, each with a text of many such words. Tried apart, four times the
    same text at once: up to five of the commonest words took at most 0.66 s; from seven words on one of four was
    refused. "lung cancer", "breast carcinoma", "cell" and "gene fusion" at once took at most 0.14 s.
  - **Why:** the searches of one process take turns, so four wait for the sum of all.
  - **What helps:** several server processes (#178). With four, 95 to 100 of 100 came within 1 s in five of six rounds, and
    66 in one, where the system gave two or three connections to the same process (2026-12-30, 06:11 to 06:27 PST, a load
    of 7 to 14). One such search is made cheaper in the package, by D34's own rule. Until then the rule is not met for the
    commonest words, and no floor or limit was changed.
- **It is built of tsi's kind `sample`,** with a stand-in for a model, because tsi 1.0.0 builds no index for words alone. Its
  vectors are never searched. It ends with tsi's build for words alone, or with a real model for search by meaning.
- **It is derived, never a source:** from the state's own `names.jsonl`, and bound to the state's manifest.
- **Its SHA-256 lies beside it** and is compared when the service opens it. That finds a damaged or mixed-up file, not one
  that somebody changed on purpose together with its digest; against that stand the rights on the folder.
- **For AWS (D24):** the file is made in the deployment from the state's files (50 s of processor time, 154 MB) and lies where
  the service may only read. Nothing here would be dear to undo.

## D35 · A release's closed lists get a read route each (owner, 2026-12-24)

The question put to the owner (#49): "May the catalogue gain a read route that serves a release's closed lists (concept
status, semantic type), as A6 serves relationship kinds? It is an addition beyond nci-sip-mcp's catalogue." The owner's
answer, typed to the executive project supervisor, who relayed it (2026-12-24, about 11:25 PST): "yes to ... #49".

**What it settles.** Rule X7 asks that closed lists be published as data. The catalogue gains A16, one route for each list
beside A6, as OncoSpec's own addition: `GET /terminology/{t}@{v}/concept-statuses` and `.../semantic-types`.

**As built** (#49, 2026-12-29; the coordinator's form, by the plan the advisor approved):
- **Each list is the release's own,** the datatypes `Concept_Status-enum` and `Semantic_Type-enum`, whole, in the
  release's order, used or not. A release that declares no such list is answered without it: the member is absent, not
  empty, and none is made from what the concepts hold.
- **The types the list lacks stand apart** (`unlisted`). 26.09d lists 127 semantic types, and writes 5 others on 12
  entries: Carbohydrate, Lipid, Neuroreactive Substance or Biogenic Amine, Organophosphorus Compound and Steroid. They
  are found by comparing the two, each named once, in the order of their characters; the contract says so.
- **State format 4 and table layout 5.** The builder read the list of semantic types and dropped it. `release.json` now
  holds it (`semanticTypes`) and the types it lacks (`semanticTypesUnlisted`), so a request compares nothing. No table
  changes. A state of format 3 is refused by the loader, one of layout 4 by the service (501), so every NCIt state is
  built and loaded again, and its search index too. 26.09d built again differs from its format 3 state in those two members of `release.json` and
  in the manifest's format and checksum of that file, and in nothing else.
- **The builder refuses** a closed list that is declared twice, is stated otherwise than as one `owl:oneOf` whose values
  follow each other to the end, holds a value twice, holds more than a text, or has more
  than 1,000 values, and a release that writes more than 1,000 types its list lacks. So the lists are not paged, and an
  answer is never cut.
- **Checked on 26.09d** (`docs/evidence/m1.3-a16-26.09d.json`, 2026-12-29, 23:10 PST): `scripts/check_a16.py` reads the
  release file itself and finds both lists as served: 6 concept statuses, 127 semantic types and the 5 the list lacks.
  Each of five answers for a list came within 4.2 ms.

## D36 · A structured concept is an NCIt reference by its origin, whatever its `EVS_SOURCE` (advisor's ruling, 2026-12-29)

This corrects a bullet of D4. A concept of an object class, a property or a representation is a reference to NCIt when its
`ORIGIN` is NCI Thesaurus and its code is standalone, as a value meaning's token is. The bullet had asked for the
`EVS_SOURCE` `NCI_CONCEPT_CODE` as well. That test came with the first builder and went into D4 with #69 without a count.

**The count,** over the distinct object classes, properties and representations of the export of 1 July 2026, of concepts
with the origin NCI Thesaurus, a standalone code and another source:

| `EVS_SOURCE` | Uses | Codes |
| --- | --- | --- |
| `CTCAE_CODE` | 1,085 | 322 |
| `RADLEX_CODE` | 336 | 105 |
| `UMLS_CUI` | 1 | 1 |

All of these codes are in NCIt 26.09d. The export's name for them is NCIt's preferred name in every one but C41247, where
it is a synonym. So the export says itself that they come from NCIt, and its source field names something else (RadLex for
"Defense", C61556).

- **`EVS_SOURCE` is served as written.** An NCIt reference that names no source or another than `NCI_CONCEPT_CODE` has the
  limit `other-source`, which the build counts once for each distinct item's concept.
- **What it changes:** usage by concept (S4, and B6 to come) joins only uses marked `ncit`, so it missed the data elements that
  use these concepts. An export loaded before this is built and loaded again, into a new database; a state is not changed.
  Since 30 December 2026 the builder writes format 2 for this rule and the loader refuses format 1, which it had taken
  without a word.
- **What stays out** (D52 has since counted the codes labelled CTCAE in)**,** because the export does not say NCI Thesaurus: 49 uses whose code and name also agree with 26.09d
  (`UMLS_CUI` 18: C3099 15, C118701 2, C148560 1; no source 12, CTCAE 14, `VA_NDF` 3, `NCI_CONCEPT_CODE` without an origin 2), and the value
  meanings' codes labelled CTCAE.

## D37 · The rules of the registry routes; the NCIt release a reference is checked against (advisor's ruling, 2026-12-29)

- **Export.** Every registry route reads the caDSR export that is current and names it; with none current it is
  `unknown-state`, without `state`. No route names an export (B1
  is out), so there is no pinned address; a `Content-Location` names only the NCIt release chosen for a read.
- **`terminology=` replaces D3's "fixed release, not a moving alias".** Where an answer holds NCIt references, the
  release is the one the request names, else the one `current` names, resolved once for the request and always named
  in `checkedAgainst` and in `Content-Location`. A cursor carries it and is refused when it is gone. None current:
  `checkedAgainst` is absent, with the reason. An unknown release is `unknown-state`, a source that is no terminology
  `invalid-request`. The advisor's ruling until the owner settles pinning.
- **Which route takes the parameter:** B3 and B4, whose answers hold references. B2 does not (a data element's
  references are its concept's and its value domain's), and refuses it.
- **Addresses.** The build refuses an id or a version that no route could address. Text as the export writes it; `latest` and `current` are refused. Lists of versions are ordered by
  the decimal number a version is (2.31 before 2.4), then by its text: the export writes 3.02 and 6.02, and no version
  that ends in a zero after the dot, so it means decimals, not two counters.
- **One problem type** for an item the export lacks: `unknown-registry-item`.
- **Licence.** Neither the export nor its download page (https://cadsr.nci.nih.gov/ftp/caDSR_Downloads/CDE/XML/) nor
  the README there states a licence (read 2026-12-29, 15:22 PST). The answer says so (`stated: false`). It says
  nothing about the codes of others inside the rows (D25, D32).
- **No cross-origin access** (X14): the pages work only while the service itself serves them (M6).
- **Every field once:** each field of an export row is served by exactly one of B2's full view, B3 and B4, except the ids,
  versions and long names by which one item names another; the reader of #165 counts what they leave out.
- **The parts (B3).** A conceptual domain and a representation have no route in the catalogue, so each stands whole inside
  the part that names it; an object class and a property are named by id, version and long name. `valueCount` is this
  project's count. What uses a part is a list of 100 a page, in this project's order: by public id as a number, then by the
  decimal number the version is. Its cursor is bound to the kind, the item and the export. Table layout 4 of caDSR adds
  one index for each of the five lists: the longest (7,021 users) took 105 ms without and at most 13 ms with it.
  Each page counts and sorts all users of the part again, so its cost grows with their number; the export bounds it.
- **Lifetime** (replaced by D40). No registry answer is kept for a day, also when the request names the NCIt release: the export behind
  it is always the current one. All are kept 60 seconds and then revalidated. The tag is the hash of the body, and the
  body names the export and, where references are checked, the NCIt release, so the tag changes when either does. The
  same holds for the related list and its counts. Test with the first route that checks references (#162): after
  another NCIt release is activated, the old tag gets 200, not 304.
- **Size.** The build refuses a data element whose line is over 1,000,000 bytes (the largest of the 1 July export:
  160,820), so the full view, which is not paged, stays bounded (D26). It also refuses an export with more than 100
  versions of one data element (today: 6 at most), so the list of versions, which is not paged either, does too.
  And it refuses a value meaning, an object class, a property or a representation with more than 100 concepts (today: 22,
  11, 16 and 11 at most): each concept costs a look into the release, so a page of 100 values stays bounded.
- **The lists of contexts, statuses and classification schemes (B7, #164)** are the values the data elements carry,
  spelled as the export spells them, and each answer says that they are not caDSR's official lists. A count is of data
  elements by id and version, retired ones included; what carries none is told as `without`. Each list is counted once
  for each loaded export and kept in the service's memory, as the top concepts are (D31). One count takes about 0.1 to
  0.3 s and reads all 79,835 data elements, which no small request may ask for again and again (D26). The build refuses
  more than 1,000 values of a kind (today: 219 schemes at most), because the lists are not paged, and a context or
  status that is not text, or classifications that are not a list, because no count could take them.

## D38 · A concept's summary carries its semantic types (advisor's ruling, 2026-12-29)

`semanticTypes` (NCIt: P106) joins `name`, `status` and `deprecated` as a projection of A2's summary (#159), and with it
stands wherever a list or an answer names a concept by that summary (A3 to A5, A7 to A9, A17). This replaces D31's
sentence that the semantic type is not added. What changed since: both pages with a table show it in every row, so each
page of a list was followed by a second read of full concepts for one short field.
- **As the release has it:** its order, its spelling, and twice where it states one twice (the pages show each once; no
  concept of 26.09d does). Absent where it states none. The entries stay in the full view's `properties`.
- **A browser that kept a list of the day before** shows "none" for its concepts until that list is a day old: D17's
  lifetime, and one user today. It ends with D40 (every answer is asked for again); how long a shared cache may keep
  one is settled with #157.
- **One summary, not two:** a field that only some lists carry would have to be explained at each of them.
- **No query more:** every row's stored document is read already.
- **What it costs, on 26.09d:** the checks of A3, A4, A5, A9 and A17 compared every page again, now with the types as the
  release's file states them, and found no difference (`docs/evidence/m4-types-a3-26.09d.json` and its four neighbours,
  2026-12-29, 21:46 to 22:50 PST, at a load of 3 to 5). Against D5's 300 ms, 95 of 100 took at most 26 ms in a batch
  (A3), 33 ms in the slowest of A4's five lists (the paths), 27 ms for relationships (A5), 16 ms for a value set's members
  (A9) and 4 ms for the slower of the two pages of top concepts (A17). A summary grows by about 50 to 60 bytes: a batch of a hundred of the largest from 9.5 to
  14.4 kB. The concept page loads 2 kB less script, compressed, and asks once where it asked twice.

## D39 · Related data elements: compared by three components, told in words (owner, 2026-12-29)

**Decided.** The service answers which data elements are related to one, as a list and as counts (B14). No tracker request
asks for it; it is an addition of ours. It serves the question whether there is already an element like this one, and how
it differs.

**What the owner said** (2026-12-29, about 16:58 PST, in the coordinator's session, to pictures drawn from the whole export):
"pictures look fine for the CDE similarity by component associated concepts - approved". So the comparison by the concepts
of the components, and its display, are the owner's. The words, the half, the 1,000 and all below are the design of the
coordinator, read by the advisor.

- **Three components of equal rank:** object class, property and value domain. Each is told in one word of a closed list,
  never in one number that mixes them. The contract states each word (`ComponentWord`, `DomainWord`).
- **No distance in the hierarchy.** The neighbours of a property's concept in NCIt carry a median of 2,846 elements, so
  "two steps away" says nothing. Only narrower and broader count, at any depth; the fewer steps come first.
- **What is listed:** the registry's own ties (another version, the same data element concept, the same concepts divided
  differently); both object class and property related; the same concepts in one of them; or at least half of the
  meanings of both value domains shared, one of them on at most 1,000 elements that are not retired. Yes, No and Unknown
  stand on more, so they tie nothing. The list is symmetric for one release and one choice about retired elements. The half and the 1,000 are judgments that gave usable lists, not measured borders.
- **Two shares for value domains,** of meanings and of values written alike, because either alone misleads: codes 1 to 7
  against the same seven words share every meaning and no value; T0 to T4 of two cancers the reverse.
- **It is computed here,** so every answer says so in `own`, with the rule's version. A change of a word or of the rule is a
  new version.
- **What needs no NCIt release is derived by the loader** into tables of their own (caDSR table layout 5; no state file
  changes); the hierarchy is joined at the request from the release the answer names. No pair is reckoned in advance.
- **First measurement** on the whole export of 1 July 2026 with NCIt 26.09d, a busy machine: 1,000 elements and the 20 with
  the longest lists (up to 3,975), a page at most 117 ms, the counts at most 100 ms, a filtered page at most 130 ms,
  asked of PostgreSQL itself. The limit is 1 s.
- **Through HTTP on a quiet machine** (2026-12-29, 23:10 to 23:14 PST, 3,060 requests for a first page, among them the 20
  longest lists three times): 95 of 100 first pages took at most 46 ms with one client and 48 ms with four at once, a
  second page 53, the counts 41, a filtered page 42. The slowest answer of all 21,904 took 75 ms.
- **Size.** Every page and the counts work out the whole list anew, and nothing in the build bounds how long a list is. The
  longest of the export of 1 July 2026 has 3,975 elements (4835811@1), and with the retired ones 5,652 (3115786@1). The
  advisor asked the counts with the retired ones of all 79,835 elements, four at once: 67 ms at most.
- **The type of a free entry** is worked out here from the datatype's name; the contract states the rule. It is coarse: of
  this export's datatypes BOOLEAN, ISO21090PQv1.0 and "Numeric Alpha DVG" come out as text, ISO21090PQTIMEv1.0 as a date.
- **Not done:** curators have not yet said whether they read the words as they are meant.

**Appended 2026-12-30: the groups (#183).**
- `related-groups` sorts the related list of an element into groups for each component: object class and property by
  broader concept, narrower concept and the set of concepts beside the same primary one; value domains by domain. The
  list's `component=` filter opens one group. The words are the list's, so there is no new rule or version.
- A group counts elements of the related list only, and the numbers of each component add up to the list's total.
- **The owner's answers (#182),** given through the executive project supervisor on 2026-12-30, about 17:00 PST, to
  trial pictures from real data: yes to counting only the related data elements; yes to this read in the catalogue, as
  an addition of our own; and yes to the narrower concepts by use, the most used first, because only eight are
  shown. Broader concepts stay in the order of nearness.
- **What the page must therefore do (#173):** the word "related" stays visible beside the picture, so that a number is not
  read as the use in the whole registry; the read is marked as our own addition; and the concepts behind "and 53 more"
  can be reached from there. Each group is drawn as a box with its name
  and number inside (the owner, 30 December 2026, on the trial pictures). Our own choice: in a window under 1,100 px the
  groups are a list, since a line that runs behind other boxes looks as if it came from one of them.

## D40 · Every answer is asked for again (advisor's ruling, 2026-12-30)

This replaces D17's bullet on cache lifetimes and D37's on lifetime. Every answer with an `ETag` says
`Cache-Control: no-cache`: a browser may keep it, but asks the service before each use, and gets a 304 without a body
while nothing has changed. That holds for reads of a named release as for `current`, for the registry, the search, the
platform routes and the contract itself, and for 200, 304 and HEAD alike. Problems and POST answers stay `no-store`.

- **Why.** An address can come to answer something else while the browser still holds the old answer: after an
  activation (`current`, a minute), and after another build of one release was loaded (a day). D17 took a state's
  content for unchangeable, which it is; but a corrected build is loaded into a new database (D13) and served at the
  same address. D26 forbids an answer from the earlier state; its test compared tags only, not what a browser may use
  without asking.
- **Who met it:** whoever loaded a new build and looked at it in the same browser the same day. An answer stored before
  this change keeps its old lifetime, a day at most.
- **What it costs:** one short question for each stored answer. The service still works the answer out to compare its
  tag, so a 304 saves the transfer, not the work.
- **The pages:** their first document asks again too (`no-cache`, as before); their files carry a hash in their names and
  are kept for a year.
- **What the contract promises:** only that every answer is asked for again. How long a cache in front may keep one is
  decided with the cloud version (#157), where the way to the service is longer.
- **Late work.** The database ends a query itself shortly after the longest time limit, so that a query whose
  cancellation was lost ends too. `Retry-After` is a suggested wait and promises nothing about the work before it. A
  search that has begun runs to its end. (Changed by D41: it is ended at the time limit.)

## D41 · Searches run in processes of their own, four at once (advisor's ruling, 2026-12-30)

One server process, and beside it four processes that only search (`oncospec serve --search-processes`, 1 to 16). They
are Python's own process pool, started anew and not forked; each opens the index files, only reads them, and holds no
connection of the store. This replaces the threads of #42, which shared one processor and searched three at once.

- **Why.** The owner's goal is four people who search at the same moment, answered within a second, 95 of 100 times
  (2026-12-24, D21). For texts of very common words it was missed: a search takes a processor for itself.
- **What was measured** on NCIt 26.09d, 2026-12-30, 18:11 to 18:29 PST, a backup running, otherwise quiet; each design
  twice in turn. 95 of 100 answers came within:

  | | Threads, as before | Four server processes | Four search processes |
  | --- | --- | --- | --- |
  | very common words, one at a time | 312 ms | 310 ms | 312 ms |
  | four at once, twelve rounds | 1,284 ms; 60 to 64 of 100 within 1 s | 315 to 916 ms, all within 1 s | 321 to 333 ms, all within 1 s |
  | eight at once | 1,363 ms; over half refused | 936 ms | 599 ms |
  | usual searches, four at once | 181 ms | 62 ms | 62 ms |
  | memory afterwards | 144 MB | 537 MB | 477 MB |
  | ready after a start | 0.6 s | 0.7 s | 1.7 s |

- **The finished service,** over HTTP on the whole release the same evening, 21:30 PST, with a backup running: 95 of 100
  answers for very common words within 298 ms alone, 313 ms with four at once and 580 ms with eight at once, 100 of 100
  within a second each time; with sixteen at once 73 of 100 were answered, within 0.81 s, and 27 were refused after half
  a second. Usual searches, four at once: 61 ms. Memory afterwards: about 520 MB.
- **The check of the search passes** for the first time (`scripts/check_a8.py`, floors and limit as fixed before any run;
  `docs/evidence/m2-a8-processes-26.09d.json`, 22:00 PST): every answer right, and within a second 1,000 of 1,000 longer
  questions and 100 of 100 texts of very common words with four at once (95 of 100 within 311 ms). Before, 40 of 100
  were (D21's rule, `docs/evidence/m2-a8-26.09d.json`).
- **Why not uvicorn's `--workers 4`,** which is one setting, no code of ours, and kept the goal as well. The advisor
  gave two reasons. The limit on searches at once would stand in each server: either each allows several, and up to four
  times as many run as were meant to; or each allows one, and two searches that the system happens to give to one server
  are refused while another is idle. A protection that depends on chance is none (D26). And the margin: 916 ms on this
  computer is 8 % below the goal, 333 ms is a third of it.
- **One limit.** As many searches run as there are processes. A further one waits for a place until a quarter of A8's
  limit has passed since its request began, and is refused then.
- **A search that nobody waits for any more** keeps its place until its process is done with it. At A8's limit a timer
  ends it there. Python acts on it between two of its own steps, so a search that waits inside SQLite ends with that
  wait. That needs somebody who locks the index file, in a folder the service may only read.
  A process that is still not done ten seconds after that limit hangs. The service then ends its processes and starts
  new ones, so that no place is lost for good; searches that run in the others at that moment are 503 too.
- **A process that ends by itself** (killed, out of memory) ends the pool; that is how Python's pool works. The searches
  that ran are 503 `search-unavailable`, the log says it once, and new processes start, which takes about 1.5 s. Where
  the system can start none, searches stay 503 with the reason in the log, and each further one tries again.
  Python's pool watches a new process only from its next task on; on Linux the death of the process started last was
  therefore noticed only after a minute. One empty task after the start repairs it (seen on Linux with Python 3.14.11).
- **No process stays behind:** a clean end kills them, since they only read; and each watches the service and ends when it
  is gone, also after `kill -9`.
- **After an outside reader** (31 December 2026) found six gaps, each shown by a test first: a process that hangs at the
  start ends the start after a minute, where it blocked the start and the stop; a start that is called off ends what it
  had begun, and closes the store; a system without a free thread is treated like one without a free process, where
  searches had failed with 500 until a restart; a search gets a point in time as its limit, so one that its process
  takes late does not begin with a full allowance; a process that starts later refuses an index file of another build than
  the service checked, whose hits it had served under the old cursors; and a process that hangs with a search is
  replaced, where the search had kept its place for ever.
  The point in time relies on one steady clock for all processes of a computer. Linux and macOS have it, though Python
  does not promise it, and asyncio's own loop uses it; another loop (uvloop) would have to be checked first (#157).
- **The price:** about 380 MB more memory, a start one second longer, and about 175 lines of our own.
- **Coverage** leaves out the five functions that run in a search process: it is killed at its end and writes no figures.
  Measured once with processes that are asked to end instead, the tests reach 98 % of the file (31 December 2026).
- **Why it stands here and not in the search package (D29).** The package answers one search; how many run at once and
  in which processes is the service's choice. The owner tied "four at once within one second" to the package's 1.1 on
  2026-12-24. For the search by words over OncoSpec's own index the goal is met hereby. For the search by meaning and
  the combined one on PostgreSQL it is still wanted there: in the trial of 2026-12-30 the combined search answered 80 to
  96 of 100 usual questions within a second for four users.

## D42 · The caDSR read routes are checked and M2.1 closes (31 December 2026)

M2.1 serves the published caDSR export: data elements and their parts, values and uses (B2 to B4), the lists of contexts,
statuses and schemes (B7), and related data elements (B14). Its rules are D36, D37 and D39.

- **Against the export.** `scripts/compare_registry_routes.py`, a reader of its own that shares no code with the service,
  compared 520 data elements (500 drawn by a fixed rule, and special cases) and everything that belongs to them: 96,791
  comparisons, no difference, and every one of the 137 fields the export uses is served
  (`docs/evidence/m2.1-registry-routes-2026-07-01.json`).
- **Time.** On the owner's Mac, 30 December 2026, 18:41 to 18:45 PST, a backup running, otherwise quiet: 95 of 100 answers
  within 9 ms for a data element, its parts and its values, 47 ms for the list of related elements and 36 ms for their
  counts, with one client and with four at once. The slowest was a list's first request, 206 ms; it is counted once.
  The groups of related elements came after that run; they were timed on four elements only, with the longest lists among
  them: 95 of 100 answers within 56 ms or less (#187).
- **Fresh testers.** Two, who had only the contract, the threat page and a running service, each with rows of its own:
  forged values, refusals, logs and other origins; caches, changing states and content. So each row had one tester, not
  the two of D26 (the supervisor for the owner, 31 December 2026, for the budget).
  They found no wrong content, no leak and no failure. What they did find is repaired in the contract's words (when the
  list of related elements is symmetric, which words are equally close, how a code is written) and in the sentence for
  a walk that began without an NCIt release, or stands as a gap on the threat page.
- **Not checked:** cost by somebody independent (D28, #107).

## D43 · Search gets two switches: by meaning, and nearby concepts of the hierarchy (owner, 2026-12-31)

The owner's words, 31 December 2026, about 14:45 PST, to the executive project supervisor, who relayed them, on whether
the search by words and meaning together (S1, `hybrid`) moves from "later" into the first version: "it should be in the
first version ... we should have an option for the user to select semantic search on and off, and we should also enable
graph expansion with the option to toggle it on or off". Both can be combined. To the proposal below: "proceed as proposed".

- **Two independent switches** on the page of a search, kept in its address, so a link gives the same page. Each of
  the four combinations answers within one second for four people at once.
- **By meaning** is on where it is installed. Off, the search is by words as before (A8). Its route is S1 with
  `mode=hybrid`, built after this; until then `mode=lexical` is not built there either and A8 is the search by words. That
  is an order of building (the advisor's ruling, the same day), not a change of scope.
- **Nearby concepts** is off at first, since it shows what nobody asked for in words. It takes one step in the
  hierarchy from the best results: parents, children and siblings. They stand in a section of their own, never in
  the ranking. Each result, and each nearby concept, says how it was found.
- **Other relations** (roles, associations) are a question for later.
- **A read of its own, A18,** and not a parameter of the searches (the advisor's ruling, the same day): A8 searches in
  processes that hold no connection of the store (D41), which this read needs; and where it fails or is slow, the
  results still come. It takes one to three codes and gives at most 10 concepts for each group, with the group's total.
  Leaving out a nearby concept that is among the results shown is the page's part.
- **The idea is old:** a thesaurus that widens a search by broader and narrower terms has long been used in searching the
  medical literature. What differs here is that the widened part never mixes with what the text itself found.

## D44 · The search by words and by meaning: how it is built, and what it needs (coordinator, advisor agreeing, 2026-12-31)

The owner decided that it belongs into the first version (D43). This entry says how.

- **One ranking** by `terminology-semantic-index` over PostgreSQL with pgvector: every vector is compared, none is left
  out for speed, so the same question on the same index gives the same pages. Names and definitions are searched; A8
  stays with names.
- **No number of matches.** Every concept is more or less near to every text. The answer offers the best 100 and says so.
- **The answer says** how each concept was found, by which of its texts, and by which model and revision. No score is
  shown: a number would look like a probability. It is no mapping, and no approval by a curator.
- **The model** is SapBERT, trained on the names of biomedical concepts, run by ONNX Runtime on the processor instead of
  PyTorch: 130 MB of libraries instead of about 720 MB, 6.6 ms for a question instead of 9.9 ms. Its converted file is
  another publisher's (Apache-2.0, as the original), so it is taken by commit and SHA-256 and was compared
  (`scripts/compare_model.py`, 2,000 texts of 26.09d): no number of a vector differs by more than 0.0000013, and for
  each of 200 texts the 20 nearest are the same, in the same order. In a whole release 198 of 208 questions found the
  same 20 concepts in the same order; in the other ten, concepts with practically equal scores change places. The
  smaller file with 8-bit numbers ranks differently and is not used. ONNX Runtime 1.32 reports its use to Microsoft by
  default; here that is switched off before it is loaded, and a test holds it.
- **A schema for each loaded release,** since the package serves one index from each schema and several releases are
  served at once. An index holds the checksum of its state and the model's revision. A release whose index does not fit,
  or was never finished, is served by words alone, with a line in the log: an exchange of the model must not stop
  everything else. A damaged index, or one that cannot be read, keeps the service from starting.
  To the package each of our indexes is a sample, which needs no admission, so its own gate for production is never
  used: in its place stand `scripts/check_s1.py` and `scripts/check_s1_meaning.py` with their floors, on a whole release.
- **Model and texts can be exchanged** (the owner, 31 December: it may have to match what caDSR uses). The model and how
  it is used are one block of settings (`oncospec.model`), and which texts of a concept are compared, and how they are
  cut, is one rule with a name and a version (`RECIPE` in `oncospec.meaning`). An index records both and is not served
  with others, so another model or rule is another index, never a mix; the answer names both. A change costs the whole
  index again, a new look at the quality of the answers, and memory that grows with the numbers of a vector. Still
  fixed: one service runs one model and one rule for all its releases; the code runs models with BERT's inputs and takes
  the mean of the tokens; and the contract lists four kinds of matched text. For wider vectors the known remedy is
  pgvector's type of half precision, not tried here.
- **Not in this version:** the filters `property` and `valueSet` (refused by name; status and value sets are in the
  index already), `semantic` alone, data elements, and access from other origins (D19's list stays as the owner set it).
  (Note of 1 January 2027: since D45 the search by meaning has the filters `property` and `valueSet`.)
- **How fast** (1 January 2027, the owner's Mac, NCIt 26.09d, 2 GB of `shared_buffers`, the package's version 1.1.0).
  **The owner's goal** (31 December 2026) is this: four people with pauses between their searches, on a computer that is
  not otherwise busy, get an ordinary question answered within one second. An ordinary question has up to 7 words; for
  the first version a longer one may take 1.5 seconds, each for 95 of 100 (the owner, 1 January 2027). The line was
  measured: of definitions of 6 and 7 words 100 of 100 were answered within one second, of those of 8 to 13 words 83.
  `scripts/check_s1.py` demands both limits for four people who pause 3 to 10 seconds and ask short and long questions
  mixed, each sort judged by itself, and passes (`docs/evidence/s1-26.09d.json`): three words of a name 100 of 100
  within one second, the slowest 0.52 s; definitions of 6 and 7 words 99 of 100, the slowest 1.04 s; definitions of 8 to
  19 words 100 of 100 within 1.5 s, the slowest 1.37 s; those of 20 to 40 words 100 of 100, the middle one 1.10 s, the
  slowest 1.48 s. A backup ran during a part of it; the load of 5 to 7 on 16 cores that the report names is probably for
  the most part the check's own earlier questions (it began at 3). The margin is small, so the check can fail on a busy
  computer. Without pauses, all of 1,000 questions of three words asked in turn and 943 of 1,000 asked four at once (984
  in the run before) took at most one second; with seven test programs beside it, 127 and 108 of 200 did. 40 very common
  words take nearly the limit of 2 s. Such words cost time in a short question too, one person asking alone: "cancer"
  0.37 s, "gene of the cell" 0.85 s, the 12 words that stand in the most names, joined, 1.02 s, 20 of them 1.33 s. The
  small words cost that ("of", "the", "a", "in", "and" stand in very many texts): the same sentence of 28 words takes
  1.15 s with them and 0.39 s without. The repair belongs into the package (#201).
- **How well it finds** (`scripts/check_s1.py`, 1,345 questions on 26.09d; among the first ten, by words alone and by
  words and meaning): a name or a short form 100 and 100 of 100; a name in the plural 84 and 99; a name with one word
  misspelled 50 and 59; the last word only begun 53 and 55; three words of a name in any order 79 and 71. So one kind is
  found less often, and the switch back to words alone is for it. Synonyms that share no word with any text of their
  concept (`scripts/check_s1_meaning.py`, 200 of them among 30,400 concepts) stand among the first ten in 33 of 100
  cases, in a second sample of 200 that nothing was set by in 39.5, and by words alone never. Words weigh 0.3 and
  meaning 0.7, as the package has it: with equal weights the three words rise by 8 points, and those synonyms fall from
  33 to 14. The reports are `docs/evidence/s1-26.09d.json`, `s1-meaning-trial-26.09d.json` and
  `s1-meaning-check-26.09d.json`.
- **What it needs:** the sizes of memory were compared without our service, with pages of 10 and without that text, so
  only the order counts: 99.4 of 100 within one second with 2 GB, 97.7 with 1 GB, and with 1 GB only 90.7 of the longer
  questions. So 2 GB is the smallest that is supported, beside what the machine keeps of the vectors (3.6 GB) in memory,
  and the service itself. Four searches at once keep twelve processes busy: about 8 cores and 16 GB for four people.
- **After a restart of the database** the service counts every row of the index before it starts, which also brings the
  vectors into memory: ready after 6 s with an emptied disk cache, and the first search took 0.5 s. That count has a
  limit of its own, two minutes. (Note of 1 January 2027: only a start of the service does this. After a restart of the
  database alone, restart the service too.)
- **On the disk** the index of 26.09d takes 4.5 GB, and making it took 39 to 53 minutes.
- **Shared memory of the container:** at the usual 64 MB the server refuses helpers when dozens of searches run at once;
  the package then asks again without them, and none of 1,219 searches failed. 256 MB held 90 at once.
- **For the cloud (D33)** this is the part to choose the machine for: many cores and the vectors in memory at the same
  time. A managed PostgreSQL chooses its version of pgvector and has no such setting for shared memory. The index can be
  made again elsewhere in under an hour; the contract, which names the model only as a value, stays.

## D45 · Every concept has a stage, and a search can leave the later ones out (owner, 2027-01-01)

The owner's words, 1 January 2027, to the executive project supervisor, who relayed them: "both obsolete and deprecated
concepts should be recognizable by the user (filter). In my understanding the sequence is likely: active -> deprecated ->
obsolete -> retired. anything below active should not be used for new applications", and "so we should be able to
progressively hide/exclude them". The names and the form of the contract are the advisor's ruling of the same day.

- **The stage** is the furthest that a concept has reached: `retired`, where the release marks it `owl:deprecated` or gives
  it the status `Retired_Concept`; else `obsolete` (`Obsolete_Concept`); else `deprecated` (`Deprecated_Concept`); else
  `active`. In 26.09d these are 5,638, 3,180, 0 and 204,706 of 213,524 concepts. One function decides it, for the
  answers and for the indexes of the searches.
- **The order is NCIt's own.** Its concepts C43634 to C43637 describe the statuses: a deprecated concept "is being phased
  out, but is still used", an obsolete one "should not be used except as encountered in mappings and old data", a
  provisional one asks for "caution in its use", and a header "is not intended for coding". Headers, provisional and
  pending concepts are active by this rule and keep their own status beside it.
- **Two things are called deprecated.** The mark `owl:deprecated` stands on the retired concepts of 26.09d and on the 15
  folders under which NCIt files them (C83479 "Retired Concept 2003" and its like), which have no status. The status
  `Deprecated_Concept` means being phased out; no concept of 26.09d has it.
- **It is this project's reading,** an exception to serving only what the source holds: 96 of 100 concepts have no status,
  and the answer says `active` for them. `status` stays what the release gives, absent where it gives none.
- **The member `active` is gone,** which D23 had defined as "not marked `owl:deprecated`". It was true for obsolete
  concepts and would contradict the stage. This breaks the contract; no version was released. The check of a data
  element's codes against a release (`ReferenceCheck`) names the stage as well, where it said `active` for an obsolete
  one. Its member is `stage` now and not `status`, which means the release's own words everywhere else.
- **The filters of a search** (#203): `stage`, which may be repeated and is an addition to the catalogue's form; `status`,
  one of the release's own words; `property`, a code alone or with an exact value of at most 200 characters, since longer
  ones are not in the index; `valueSet`. They narrow before the order is made. What the release does not have is refused;
  a stage or a value that no concept has is an empty answer.
  Both searches have them, by words and by meaning. By meaning, the answer offers the nearest 100 of the concepts that
  pass, and not those of the nearest 100 that happen to pass.

## D46 · Every parent is in reach on a concept's page (owner, 2027-01-01)

The owner's words on the first trial of the pages, 1 January 2027: "the parent should ALWAYS be accessible - at the very
least in the hierarchy display but likely in the other panes as well", and "In other words I should not need to go to the
history to go back up the tree." They came by way of the executive project supervisor.

- **Under the name** of a concept stand links to all its parents, and the same at the top of a part of the page that
  fills the window. A concept without a parent says so and leads to the list of the top concepts.
- **The hierarchy** shows at first as many paths as the concept has parents, and at least three, with a link to the list
  of the top concepts above them. Before, 14,402 of the 29,718 concepts of 26.09d with several parents had one in none of
  the three paths shown.
- **The order of the paths** (A4, `PathList`) is new: the first path through each direct parent, by the parents' code
  numbers, then all others as before, step by step by code number. It replaces the order of #37. The page could not do it
  alone: for 899 concepts the first 100 paths do not reach every parent. The order is this project's own, not the
  source's (the advisor's ruling). On 26.09d the 21 pages of the concept with the most paths (2,061) take at most 79 ms
  each, 42 ms before (`m4-paths-a4-26.09d.json`; D5 allows 300).
- **The page reads all parents before it shows,** and as many paths. No concept of 26.09d has more than 40 parents, so
  this is no request more than before; each further hundred would be two more.
- **A cursor** holds the number of paths served and is bound to the release. One given out before this change goes on in
  the new order and can skip a path or repeat one. No version was released, so nothing is done about it.

## D47 · A reader walks from NCIt to the registry and back by links alone (owner, 2027-01-01)

The owner's words, 1 January 2027, by way of the executive project supervisor: "the seamless traversal from NCIt to caDSR
and back or even from an NCIt mapped terminology to NCIt and or to caDSR and back is one of the key Oncospec features."

- **The principle** holds for every page and every read from now on. The test of it: a reader goes from a mapped code to
  its concept, to a data element that uses the concept, to another concept of that element, and to a mapped code of that
  one. Each step is a link on the page. The reader never needs Back and never types a code again. D46 is the same rule
  inside NCIt's hierarchy.
- **The bridge (milestone M3.1) therefore comes before more comfort on single pages.**
- **A data element's record leaves no concept out** (the owner, the same day: "for a CDE record we always have to show all
  associated concept and cannot hide anything but we can highlight the retired, obsolete, deprecated concepts"). Every
  concept of its object class, property, representation and value meanings stands there in the source's order, also a code
  that the release does not hold. What a reader shows or hides by stage (D45) are the rows of a result list, never the
  content of a record, in the API and in an export as on a page (#205).
- **Mapped codes: first those in the NCIt release itself** (`Maps_To`, P375), and of these GDC and ICD-O-3 in version 3.2
  (the owner: "MedDRA will have to wait - ICD-O-3 is fine (should be 3.2)"). A mapped code that is searched for leads to
  its concepts. The entry's own relation and term type belong to the answer: "Related To" is not "the same".
- **What version 3.2 alone leaves out:** the release holds 1,882 entries of ICD-O-3 3.2 and 1,812 of 3.1. Of the 1,759
  concepts with an entry, 77 have one of 3.1 only, and 57 codes of 3.1 stand in no entry of 3.2. The pages and answers say
  that the release also holds entries of 3.1 which are not used.
- **MedDRA's entries are not shown** among the mapped codes until the owner decides otherwise; a page may say that the
  release holds further mappings.
- **The licence of ICD-O-3 is open.** No list of it is in the repository, in a test or in a public picture, and tests use
  invented codes. The question goes to the owner once more before any public installation.

## D48 · The start page is the concept tree, and a concept's page has four panes (owner, 2027-01-01)

The owner approved a picture of both on 1 January 2027, by way of the executive project supervisor ("pictures for oncospec
are great"). Built with #206: the tree first, by the owner's wish, and the panes after the stage buttons.

- **The tree takes the place of the 19 cards**, and "Retired Concept" stands apart below it.
- **Each of the four inner edges has a grip.** The upper and the lower pair divide on their own, and the line between
  above and below moves as one: with two heights the panes would overlap or leave gaps. At the start 40 % of the height is
  above the line, so that the table and the graph have more room; "Reset the panes" brings that back.
- **The five arrangement buttons of D31 go.** A pane fills the window by the button in its corner. Links with an old
  arrangement still work: they open the four panes, also where they asked for the table or the graph alone, and `view`
  leaves the address.

## D49 · A fault in a single record is shown at that record (owner, 2027-01-01)

The owner's rule for all their projects, 1 January 2027, by way of the executive project supervisor: "a fault in a single
record is shown at that record; it never turns a whole answer, page or list into an error". In OncoSpec such a fault is
mostly a code that something names and the release holds no concept of. The code then stands at its place alone, without
a name, a stage or a number of children, and everything beside it is as usual.

| Place | The test that holds it |
| --- | --- |
| Search by words, search by meaning | `test_a_found_concept_that_the_release_lacks_stands_with_its_code_alone_among_the_others` in `test_service_search.py` and `test_index_meaning.py` |
| Parents and children | `test_each_parent_and_child_states_how_many_children_its_own_list_has` |
| Ancestors and descendants | `test_following_next_walks_the_reached_concepts_by_depth_keeping_max_depth` |
| Paths | `test_a_page_of_paths_lists_the_code_lists_and_each_concept_on_them_once` |
| Nearby concepts | `test_a_parent_code_without_a_concept_is_listed_with_its_code_alone` |
| Relations | `test_the_other_concept_says_its_stage_and_only_its_code_where_there_is_none` |
| Members of a value set | `test_a_deprecated_member_is_retired_and_a_member_without_a_concept_is_its_code_alone` |
| History, replacements | `test_a_codes_rows_are_served_once_each_in_the_files_order_with_their_references_as_the_release_holds_them`, `test_every_key_has_one_result_at_its_position_with_the_members_of_its_outcome` |

- **Until now both searches answered 500** for a whole page where one hit was missing in the release. This can only
  follow a fault in the index, so the log names the code and says to make the index again.
- **A build may still refuse.** A concept status that the contract does not know stops the build of a release, and the
  message names the release and the status.
- **Not checked yet:** the lists and pages of data elements. This is part of #205.

## D50 · The walk as in the picture, and which terminologies take part in the first version (owner, 2027-01-01)

The owner approved a picture of the whole walk of D47, 1 January 2027, by way of the executive project supervisor: "yes
let OncoSpec build the walk as in the picture". The plan is on the issues of milestone M3.1.

- **A concept that is no longer for new use is set apart** in the record of a data element: its stage as a word, an
  outline and a tint, and the concept that took its place as a link. The other way in the picture, a tag beside the
  name, is not used. A replacement in turn names what it took the place of.
- **The check of a reference names the concept** (`ReferenceCheck.name`), since a value's meaning holds codes alone, and
  since the registry can use another name than the release does: caDSR calls C15368 "Therapy" and NCIt "Treatment".
- **MedDRA:** "wrt to medra waits, we can show the cde associated values just not the entire terminology". So a value that
  caDSR's export codes in MedDRA is shown like any other, with its code and the word MedDRA (D25); in the export of 1
  July 2026 that concerns 8 data elements. There is no tree, no list and no search of MedDRA, and none of its files.
- **The first version has the mappings that NCIt itself carries** to GDC and to ICD-O-3 in version 3.2, and a search by a
  mapped code. The picture shows both, and the owner had named the terminologies the same day ("MedDRA will have to wait -
  ICD-O-3 is fine (should be 3.2)"). So A10 moves from `later` to `in` for the maps carried in the NCIt release (D32, point 1; D47). All
  mappings have one table form.
- **ICD-O-3.2 and ICD-O-4 as terminologies of their own come after the first version.** At about 15:20 PST the owner
  wished that "icd-o-4 could also be part of the first oncospec release but only if it is relatively small additional
  effort". Shown the estimate with the recommendation to begin with the mappings alone, they answered at about 15:35:
  "okay, but we later want the feature to brows any terminology and then go to NCIt and or caDSR via the NCIt mappings".
  That their files are used only once the publisher's terms are read, and only from the publisher, is this project's own
  reading of its rule on published and licensed content.
- **After the first version a reader can browse any terminology** and go on from there, by the same words. The common form of the terminologies has
  to allow this from the start: the page of a code, its place in a tree or a list, and a mapping work without anything
  that only NCIt has.

## D51 · The mappings that NCIt carries, as they are stored and served (coordinator, advisor agreeing, 2027-01-01)

A10 is built for the maps inside the NCIt release (D50). These are the choices made while building it. The release file
and the built state do not change; the database's table layout for NCIt goes from 5 to 6, so a built state is loaded
again into a new database.

- **What is stored.** The loader derives two map sets from the `Maps_To` values (P375) and their qualifiers, one row for
  each set of qualifiers: the NCIt code, the target code, the target's term, the relation and the term type, as the
  release writes them. What the release does not state stays absent. GDC has no codes, so the target code is the GDC
  field and the term is the value; the two are a pair and are never joined into one text. Beside the sets the loader
  stores which concepts are no longer in use, with their stage (D45), for a later list of the data elements that use
  one, and it indexes the history by the concept a merge went into, for the line "Took the place of" of a concept's page (A7's
  `predecessors`).
- **Ids and versions.** The sets are `ncit-gdc` and `ncit-icdo3-3.2`. The release names no version of a set, so a set's
  version is the NCIt release that carries it (`ncit-gdc@26.09d`). The target's version is what the rows state: 3.2 for
  ICD-O-3, and none for GDC in 26.09d. Should every GDC row one day state the same version, it is stored as the target's
  version and the id stays. Rows of different versions stop the load, since the id would then lack a part.
- **Letter case.** A lookup by term finds one whole written value, whatever its letter case, with blanks at the ends
  removed and runs of blanks taken as one. No part of a value is found and nothing is ranked beyond this: rows that
  write the value as it was asked for come first. A target code or a GDC field is matched exactly.
- **What is left out is counted,** not dropped silently: ICD-O-3 in version 3.1, MedDRA, and the ICD-9 and ICD-10
  families, by terminology and version, with the reason. The counts are answered by the read of a set and by the list
  of states. NCIt's property P334 is no source of mappings.
- **Withholding a set.** An installation can be started without a set (`--without-maps` or `ONCOSPEC_WITHOUT_MAPS`),
  for a public one before the question of D32, point 2, is answered. The set is then not in A10's three reads or the
  list of states, and so not in the pages that read them. **This does not cover everything:** the concept's full view
  (A2) and the search by a property still hold the release's `Maps_To` values, including the ICD-O codes. An
  installation that must not publish them at all needs more than this option.
- **A mapping whose concept the release lacks** stands with its code alone (D49).
- **A problem type of its own,** `unknown-map-set` 404: the release has no such set, or the installation withholds it.
  D16's list names it too.
- **Additions to the catalogue's form:** `targetTerm` on the mappings of a set, and `cursor` on a concept's maps, which
  are paged as the other lists are.
- **Checked on the full release** (26.09d, 2027-01-01, 21:57 to 22:08 PST, load 4 to 12): `check_a10` found both sets as
  the release states them, and its slowest group of reads, the 4,480 rows of the widest GDC target, had a p95 of 25 ms
  against the limit of 300 ms (`docs/evidence/m3.1-a10-26.09d.json`). `check_a7` compared all 214,851 histories and
  replacements with the files and found no difference; p95 3 and 11 ms (`docs/evidence/m3.1-a7-26.09d.json`).

## D52 · A code labelled CTCAE is a reference to NCIt (owner, 2027-01-01)

Asked whether OncoSpec shall count data elements whose NCIt codes are labelled "CTCAE" in caDSR, and show that label, the
owner answered on 1 January 2027, about 16:40 PST: "yes to the lCTCAE" data elements". This replaces the part of D4 and
D36 that left every other origin than NCI Thesaurus out. A code with no origin, or with any other, stays out.

- **The rule:** a standalone code whose origin is `NCI Thesaurus` or `CTCAE`, of a structured concept or a value
  meaning, is a reference to NCIt, in both directions: it is listed under the concept, and it is checked against the
  release. The label is served as written. A structured one whose `EVS_SOURCE` is not `NCI_CONCEPT_CODE` has the limit
  `other-source`, as before (D36).
- **Lists of unequal length** (a value meaning). This rule is the project's own inference, not the owner's words and not
  caDSR's statement; the contract says so at the limit `unequal-lists`. Where every origin written is `NCI Thesaurus` and
  they are as many as the codes of NCIt's form (`C` and digits without a leading zero, alone or compound), those codes
  have that origin. The other codes have none, and the limit `unequal-lists` stays. Nothing else is paired.
- **The answer that lists the data elements of a concept** (B6) numbers in `otherwiseLabelled` those that name the code
  only without such a label. They are not listed, and compound codes that begin with the code are not among them.
- **A new state.** The builder writes format 3 and the loader refuses formats 1 and 2. The tables are layout 6, and the
  service refuses an export of layout 5, which was derived by the rule before: never a mix of both. It is built again and
  loaded into a new database.

**The counts,** from the files of the export of 1 July 2026 built before and after, against NCIt 26.09d:

| | Before | After |
| --- | --- | --- |
| Codes with a counted use | 61,702 | 62,541 |
| Of these in the release | 61,692 | 62,531 |
| Pairs of code and data element | 982,727 | 989,949 |
| Codes of the release that some data element names only without a label that counts | 1,011 | 27 |
| Of these with no data element listed | 859 | 20 |
| Data elements that name such a code | 410 | 102 |
| C143205 "Sinusoidal Obstruction Syndrome, CTCAE": data elements listed | 0 | 25 |
| C3099 "Hepatocellular Carcinoma": data elements listed (it has no origin there) | 0 | 0, and 63 numbered |

- All 79,835 data elements had a counted use before. 7,222 pairs are new, in 311 data elements, for 985 codes, 839 of
  which had no data element before. No pair is lost.
- **By CTCAE:** 6,865 new pairs, 837 codes, 110 data elements. Every one of the codes is in the release.
- **By the unequal lists:** 152 value meanings; 335 standalone codes (231 distinct), all in the release, and 3 compound
  ones have an origin now; 357 new pairs in 202 data elements. `no-origin` falls from 1,066 to 728.
- **Are they the NCIt concepts?** Of the 908 value meanings with one code, labelled CTCAE, 879 have NCIt's preferred
  name, once its ending ", CTCAE" is left off and case is ignored; some of the rest differ only in spelling
  ("Hypernatraemia"). The 14 structured uses labelled CTCAE all have the preferred name.
- `other-source` rises from 1,422 to 1,436.

## D53 · Of several concepts with the name that was typed, the one called so comes first (2027-01-01)

A search puts the concepts that have a name equal to the text before all others. Among them the package's default goes by the
code alone, so "aspirin" gave "Aspirin Given for Kawasaki Disease", which has Aspirin as a synonym, before the concept
Aspirin (C287), and No (C49487) stood at place 121. Counted over 26.09d by a reader of the code: 3,053 of 4,851 active
preferred names that another active concept also has did not find the concept called so first.

- **Both searches now put a preferred name before a synonym there** (`preferred_name_first` of `terminology-semantic-index`
  1.1). `ranking` says so, and a cursor of the former order is refused. No index has to be made again.
- **The bound (D26):** the package then reads every concept with that name for each page. In 26.09d at most 139 concepts
  share one name ("EC 2.7.11.1"); "unknown" has 130, "no" 123 and "yes" 113.
- **The time by words:** four people at once, active concepts only, eight such names, 219 questions at a load of 12: the
  middle one 0.14 s, 95 of 100 within 0.18 s, the slowest 0.21 s.
- **The time by words and meaning:** `scripts/check_s1.py` on 1 January 2027 from 19:00 PST, four people with pauses, keeps
  every limit of D44 (`docs/evidence/s1-order-26.09d.json`): questions of up to 7 words 200 of 200 within 1 s, longer ones 199
  of 200 within 1.5 s. The Mac was kept free for it, yet its load was 13.5 as the timed part began.
- **With the order and without it, in turn:** with pauses 95 of 100 within 0.66 s with it and 0.67 s without. Four at once
  without a pause, at a load of 9 to 14, three words of a name: the middle one 1.01 s and 1.03 s; very common words: 1.71 s
  and 1.76 s, 19 and 26 of 180 refused after the 2 s of the database. So the order costs no time, and where the check was
  slower without pauses than the one of D44, that was the load. A first try of this comparison is not counted: a third
  server had used up the connections the reader role may have.

## D54 · A search by words asks for all of them first (owner, 2027-01-01)

The owner said yes to it on 2027-01-01, 21:31 PST, with its cost named: a concept whose words are spread over two names,
or a text with a misspelled word, is found one link further on. In 2 of the 30 texts measured below no concept had all.

A search found the concepts with any of the words, and a sign splits a word, so "IL-2" found 16,710 concepts. With
`word_match='all'` of `terminology-semantic-index` 1.1 a concept needs one name that holds every word. Measured on
26.09d, ten hits, the middle of three runs, **on a Mac under a load of about 90**, so the times compare the ways and are
no measure of speed: "IL-2" 216 concepts in 10 ms instead of 16,710 in 117 ms; "non-small cell lung cancer" 44 in 11 ms
instead of 18,133 in 106 ms. In 2 of 30 texts `all` found nothing ("HER2/neu positive breast cancer", where the concept
meant exists, and "5-FU toxicity", which is no concept of NCIt).

- **The API takes `match=all` beside `any`** (A8). Words spread over several names do not count. Both refuse more than 64
  words. The cursor of one is refused with the other.
- **The page asks `all` first** for a text of several words, and `any` where that finds nothing, which it says. Where
  `all` finds some, a link gives those with some of the words, so that every hit of `any` stays in reach
  (`docs/CONCEPT-PAGE.md`, Search).
- **The number of words is the package's own count.** The service counts with `find_words` of the package's module `words`
  and compares with `MAX_QUERY_WORDS` of `searching`, both among the public names of `terminology-semantic-index`, so a
  refusal can name the number.
- **Checked on the full release** (the same run as in D51): `check_a8` walked texts with all words and with any to their
  last page, and every kind of question reached its floor; with four callers every question was answered within a
  second, the longer ones at a p95 of 37 ms, very common words at 297 ms (`docs/evidence/m3.1-a8-26.09d.json`). With
  filters the slowest group had a p95 of 359 ms (`docs/evidence/m3.1-a8-filters-26.09d.json`).
- **The search by meaning stays:** the package's hybrid search has no `all`.
- **Not done: `phrase`,** the words next to each other in their order. It finds a little less than `all` and lost one
  more of the 30 texts ("anti-PD-1 antibody").

## D55 · Where the specification comes from, and the small gaps against it (owner and coordinator, 2027-01-01)

**The owner on the specification** that `CBIIT/nci-sip-mcp` manages (2027-01-01, word for word): "proevenacnce is as
follows: current APIs as provided by caDSR and EVS, then API wrappers around SSIS, then requested imporvements to the
current APIs (updates to currently exosotng operations and new operations). The API has to be a representation as the
desired future state."

So there are three layers, and a later one wins where it changes an earlier one: what the APIs of EVS and caDSR offer
today, what the wrappers around SSIS add, and the requested improvements (the tracker's change requests). Where nobody
asked for a change, today's behaviour is the base. The result is the desired future state, not a copy of today's
addresses and formats. OncoSpec complies with it where each requirement is held by a test or is left out by a decision.

**The small gaps** that a comparison of 153 requirements found on that day, and how each is closed (#233; coordinator,
advisor agreeing):

- **Statuses narrow the data elements of a concept** (B6; CRh-caDSR-16 and 18). `workflowStatus` and
  `registrationStatus` take the values of the export's own lists (B7), several of them, and `none` for a data element
  without one. A value that is not in the list is refused, so a misspelt status never gives a list that looks narrowed.
  An export that itself has the word `none` as a status or a context is not built, since the word would mean two things.
  This replaces `retired=exclude`, the addition of 2027-01-01, whose opposite default in the list of related data
  elements (B14) made one name mean two things. B14 keeps `retired=include`, which looks at `RETIRED ARCHIVED` alone.
- **`primary=true`** keeps the data elements in which the export marks the concept as the primary one. The export does
  not mark the concepts of value meanings, so that role is refused with it.
- **The lists of B6 were compared with the export's files** (`scripts/check_b6.py`, 2027-01-01, registry layout 7): 16
  codes, each whole and narrowed in two ways, the widest with 19,002 data elements; no difference. The slowest list had
  a 95th percentile of 61 ms (one caller, load 10; `docs/evidence/m3.1-b6-26.09d-2026-07-01.json`).
- **A row of a mapping names both sides** (A10; CRh-EVS-05): set, version, target and, where stated, the target's
  version. The set says what the release leaves open (CRh-EVS-06): whether a value is one to store or a label to show,
  and whether letter case matters.
- **Retention is said to be not stated** (A1, P1; CRh-EVS-02, CRh-SSIS-08). An installation knows no date, so none is
  invented; the member can gain values later.
- **Which questions can be asked again** (P1; CRh-SSIS-01): `addressable` is true of a terminology release and false of
  the registry export, of which an address always reads the current one (D37).
- **The contract has a version** and says how a breaking change is announced (CRh-caDSR-06). It is `1.0.0-beta.1` while
  operations are still added, and `1.0.0-rc.1` once all in scope are served and the specification is checked again.
- **Examples of searches and the labels of concepts** are in `docs/ANSWERS.md` (CRh-EVS-15, CRh-caDSR-21). A test holds
  the examples, and `scripts/search_examples.py` asks them of any service.
- **A withheld map set** can be seen in the list of states, and the refusal of its address says that it may be withheld.

**Left out on purpose,** for the release notes: a score and access from other sites in the search by meaning (D44); EVS's
monthly and weekly channels, in whose place `current` stands, since an installation loads the releases it wants; the
filter by order of display in B6; a full view in lists, since a batch gives 100 full concepts at a time (A3, X6);
compression, rate limits and a status page, which come with the cloud version (D2).

## D56 · The use of a concept and of the concepts below it (coordinator, advisor agreeing, 2027-01-01)

S4 answers which data elements use a concept or, with `includeDescendants=true`, any concept below it in the hierarchy
of a named NCIt release (#230; CRh-SSIS-01 and 02). B6 stays the list for one exact code.

- **A row is a data element version, and it says why it is there:** the concept that matched, whether that is the one
  asked for (`exact`) or a narrower one, its role, and the object class, property, representation or value meaning that
  holds it. The uses of the concept asked for come first, so that a shortened row never hides an exact match.
- **Three additions to the catalogue's form:**
  - **The stored value.** A use through a value meaning names the permissible value that the data element stores for it,
    which the SSIS queries `values-exact` and `values-descendants` give today. A meaning that stands for several values
    gives one use for each.
  - **The status filters of B6,** with the same names, values and refusals.
  - **A second address, `/semantic/usage/{id}@{v}`.** A data element can have more than a thousand uses below a broad
    concept: 1,230 at most below C20189, its stored values counted. So a row shows the first 10 with `usesTotal`, and
    `allUses` names the second address, which gives all of them, 100 a page. Nothing is cut without its number.
- **No answer without a release.** Without one nothing says what is narrower. A concept that the release lacks is
  refused, also where a data element names its code; B6 lists those.
- **Without `includeDescendants` the list is B6's,** which a test and the check hold.
- **Table layout 7 of the registry.** The built state does not change; it is loaded again, into a new database. The
  loader derives two things more, because reading them from the export's documents does not keep D6's time limit for a
  broad concept:
  - `related_elements` holds each data element's workflow status and registration status, null where the export states
    none, and numbers the data elements in the order of the lists (D37).
  - `used_by` holds one row for each NCIt code, role and data element, from the lines that are references to NCIt (D52)
    alone. `main` says whether the export marks the code as primary in that role. The code stays text, as in the
    hierarchy it is joined with. A load ends with a `vacuum` of this table, or of NCIt's closure: without the two,
    counting the data elements of the broadest concept took twice as long (115 against 57 ms, one caller, busy Mac).
- **The time limit for the broadest concept,** the question left open in milestone 0.5 (#34): as measured so far it
  needs no bound by role or depth, and every page states the exact total. `scripts/check_s4.py` walked 30 questions
  through HTTP on `ncit@26.09d` and `cadsr@2026-07-01`, and every answer equalled the files
  (`docs/evidence/m3.1-s4-26.09d-2026-07-01.json`, 2027-01-02). It then asked each with four callers at once, at most
  100 pages of each, on a quiet Mac (load 3 to 5). All stay within the limit of 300 ms at the 95th percentile:
  - C20189 Property or Attribute, 67,628 data elements: p95 72 ms a page (p50 65).
  - A quarter of it, C2991 with 13,127: p95 38 ms. So five times the data elements cost twice the time.
  - With a status filter C20189's p95 was at most 86 ms, in one role at most 56 ms.
  - The 13 pages of the 1,230 uses in one data element: p95 10 ms.
  - The slowest single requests, half a second or a little more, were none of the service's: they fell together with the
    runs of the check's own garbage collector, which holds both sources in memory. With the files out of the
    collector's way the slowest of 1,200 requests took 201 ms below C20189 and 149 ms below C2991. The check now times
    that way.
- **The related data elements (B14) read the newly numbered table.** `compare_registry_routes` ran on layout 7 on
  2027-01-02, for 519 data elements: counts, pages and wordings of B14 agree, and B2, B3, B4 and B7 equal the export.
- **On a concept's page** the switch "Include narrower concepts" stands in the list of data elements
  (`docs/CONCEPT-PAGE.md`).

## D57 · What a stored value means: four outcomes, compared exactly (coordinator, advisor agreeing, 2027-01-01)

S5 (`POST /semantic/values:resolve`, #231) takes up to 100 questions, each a data element, its version and a value as
a data file holds it. Measured on the caDSR export of 1 July 2026 and NCIt 26.09d.

- **The value is compared as it was sent.** A value that differs only in letter case or in blanks is another value:
  the outcome is `no-such-value`, and `alike` names those the domain has. In 57 groups of a domain's values this is
  the only difference, and in 36 of them the meanings differ.
- **Four outcomes:** `found`, `ambiguous`, `no-such-value` and `unknown-data-element`. 486 values stand more than once
  in their domain, up to 17 times and always with another meaning; all of them are given and none is preferred, also
  where one has an end date. Where only the version is unknown, the versions that the export has are named.
- **A domain without listed values:** 36,840 of the 79,835 data elements have one. The outcome is `no-such-value` too,
  but `valueCount` is 0 and `type` says in the export's words what the domain is, so nobody reads it as a wrong value.
- **What the source lacks.** A permissible value has no identifier, so its domain, its text and its meaning name it.
  The main concept of a meaning is not marked: `primaryConcept` says so, and the display order is served and not read
  as a rank.
- **Replacements** of a retired concept are those of the release in `checkedAgainst`, as in B4, beside the concept and
  never in its place.
- **Bounds as in A3:** 100 questions and 65,536 bytes, both at `/platform/limits`, and no question twice. A value may
  have 1,000 characters (the longest of the export has 255). Control characters are taken, since 58 values hold one.
- **No new index and no other table layout.** One statement reads each domain that is asked for once. The largest has
  7,016 values, the 100 largest together 75,417. The statement alone, on a Mac under a load of 9: 100 questions on the
  largest domain 8 ms, and 22 ms with four times the values; on the 100 largest domains 62 ms, and 216 ms.
- **Checked on the full export** (2 January 2027, 00:22 PST): `check_s5` asked for every different value of every domain,
  195,118 questions, and 14,008 more that have no such value or data element; every result was the files'
  (`docs/evidence/m3.1-s5-26.09d-2026-07-01.json`). The widest calls had a
  p95 of 65 ms with four callers on a quiet Mac (load 5), against the limit of 300 ms.
- **No page yet.** The pages show what a value means from the data element's side (M3.1).
