# Threats: who can send what, and what must never happen (#85, D26)

The brief of M1.1's full check. Each row names what a caller or a release file controls and what must never happen.
Two attackers work on each row, apart, with the contract (`spec/openapi.yaml`, also served at `/openapi.json`), the
running service and this page only. The last table names the tests that hold each row. What the attack found is not
on this page: findings stay private until a release holds their fixes (the owner's rule).

## What a caller controls

- **Routes:** every path of the contract, A1, A2, A4 to A10, A16 to A18, B2, B3, B4, B6, B7, B14, S1, P1 and P5, by GET
  and HEAD, A3, A7's replacements and S5 by POST, and any other method; any path that is not in the contract (a trailing or
  doubled slash, dot segments, a docs path).
- **The web pages' paths,** only where `oncospec serve --pages <dir>` was asked for (it is off otherwise): `/`, any path
  whose first part has the form `{t}@{v}`, `/_app/...` and `/favicon.svg`, by GET and HEAD, with their query and
  `If-None-Match`. They answer files that were read at the start and ask nothing of the store.
- **A text to search** (A8), only where `oncospec serve --search <dir>` was asked for (without it every search is
  `/problems/search-not-built`): up to 200 characters, and how many such requests come together. The same for S1, only
  where `oncospec serve --meaning <dir>` was asked for: there the text also goes through a language model.
- **Several requests at once.**
- **Path parts:** `{t}`, `{v}` (with `@`), `{code}` and `{id}` (of caDSR's items digits, with `@{v}`), written any
  way: encoded (`%00`, `%2F`, non-ASCII,
  overlong), empty, long.
- **Query:** `q`, `match`, `types`, `mode`, `view`, `terminology`, `cursor`, `maxDepth`, `codes`, `kind`, `direction`, `retired`,
  `concept`, `role`, `primary` and the repeated `workflowStatus` and `registrationStatus` (B6; at most 50 values each, each of the
  export's own list), `includeDescendants` and the repeated `roles` (S4; at most four, each once), `source`, `target` and `targetTerm` (A10), the filters of the related data elements and of both searches (`stage`, `status`,
  `property`, `valueSet`), unknown parameters, a parameter given twice.
- **Body:** the JSON of a batch (A3, A7's replacements, one set of rules): its codes, their number, its size and its
  media type. The JSON of S5's questions, with the same bounds on their number and size: an id and a version of up to
  64 characters and a value of up to 1,000, control characters among them.
- **Headers:** `If-None-Match`, `traceparent`, `Origin` and preflight headers, and any other header.
- **Release files** (the loader, run by an operator): an NCIt `Thesaurus.owl`, its
  `subset_cumulative_history_<v>.zip`, and caDSR's `releasedCDEsXML-OD.zip`, given to `oncospec build`.

## Rows

| Row | What must never happen |
| --- | --- |
| 1. Cost | A small request makes the service do work far beyond what its answer needs. A parameter at 4N costs much more than 4 times its cost at N, or an unclear or missing limit serves more rows instead of a refusal. An answer is larger than the contract states for its route. A handful of costly requests at once makes other requests fail in any way but the contract's 503, or leaves the service failing after they end. |
| 2. Cursors and forged values | A cursor that was forged, replayed, taken from another list, release or filter, or changed in any part is followed. A value at or past an integer bound, malformed or over-long input, or an injection through a path part, a cursor or a filter changes what is read. The service answers 500 or echoes input unsafely. |
| 3. Caches | One content state answers for another: `current` after an activation, or a pinned release, served from an entry, `ETag` or `Cache-Control` of the other. The same for two builds of one release at one address (D40). Within one release, the `ETag` of one request answers 304 for another (another page, filter, view or concept; HEAD against GET). |
| 4. Errors and logs | A failure is anything but an RFC 9457 problem of the contract's closed list. An answer, or a log line a caller can cause, shows a stack, SQL, a path or a secret. |
| 5. The loader | A damaged or hostile release file (truncated, oversized, malformed, crafted, entity expansion, an external entity or DTD, a zip bomb, member names with paths or links, a member of the wrong name, an HTML page in place of the file) builds a state, leaves a partial one, changes a published one, extracts a file by its name, or makes the build fetch anything from the network. `oncospec load` takes a state directory whose files were changed after the build (manifest and files disagree), or a second build writes into a directory that holds a state. |
| 6. Correctness | An answer of M1.1 differs from the release file: content invented, defaulted, dropped or changed. |
| 7. Cross-origin | An `Origin` gets more than the contract allows, or credentials are allowed. |

Rows 3 and 5 run against a scratch database and scratch state directories, never the shared ones. Row 1's times count
only on a quiet machine; its row counts do not depend on load.

## What holds each row

| Row | Checked by | Held by |
| --- | --- | --- |
| 1. Cost | **Open:** no independent check (D28, #107) | `test_service_search.py` (searches at once, and one that hangs), `test_queries_cost.py`, `test_queries_value_sets.py`, `test_service_history.py`, `test_service_replacements.py`, `test_service_closed_lists.py`, `test_service_permissible_values.py`, `test_service_registry_parts.py`, `test_service_related.py`, `test_service_nearby.py`, `test_service_stored_values.py`, `test_service_concept_uses.py` (rows handed over at N and 4N; what the database counts inside one statement grows with the data elements that use a concept, and only `check_b6.py` holds its time), `test_service_usage.py` (the same, with the concepts below; a data element's uses, which can be more than a thousand, come 10 in the list and 100 a page; `check_s4.py` holds the time of the broadest concept with four callers), `test_service_meaning_load.py` (searches at once, and a server that is slow, silent or gone); the bounds on a data element's line and versions (`test_build_cadsr.py`); the contract's bounds (`test_contract.py`); `test_service_top_concepts.py` (one search for eight requests at once); the mappings (A10): the same statements however many rows match, 100 a page, a concept's document read once for a page (`test_service_maps.py`), and the widest reads with four callers (`scripts/check_a10.py`); the timed checks `scripts/check_a3.py` to `check_a9.py`, `check_a16.py`, `check_a17.py`, `check_b6.py` and `check_s5.py` `check_s4.py` |
| 2. Cursors and forged values | two testers; the registry routes one | `test_service_cursors.py`, `test_service_related.py`, `test_service_related_groups.py`, `test_service_concept_uses.py`, `test_service_usage.py`, `test_service_permissible_values.py`, `test_service_registry_parts.py`, `test_service_search.py`, `test_service_meaning.py`, `test_service_problems.py`, `test_service_schemathesis.py`, `test_service_batch.py`, `test_service_stored_values.py`, `test_service_value_sets.py`, `test_service_history.py`, `test_service_replacements.py` |
| 3. Caches | two testers; the registry routes one | `test_service_two_states.py`, `test_service_http.py`, `test_service_registry_rules.py` (another export or release activated), `test_service_meaning.py` (two releases, and an index made again) |
| 4. Errors and logs | two testers; the registry routes one | `test_service_problems.py`, `test_service_serve.py`, `test_index_meaning.py` (an index that is damaged, unfinished or of another model); the reader's rights: `test_service_reader.py` |
| 5. The loader | two testers, and a third for the fixes | `test_build_sources.py`, `test_build_ncit*.py`, `test_build_cadsr.py`, `test_store_sources.py`, `test_store_cli.py` |
| 6. Correctness | `scripts/compare_release.py`, a reader of the release file that shares no code with the service, over every concept and every code number below the highest; A6's, A7's and A16's checks, against the release's files too. The checks of A4, A5, A9 and S5 read the builder's state files and A3's reads A2's answers, so they hold the service to the state, not to the release file. The registry routes: `scripts/compare_registry_routes.py`, against the whole export, and a tester's own program, against the small one | the same scripts, run on the full release at a milestone's close (`docs/evidence/`) |
| 7. Cross-origin | two testers; the registry routes one | `test_service_http.py`, `test_service_batch.py`, `test_service_stored_values.py`, `test_service_registry_rules.py` (none granted) |

## Gaps said openly, not attacked now

- **Row 1 (cost) has had no independent check.** M1.1 closes without it by the owner's decision (D28); it is a
  condition before the first public deployment (#107).
- The trust boundary of `oncospec load`: a state directory is the operator's own build. Its files are checked
  against the manifest and the manifest against the state's own record; one re-hashed after its rows were edited loads.
- **A search costs far more than any other read** (the dearest text of 200 characters takes a processor for half a
  second on the whole release). So at most as many run at once as there are search processes (four, or as
  `--search-processes` says; D41); one that finds no free place until a quarter of its limit has passed is 503 and does
  not run; one past its limit is 503, and is ended in its process, which keeps its place until then; and no connection
  of the store is held meanwhile. Python ends it between two steps of its own, so a search that waits inside SQLite,
  for a file somebody locks, ends with that wait, or ten seconds after its time together with its process and those
  beside it: the folder must not be writable for others (below). More searches than that, dear ones above
  all, are refused for as long as they come, whoever sends them; the other routes answer. A text of more than 64 words
  is refused only after it was searched, since the package says so with its answer. A limit for each caller is the
  front door's on AWS (D24).
- **The search index is a file, checked once, at the start** (its SHA-256, its state, the package's own check). A file
  replaced or removed later is refused at the next search. A file that somebody changes in place, within the same
  build, is not noticed after the start, nor is one changed together with its digest before it: the folder must not be
  writable for the service, nor for anybody but the operator.
- Slow or very many connections and oversized headers: a front door takes them over on AWS (D24).
- **A cursor is not signed.** One changed by hand into another that the service could have issued is followed: from
  another row of the same list, or as if the walk had begun with no NCIt release, whose answers then say that nothing
  was checked. It reads nothing that the caller could not ask for.
- **A call of S5 reads every value of up to 100 value domains,** since it also looks for values that differ in letter
  case or blanks: of the export of 1 July 2026 at most 75,417 values, about 60 ms of the database. An export with four
  times the values would take about 220 ms; the time limit of 2 seconds holds the rest (D57).
- **The nearby concepts (A18) read every sibling's edge for the total,** though the answer holds ten: at most three codes,
  and in 26.09d about 8,500 edges in the worst case (15 ms). A release with far larger families would cost more in
  proportion.
- **Every search by meaning (S1) compares all vectors of a release:** 0.9 million in 26.09d, whatever the text is. So the
  bound is the number at once: four, each with a time limit that the server itself keeps, and a refusal for the rest
  (503). Whoever sends them without a pause keeps those four places busy; the other routes have connections of their own.
- **The model's files** come from another publisher than the model. They are held to a SHA-256 written in the code, at
  every start, and the format holds no program that runs when it is read. What a model finds near is no statement of
  NCI's: an answer says who computed it, and which text matched.
- **ONNX Runtime reports to its publisher** unless it is told not to: version 1.32 sends Microsoft an identifier of
  the installation, the kind of computer and events of its use, from its import on. The service switches that off
  before the import (`ORT_DISABLE_TELEMETRY`), and a test holds that nothing is prepared for sending. Another test
  (`test_nothing_goes_out.py`) watches a whole service while it starts, loads a model and answers: Python asks for no
  address but this machine's, and no library leaves a file to be sent. What a library would send by itself, and
  without a file, it cannot see, so each new version of ONNX Runtime is looked at again.
- **An index by meaning is checked for what is missing, not for what was changed.** Lost rows or tables stop the start.
  Changed numbers of a vector are not noticed and rank wrongly. A changed code of a concept is not refused. A code that
  the release lacks is shown alone at its place (200), and the log says so. A code changed into another concept's code is
  not noticed: that concept's name and stage stand beside the found text of the first, and nothing is logged. Only the
  loader's role can write there.
- **The texts that are searched stand in the access log,** of A8 and of S1, since they are part of the address. People
  may type a description of a patient. Whoever runs the service for others decides how long that log is kept.
- **The database's image** in `compose.yaml` is pgvector's, not the official one of PostgreSQL, also for who never
  searches by meaning: its publisher is one more party that is trusted. The image is named by its digest.
- **A cursor names the version of the caDSR export, not its build.** Where an operator replaces the build of a version
  in the database, which `oncospec load` refuses, a reader in the middle of a list can miss rows or see some twice.
- **The testers saw A1, A2, A4, A5, P1 and P5**, and later, one for each row, the registry routes (B2, B3, B4, B7, B14;
  D42). A3, A6, A7, A8, A9, A16, A17, A18, B6, S1 and S5 were merged after them. Those are held by
  their tests, their checks and the shared rules (the two-states crawl, the bound on every text of a URL, the problem
  types) until M1.3's close, when fresh testers attack them too (#108).
- What a contract-only attacker cannot see is held by tests: that the reader role cannot write
  (`test_service_reader.py`), and that a failure of the store names nothing of it (`test_service_problems.py`).
- What stays unproven: an attack finds faults, it cannot show there are none. Every gap found is named here.
