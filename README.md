# OncoSpec

A local implementation of the target-state API for NCI Thesaurus (EVS) and caDSR content:
terminology, registry, the bridge between them, and the platform functions they share. The
target is the one the NCI SIP MCP project specifies.

**Status:** the foundations and milestone 1.1 are built, and part of 1.3. An NCIt release and a caDSR export build
into content states and load into PostgreSQL. `oncospec serve` answers for NCIt: its terminologies and versions (A1),
a concept (A2) and a batch of them (A3), the hierarchy (A4), its top concepts (A17) and what stands one step around up
to three concepts (A18), relationships (A5) and their kinds (A6), a code's history and its replacements (A7), a search
by the words of the names (A8, with `--search`), value sets (A9), the closed lists of concept statuses and semantic
types (A16), and the loaded states and the service's limits (P1, P5). For caDSR it answers a data element and its
versions (B2), its parts (value domain, data element concept, object class, property, value meaning) and what uses
each (B3), the values of a value domain (B4), the concepts of parts and values checked against NCIt, the lists of
contexts, statuses and classification schemes the export uses (B7), the data elements that use an NCIt concept (B6),
also with every concept below it, each with what it uses and the value it stores (S4),
and the data elements related to one, with their counts (B14). It answers the mappings that NCIt itself carries to GDC
and to ICD-O-3 3.2 (A10), the search by words and meaning (S1, with `--meaning`), the use of a concept and of the
concepts below it in data elements (S4), and what a stored value means: its permissible value, meaning and concepts (S5).
Three operations of the scope are not served yet: completion of typed text (A15), a search for data elements by words or
long name (B5), and the list of registry references that a release has retired or lacks (S7). There is no release yet.
The milestones on GitHub hold the plan. This is an independent project; it is not an NCI service and holds no content of
its own.
Everything it serves is built from files that EVS and caDSR publish.

## Where things are

- [`docs/ANSWERS.md`](docs/ANSWERS.md): searches that you can repeat, and what the labels in the answers mean.
- [`spec/operations.yaml`](spec/operations.yaml): the catalogue of target operations, the
  rules for all of them and the stated exceptions. This is the scope.
- [`docs/DECISIONS.md`](docs/DECISIONS.md): what was decided, by whom and why, what is still to
  confirm, and which MCP tools the first version does not serve.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): the parts of the local installation.
- [`docs/COMMANDS.md`](docs/COMMANDS.md): every command of the project with its explanation.

## Run it locally

Python 3.14 with [uv](https://docs.astral.sh/uv/), and a container engine with Compose (podman
or Docker) for the PostgreSQL server in `compose.yaml`. From a clean clone, with no download: the
committed fixture, cut from NCIt 26.09d, is built, loaded, made current and served.

```sh
git clone https://github.com/hniedner/oncospec.git && cd oncospec
uv sync
# The server's credentials and the service's read-only role, in an uncommitted .env that only you can read:
(umask 077 && printf 'PGHOST=127.0.0.1\nPGPORT=54329\nPGUSER=oncospec\nPGDATABASE=oncospec\nPGPASSWORD=%s\n' \
  "$(openssl rand -hex 24)" > .env &&
  printf 'ONCOSPEC_READER_USER=oncospec_reader\nONCOSPEC_READER_PASSWORD=%s\n' "$(openssl rand -hex 24)" >> .env)
docker compose up --detach --wait   # or: podman compose up -d --wait; both read .env
uv run pre-commit run --all-files   # ruff, basedpyright, vulture, pylint's duplicate-code and module length, ...
uv run --env-file .env pytest --cov
uv run oncospec build ncit tests/fixtures/ncit/ncit-26.09d-fixture.owl data/states/ncit-26.09d-fixture \
  --history tests/fixtures/ncit/subset_cumulative_history_26.09d-fixture.zip
uv run --env-file .env oncospec load data/states/ncit-26.09d-fixture
uv run --env-file .env oncospec activate ncit@26.09d
uv run --env-file .env oncospec serve   # http://127.0.0.1:8000, as the read-only role, until Ctrl-C
```

By default the service answers only this computer. Another address for `--host`, such as `0.0.0.0`, opens it to
everybody in that network, without a login and unencrypted.

In a second terminal, a concept read through `current`, the same concept read by its release with the tag of the
first answer, and a browser's preflight (output as run on 2027-01-01, abridged):

```console
$ curl -si http://127.0.0.1:8000/terminology/ncit@current/concepts/C2991
HTTP/1.1 200 OK
content-type: application/json
content-location: /terminology/ncit@26.09d/concepts/C2991
etag: "f18cb559293fad50c9a18c35baf4b76445f607d5e00f82a24701868c15aeb330"
cache-control: no-cache
vary: Origin
traceparent: 00-f29b6cff5114026fd5eaa34996b3e86a-77e05ed5e6692800-00

{"state":{"terminology":"ncit","version":"26.09d","date":"September 28, 2026"},"license":{"spdx":"CC-BY-4.0",…
$ curl -si -H 'If-None-Match: "f18cb559293fad50c9a18c35baf4b76445f607d5e00f82a24701868c15aeb330"' \
    http://127.0.0.1:8000/terminology/ncit@26.09d/concepts/C2991
HTTP/1.1 304 Not Modified
etag: "f18cb559293fad50c9a18c35baf4b76445f607d5e00f82a24701868c15aeb330"
cache-control: no-cache
vary: Origin
traceparent: 00-ce700242b413f52570159f5e38c41cd5-8331510358ff6365-00
$ curl -si -X OPTIONS -H 'Origin: https://example.org' -H 'Access-Control-Request-Method: GET' \
    -H 'Access-Control-Request-Headers: if-none-match' http://127.0.0.1:8000/terminology/ncit@26.09d/concepts/C2991
HTTP/1.1 200 OK
access-control-allow-origin: *
access-control-allow-methods: GET, HEAD
access-control-max-age: 600
access-control-allow-headers: accept, accept-language, content-language, if-none-match, traceparent, tracestate
traceparent: 00-ead317ba648b8b7d098483ac865c28ea-5cfb8571e876bac6-00
```

The contract the service answers by is served at `/openapi.json` (`spec/openapi.yaml`).

**The web pages** (`web/`, being built; `docs/CONCEPT-PAGE.md` says what they are held to) need Node 26. They are built
into files, which the service answers beside the API when it is asked to:

```sh
cd web && npm ci --ignore-scripts && npm run build && cd ..
uv run oncospec index data/states/ncit-26.09d-fixture data/search   # so that names can be searched
uv run --env-file .env oncospec serve --pages web/build --search data/search
```

Begin at http://127.0.0.1:8000/ncit@26.09d/concepts/C4835 (Bone Ewing Sarcoma), or search for "disease". The committed fixture is a
cut of 31 concepts: none of them is a top concept of the release, so the start page's list of these is empty, and some
parents are named but not held.

Their checks, in `web/`: `npm run static` (format, lint, types), `npm run test` (unit tests with coverage) and, on the
built pages with the browsers installed (`npx --no-install playwright install`),
`uv run --env-file ../.env npm run test:browser` in Chromium, Firefox and WebKit, over two small releases of its own.

**The search by meaning** (S1) also finds "Jaundice" for "yellow skin and eyes". It is optional and needs a machine for
it: about 8 processor cores and 16 GB of memory for four people at once. A model turns every name and definition of a
release into 768 numbers, and each question is compared with all of them. The libraries that run it, about 130 MB, come
with `uv sync`; an installation without the development tools names the extra `oncospec[meaning]`.

```sh
# The model's two files, 417 MB, of one fixed version; the service refuses any other:
base=https://huggingface.co/Xenova/SapBERT-from-PubMedBERT-fulltext/resolve/84f14c64141bd096a5101e444ab8f20ddc88fe0d
mkdir -p data/model && curl -L "$base/onnx/model.onnx" -o data/model/model.onnx \
  && curl -L "$base/tokenizer.json" -o data/model/tokenizer.json
docker compose -f compose.yaml -f compose.meaning.yaml up --detach --wait   # a server with memory for it, 2 GB at least
uv run --env-file .env oncospec index-meaning data/states/ncit-26.09d-fixture data/model
uv run --env-file .env oncospec serve --search data/search --meaning data/model
```

Then `http://127.0.0.1:8000/semantic/search?q=yellow%20skin%20and%20eyes&types=concept&mode=hybrid` answers, and the
search page (`--pages web/build`) has the switch "By meaning". `types` and `mode` must be given. The fixture's 31 concepts
take seconds; the whole release of 26.09d, in its own database (below: `PGDATABASE=oncospec_full` before the commands),
about 50 minutes.

**OncoSpec sends nothing out.** The service connects to its own database and to nothing else; what people search for
stays in its access log. The library that runs the model, ONNX Runtime, would report its use to its publisher, and the
service switches that off before loading it.

**What the server needs for it.** At least 2 GB of memory of its own (`ONCOSPEC_SHARED_BUFFERS` in `.env` gives more),
and as much again and more that the machine can keep files in: the vectors of a release are 3.6 GB. 256 MB of shared
memory for the container, which `compose.yaml` sets; with the usual 64 MB the server can refuse its helpers, and
searches get slower. About 5 GB of disk for each release that has an index, 10 GB from the second index of a release
on (the one before is kept), and 5 GB more while one is made.

Each loaded release needs its own index. One without it can only be searched by words (with `--search`), and so can one
whose index was made by another model or for another build of the release: the log of the service says so at the start,
and `index-meaning` makes it again. A service that runs goes on with the index it found at its start, so start it again
after a new one; after the second new one its own is gone, and it answers 503 until then. A run that was killed (`kill
-9`, a lost machine) can leave its unfinished index in the database; the next run for that release removes it. A
damaged index keeps the service from starting. Make it again; if `index-meaning` refuses that too, remove its schema
first, which holds nothing else: `drop schema meaning_<n> cascade`, with the `<n>` that the message names. After a
restart of the database alone, restart the service too, so that it reads the index into memory again; that start takes
some seconds longer. A volume made before pgvector came with `compose.yaml` opens unchanged.

The read-only role is made when the server's volume is first created (`db/init/10-reader.sh`). A volume made before
the role existed lacks it: add the two `ONCOSPEC_READER_*` lines to `.env`, then recreate the volume with
`docker compose down --volumes` and `up` again, and reload the states (the volume holds nothing that is not rebuilt
from the state directories). Restart `oncospec serve` after that, so that it opens the search indexes of what is
loaded now.

The reader is read-only by privilege: in each database `db/reader.sql` runs in, it may connect, use the loader's schemas
and read their tables, and nothing else (no temporary table, large object or advisory lock), and `db/reader-role.sql`
bounds its temporary files and connections, settings it cannot lift. Its read-only default it can switch off, so the
service asks for read-only sessions itself. Like every PostgreSQL login role, it can also always change its own password
and its own stored defaults and end its own sessions, so keep its password secret. The connection limit (16) holds one
service's connections (at most 10, and 4 for the search by meaning) and a margin: run one service per reader role, or
raise the limit to the pools' sum. A server or a database set up before these lines gets them by running the three files
again, `db/reader-role.sql` once per server, `db/reader.sql` once per database and `db/server.sql` once in `template1`
(with the server up again by `docker compose up --detach --wait`, which mounts them; name your databases in the loop):

```bash
docker compose exec -T postgres bash -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  --set=reader="$ONCOSPEC_READER_USER" -f /oncospec/reader-role.sql && for database in oncospec oncospec_full; do
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$database" --set=loader="$POSTGRES_USER" \
  --set=reader="$ONCOSPEC_READER_USER" --set=database="$database" -f /oncospec/reader.sql; done &&
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d template1 -f /oncospec/server.sql'
```

Give the reader a server of OncoSpec's own, as `compose.yaml` does: on a fresh volume the init script also withdraws
connecting to the server's `postgres` and `template1` databases from every role, and large objects and advisory locks
from every database made later (`db/server.sql`). Make every database on it as above, with `db/reader.sql`: until it
runs there, every role may connect to a new database and fill the disk with temporary tables, which `temp_file_limit`
does not count, and the service refuses to serve one. On a server other projects share,
every role may connect to their databases unless their owners withdraw it, which this project does not do for them.

The store's table layout is 6 for NCIt (state format 4; 5 before it) and 7 for caDSR (state format 3, D56; 6
before it), two layouts with numbers of their own. The routes read no other: a state loaded before answers 501
`unreadable-layout`. An NCIt state is then rebuilt from its release file (with its history file) and loaded into a new
database, and its search index made again (it belongs to one build); a caDSR state of the present format is loaded
again into one, without a new build. A caDSR state has state format 3 since the rule for which concepts refer to NCIt
changed again (D36, D52): the loader refuses one built before, which is built again from its export. A database loaded
with a caDSR state of an earlier format can miss uses of a concept without saying so: do not rely on it, load the new
build into a new one. A change of table layout (`store.TERMINOLOGY_LAYOUT`, `store.REGISTRY_LAYOUT`) or of the
catalogue (milestone 0.5 renamed its column `terminology` to `source` and added `kind`; the loader and the service
refuse a catalogue of the earlier shape) means a new database, loaded from states built in the current format, for any
deployment: a loaded state is never changed, and `oncospec load` refuses a version the database holds. `activate`
waits while a load is running (both take one advisory lock), and a load is one transaction. `oncospec load` takes a
state directory as the operator's own build: it checks every file against the manifest's checksums and the manifest
against the state's own record, but a directory re-hashed after its rows were edited loads as built. Locally, the
database `oncospec` is replaced so, with the server up, and other databases on the server (such as `oncospec_full`
below, which is replaced the same way) are kept:

```bash
docker compose exec -T postgres bash -c 'dropdb -U "$POSTGRES_USER" oncospec && createdb -U "$POSTGRES_USER" oncospec &&
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d oncospec --set=loader="$POSTGRES_USER" \
  --set=reader="$ONCOSPEC_READER_USER" --set=database=oncospec -f /oncospec/reader.sql'
uv run oncospec build ncit tests/fixtures/ncit/ncit-26.09d-fixture.owl data/states/ncit-26.09d-fixture-layout-5 \
  --history tests/fixtures/ncit/subset_cumulative_history_26.09d-fixture.zip
uv run --env-file .env oncospec load data/states/ncit-26.09d-fixture-layout-5
uv run --env-file .env oncospec activate ncit@26.09d
```

**The mappings (A10)** are derived by `oncospec load` from the release's `Maps_To` values, which takes table layout 6
for NCIt. A database that holds an NCIt state of layout 5 is answered 501 for it: load the same built state into a new
database, as above (the built state does not change). `oncospec load` says on standard error
when a set has no rows. To leave a set out of an installation, start the service with `--without-maps <id>`, once for
each (`ncit-gdc`, `ncit-icdo3-3.2`), or set `ONCOSPEC_WITHOUT_MAPS` to the ids, separated by commas; the two add up,
and a name that is no set's stops the start. The set is then not listed, its address answers as unknown, and a
concept's maps leave its rows out and say so. The concept's full view (A2) and the search by property still hold the
release's `Maps_To` values (docs/DECISIONS.md, D51).

**The search index.** `uv run oncospec index <state-dir> <directory>` writes one file of
[terminology-semantic-index](https://github.com/hniedner/terminology-semantic-index) with the names of a built NCIt
state and what a search can be narrowed by (stage, status, property, value set), and its SHA-256 beside it (`sha256sum
--check` reads it). For the whole 26.09d the file has about 550 MB and took about 4 minutes, measured beside other work
(1 January 2027), and no PostgreSQL. An index made before the filters is refused at the start: remove it and its
`.sha256` and make it again. An index is never written over: another build of a state has another name. Give the service
a folder it may only read, with `oncospec serve --search <directory>`, and start it again after a new index came; a
state without an index is not searched. Four searches run at once, each in a process of its own of about 110 MB;
`--search-processes <1 to 16>` sets another number, best no more than the computer has free processors. When more come,
they wait half a second for a place and are then refused (503). The vectors in it are placeholders, since the package
builds no index for words alone yet; only words are searched. A build that is stopped or fails leaves nothing behind;
one that is killed (`kill -9`, a lost machine) can leave a folder `.index-*`, which nobody needs, or the `.sha256`
alone, which the next build names: remove them.

An NCIt build takes the release's history file, `subset_cumulative_history_<v>.zip` as the EVS file server
publishes it with the release (issue #47 lists the files; some archived releases have none), with `--history <zip>`, or `--without-history` for a
release that has none; one of the two is required. The build reads the zip without extracting it and fails on any line
it does not expect, naming the line (a `modify` line, for example, which only the full `cumulative_history` file
writes, means EVS changed the subset file's form), and on an archive that holds anything but the one member
`subset_cumulative_history_<v>.txt`, or more than 100 rows for one code. Such a release is built with
`--without-history` until the reader is changed.

A build writes into a temporary directory `.<name>.<random>` beside its target and renames it into place at the end. It
refuses a target inside a published state: any directory above it holding an entry `manifest.json` is taken as one
(symbolic links followed), so build elsewhere than under another tool's `manifest.json`. Refused, stopped by Ctrl-C,
HUP (a closed terminal) or TERM, or refused a file by the system, it removes its temporary directory and says why on
one line. A build stopped at once (QUIT, KILL, a power cut) can leave `.<name>.<random>` behind, which is safe to
remove. An NCIt build refuses a release whose closure (every ancestor and descendant pair) passes 16,000,000 rows,
about ten times that of 26.09d, naming the count it reached.

The full NCIt 26.09d release (`data/ncit/26.09d/Thesaurus.owl`, unzipped from the EVS file server's
`Thesaurus_26.09d.OWL.zip`) builds in about 36 s (2.4 GB at its peak) and loads in about 14 s (on the workstation of 2026-12-20). It is also
version 26.09d, so it goes into a database of its own on the same server, beside the fixture's:

```bash
uv run oncospec build ncit data/ncit/26.09d/Thesaurus.owl data/states/ncit-26.09d \
  --history data/ncit/26.09d/subset_cumulative_history_26.09d.zip
# The database, with the reader's grants set before anything is loaded into it (db/reader.sql):
docker compose exec -T postgres bash -c 'createdb -U "$POSTGRES_USER" oncospec_full && psql -v ON_ERROR_STOP=1 \
  -U "$POSTGRES_USER" -d oncospec_full --set=loader="$POSTGRES_USER" --set=reader="$ONCOSPEC_READER_USER" \
  --set=database=oncospec_full -f /oncospec/reader.sql'
PGDATABASE=oncospec_full uv run --env-file .env oncospec load data/states/ncit-26.09d
PGDATABASE=oncospec_full uv run --env-file .env oncospec activate ncit@26.09d
```

The full caDSR export of 1 July 2026 (`data/cadsr/2026-07-01/releasedCDEsXML-OD.zip`) goes into the same database
(its build and load times are in D13):

```bash
uv run oncospec build cadsr data/cadsr/2026-07-01/releasedCDEsXML-OD.zip data/states/cadsr-2026-07-01
PGDATABASE=oncospec_full uv run --env-file .env oncospec load data/states/cadsr-2026-07-01
PGDATABASE=oncospec_full uv run --env-file .env oncospec activate cadsr@2026-07-01
```

D6's comparison of the loaded registry with the export reads the export with its own parser and the store (the script's
docstring says what it compares; its run on this export is in `docs/evidence/`):

```bash
PGDATABASE=oncospec_full uv run --env-file .env python -m scripts.compare_registry \
  data/cadsr/2026-07-01/releasedCDEsXML-OD.zip tests/fixtures/cadsr/fixture-ids.txt registry.json
```

The comparison of the registry routes' answers with the export reads the export with a reader of its own and asks a
running service over HTTP, for a sample of data elements and for the lists of contexts, statuses and classification
schemes (the script's docstring says what it compares); with `--time` it times the routes instead.
With the service started on that database
(`PGDATABASE=oncospec_full uv run --env-file .env oncospec serve`, in a second terminal):

```bash
uv run python -m scripts.compare_registry_routes data/cadsr/2026-07-01/releasedCDEsXML-OD.zip \
  registry-routes.json --base-url http://127.0.0.1:8000
```

S4's check walks the use of concepts and of those below them through HTTP, for questions fixed by rule, against the
state files, and times the pages with four callers at once (the script's docstring has the rules; its run is in
`docs/evidence/`), with the service started on a database that holds both states:

```bash
uv run python -m scripts.check_s4 data/states/ncit-26.09d data/states/cadsr-2026-07-01 s4.json \
  --base-url http://127.0.0.1:8000
```

B6's check walks the data elements that use a concept through HTTP, for codes fixed by rule, against the same files
(the script's docstring has the rules; its run is in `docs/evidence/`), with that service started:

```bash
uv run python -m scripts.check_b6 data/states/ncit-26.09d data/states/cadsr-2026-07-01 b6.json \
  --base-url http://127.0.0.1:8000
```

S5's check asks what every value of every domain means through HTTP, and what is written otherwise or is not there,
against the two states' files, and times the widest calls with four callers (the script's docstring has the rules; its
run is in `docs/evidence/`), with the same service:

```bash
uv run python -m scripts.check_s5 data/states/ncit-26.09d data/states/cadsr-2026-07-01 s5.json \
  --base-url http://127.0.0.1:8000
```

A10's check walks both map sets whole through HTTP against the built state's files, counts what is left out and times
the widest reads with four callers (the script's docstring has the rules; its run is in `docs/evidence/`), with the
service started on a database that holds the state:

```bash
uv run python -m scripts.check_a10 data/states/ncit-26.09d a10.json --base-url http://127.0.0.1:8000
```

D5's check and the comparison with EVS's recordings run on that state (D13 records the result). They read
nci-sip-mcp's recordings at 84b2dce as files, unpacked under `data/` (for example from
`gh api repos/CBIIT/nci-sip-mcp/tarball/84b2dce`), and the cut of its 165 recorded concepts:

```bash
EVS=data/recordings/84b2dce/acceptance/fixtures/recorded/evs
ls "$EVS/concepts" | sed -E 's/^(C[0-9]+).*/\1/' | sort -u > data/recordings/codes-165.txt
uv run python scripts/cut_recordings.py "$EVS" data/recordings/codes-165.txt data/recordings/evs-26.09d-165.json
uv run python scripts/compare_recordings.py data/states/ncit-26.09d data/recordings/evs-26.09d-165.json compare.json
PGDATABASE=oncospec_full uv run --env-file .env oncospec serve   # in a second terminal, for A2 over HTTP
PGDATABASE=oncospec_full uv run --env-file .env python -m scripts.check_d5 data/states/ncit-26.09d "$EVS" \
  data/recordings/evs-26.09d-165.json d5.json --base-url http://127.0.0.1:8000
```

A4's check walks the parents, children, ancestors, descendants and paths of a set fixed by rule through HTTP, against the reading of the state files
and EVS's recordings, timed against D5's 300 ms a page (the script's docstring has the rules; its run is in
`docs/evidence/`), with the service started as above:

```bash
uv run python -m scripts.check_a4 data/states/ncit-26.09d data/recordings/evs-26.09d-165.json a4.json \
  --base-url http://127.0.0.1:8000
```

A5's check walks the relationships of the recorded concepts and of the worst case of each kind of walk the same way,
against the reading of the state files and EVS's recordings:

```bash
uv run python -m scripts.check_a5 data/states/ncit-26.09d data/recordings/evs-26.09d-165.json a5.json \
  --base-url http://127.0.0.1:8000
```

A6's check compares the relationship kinds with the release file's own declarations and D22's list, reading neither
the state nor the builder's code:

```bash
uv run python -m scripts.check_a6 data/ncit/26.09d/Thesaurus.owl a6.json --base-url http://127.0.0.1:8000
```

A16's check compares the two closed lists with the release file's own, and the semantic types outside its list with those
its classes hold, reading neither the state nor the builder's code:

```bash
uv run python -m scripts.check_a16 data/ncit/26.09d/Thesaurus.owl a16.json --base-url http://127.0.0.1:8000
```

A7's check compares the history of every code, and the replacements of all of them in batches, with a reading of the
release file and its history file that shares no code with the builder or the service, timed:

```bash
uv run python -m scripts.check_a7 data/ncit/26.09d/Thesaurus.owl \
  data/ncit/26.09d/subset_cumulative_history_26.09d.zip a7.json --base-url http://127.0.0.1:8000
```

A17's check compares the top concepts, and the pages of parents and children whose items have the most children, with a
count from the state's files, timed:

```bash
uv run python -m scripts.check_a17 data/states/ncit-26.09d a17.json --base-url http://127.0.0.1:8000
```

A8's check asks the search route for concepts by questions drawn from the state's files, holds the share found to fixed
floors and each hit to the files, and times it (the script's docstring has the rule). Start the service with the
state's search index (`--search <directory>`, above):

```bash
uv run python -m scripts.check_a8 data/states/ncit-26.09d a8.json --base-url http://127.0.0.1:8000
```

`scripts.check_a8_filters`, called the same way, holds the narrowed searches to the files: by stage, status, property and
value set. `scripts.check_s1_filters` does the same for the search by meaning, and needs a service that has it.

## Changing to a new release

Bring a new NCI Thesaurus or caDSR export in through a second database beside the one that serves. The old database is
not changed, so you can go back to it. The example goes from `oncospec_full` to a new database `oncospec_26_10d`, with
the release's `Thesaurus.owl` and history file in `data/ncit/26.10d/`, and keeps the caDSR export of 1 July 2026. Leave
out `index-meaning` and `--meaning` if you do not search by meaning.

```sh
uv run oncospec build ncit data/ncit/26.10d/Thesaurus.owl data/states/ncit-26.10d \
  --history data/ncit/26.10d/subset_cumulative_history_26.10d.zip
# The new database, closed to all but the reader before anything is in it:
docker compose exec -T postgres bash -c 'createdb -U "$POSTGRES_USER" oncospec_26_10d && psql -v ON_ERROR_STOP=1 \
  -U "$POSTGRES_USER" -d oncospec_26_10d --set=loader="$POSTGRES_USER" --set=reader="$ONCOSPEC_READER_USER" \
  --set=database=oncospec_26_10d -f /oncospec/reader.sql'
# Load all that is to be served and make it current. Nobody reads this database yet.
PGDATABASE=oncospec_26_10d uv run --env-file .env oncospec load data/states/ncit-26.10d
PGDATABASE=oncospec_26_10d uv run --env-file .env oncospec activate ncit@26.10d
PGDATABASE=oncospec_26_10d uv run --env-file .env oncospec load data/states/cadsr-2026-07-01
PGDATABASE=oncospec_26_10d uv run --env-file .env oncospec activate cadsr@2026-07-01
# The two search indexes; the second takes about 50 minutes:
uv run oncospec index data/states/ncit-26.10d data/search
PGDATABASE=oncospec_26_10d uv run --env-file .env oncospec index-meaning data/states/ncit-26.10d data/model
# A second service, on the new database and another port. Its log must name no release as without an index.
PGDATABASE=oncospec_26_10d uv run --env-file .env oncospec serve --port 8001 --search data/search --meaning data/model
```

In a second terminal, check the new service against the release file itself. Do this at a quiet hour: the two services
share the reader role's connections ([`docs/COMMANDS.md`](docs/COMMANDS.md#changing-to-a-new-release)).

```sh
uv run python -m scripts.compare_release data/ncit/26.10d/Thesaurus.owl http://127.0.0.1:8001 \
  compare-26.10d.json --workers 4
```

It holds for any release. `scripts/check_a4.py`, `check_a5.py`, `check_d5.py` and `compare_recordings.py`, shown above,
compare with EVS's recordings of 26.09d and hold for that release only.

When it ends without a difference, stop both services (Ctrl-C) and start on the new database:

```sh
PGDATABASE=oncospec_26_10d uv run --env-file .env oncospec serve --pages web/build --search data/search \
  --meaning data/model
```

**Going back:** stop the service and start it with `PGDATABASE=oncospec_full` again. Once the new database is trusted,
remove the old one. This cannot be undone.

```sh
docker compose exec -T postgres bash -c 'dropdb -U "$POSTGRES_USER" oncospec_full'
```

The same steps cure a release that was loaded wrongly (build it again into another directory) and are how old releases
go: what you do not load into the new database goes with the old one. Their search files stay in `data/search` until you
remove them, each with its `.sha256`.

## Sources of the specification

- "EVS and caDSR APIs: target state, gaps and serving architecture", NCI Semantic
  Infrastructure Program, assessment by the MCP server project, 7 December 2026.
- The milestone "API harmonization: questions and change requests" of
  [CBIIT/nci-sip-mcp](https://github.com/CBIIT/nci-sip-mcp), which is newer than the brief and
  wins where the two differ.

## Order of work

The milestones and issues on GitHub hold the plan and its progress (D18). In outline:

1. **Foundations.** The local stack, one NCIt release and one registry export built and
   loaded, build time and size measured, and the rules proven on the first two operations.
2. **Terminology.** Concepts, hierarchy, relationships, history, search, completion, value sets.
3. **Registry.** Data elements, their parts, permissible values with concept references
   checked against a named NCIt release, keyword search, usage by exact code, the filter lists.
4. **Bridge.** Usage with descendants, value resolution, alignment, unified lexical search.
5. **Browsing interface**, then the **curator interface**. The first page, a concept with its parents and children,
   starts earlier (D31).
6. **Remaining faces and operations**, then the **cloud version**.

## Licence

The code is licensed under the [Apache License 2.0](LICENSE). Content served from NCI
Thesaurus releases is CC BY 4.0 and carries its attribution (`docs/DECISIONS.md`, D4). So are the committed
fixtures cut from them: `tests/fixtures/ncit/ncit-26.09d-fixture.owl` from `Thesaurus_26.09d.OWL.zip`, and
`tests/fixtures/ncit/subset_cumulative_history_26.09d-fixture.zip` from the release's
`subset_cumulative_history_26.09d.zip` (EVS file server).
