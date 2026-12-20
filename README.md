# OncoSpec

A local implementation of the target-state API for NCI Thesaurus (EVS) and caDSR content:
terminology, registry, the bridge between them, and the platform functions they share. The
target is the one the NCI SIP MCP project specifies.

**Status:** milestone 0.2, the walking skeleton, is complete: an NCIt release builds into a
content state and loads into PostgreSQL, and `oncospec serve` serves A2, a concept by code, with
the rules it applies tested (cache validators, trace context and cross-origin access among them).
Next is the full 26.09d release, built and measured (M0.3). This is an independent
project; it is not an NCI service and holds no content of its own. Everything it serves is built
from files that EVS and caDSR publish.

## Where things are

- [`spec/operations.yaml`](spec/operations.yaml): the catalogue of target operations, the
  rules for all of them and the stated exceptions. This is the scope.
- [`docs/DECISIONS.md`](docs/DECISIONS.md): what was decided, by whom and why, what is still to
  confirm, and which MCP tools the first version does not serve.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): the parts of the local installation.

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
uv run --env-file .env pytest --cov
uv run oncospec build ncit tests/fixtures/ncit/ncit-26.09d-fixture.owl data/states/ncit-26.09d-fixture
uv run --env-file .env oncospec load data/states/ncit-26.09d-fixture
uv run --env-file .env oncospec activate ncit@26.09d
uv run --env-file .env oncospec serve   # http://127.0.0.1:8000, as the read-only role, until Ctrl-C
```

In a second terminal, a concept read through `current`, the same concept read by its release with the tag of the
first answer, and a browser's preflight (output as run on 2026-12-20, abridged):

```console
$ curl -si http://127.0.0.1:8000/terminology/ncit@current/concepts/C2991
HTTP/1.1 200 OK
content-type: application/json
content-location: /terminology/ncit@26.09d/concepts/C2991
etag: "a3189753073318e4f6e16917711f9ca709cae43ffb909dc3459f50e284476d5d"
cache-control: public, max-age=60
vary: Origin
traceparent: 00-f29b6cff5114026fd5eaa34996b3e86a-77e05ed5e6692800-00

{"state":{"terminology":"ncit","version":"26.09d","date":"September 28, 2026"},"license":{"spdx":"CC-BY-4.0",…
$ curl -si -H 'If-None-Match: "a3189753073318e4f6e16917711f9ca709cae43ffb909dc3459f50e284476d5d"' \
    http://127.0.0.1:8000/terminology/ncit@26.09d/concepts/C2991
HTTP/1.1 304 Not Modified
etag: "a3189753073318e4f6e16917711f9ca709cae43ffb909dc3459f50e284476d5d"
cache-control: public, max-age=86400
vary: Origin
traceparent: 00-ce700242b413f52570159f5e38c41cd5-8331510358ff6365-00
$ curl -si -X OPTIONS -H 'Origin: https://example.org' -H 'Access-Control-Request-Method: GET' \
    -H 'Access-Control-Request-Headers: if-none-match' http://127.0.0.1:8000/terminology/ncit@26.09d/concepts/C2991
HTTP/1.1 200 OK
access-control-allow-origin: *
access-control-allow-methods: GET, HEAD
access-control-max-age: 600
access-control-allow-headers: Accept, Accept-Language, Content-Language, Content-Type, If-None-Match, traceparent, tracestate
traceparent: 00-ead317ba648b8b7d098483ac865c28ea-5cfb8571e876bac6-00
```

The contract the service answers by is served at `/openapi.json` (`spec/openapi.yaml`).

The read-only role is made when the server's volume is first created (`db/init/10-reader.sh`). A volume made before
the role existed lacks it: add the two `ONCOSPEC_READER_*` lines to `.env`, then recreate the volume with
`docker compose down --volumes` and `up` again, and reload the states (the volume holds nothing that is not rebuilt
from the state directories).

The full NCIt 26.09d release does not build yet: the builder stops at C210483, which the release describes by an
`rdf:Description` rather than an `owl:Class`, and writes nothing. Building, loading and measuring the full release is
the next milestone (M0.3). It is also version 26.09d, and the loader refuses another build of a version it holds, so
it goes into a server without the fixture state (a new volume).

## Sources of the specification

- "EVS and caDSR APIs: target state, gaps and serving architecture", NCI Semantic
  Infrastructure Program, assessment by the MCP server project, 7 December 2026.
- The milestone "API harmonization: questions and change requests" of
  [CBIIT/nci-sip-mcp](https://github.com/CBIIT/nci-sip-mcp), which is newer than the brief and
  wins where the two differ.

## Order of work

1. **Foundations.** The local stack, one NCIt release and one registry export built and
   loaded, build time and size measured, and the rules proven on the first two operations.
2. **Terminology.** Concepts, hierarchy, relationships, history, search, completion, value sets.
3. **Registry.** Data elements, their parts, permissible values with concept references
   checked against a named NCIt release, keyword search, usage by exact code, the filter lists.
4. **Bridge.** Usage with descendants, value resolution, alignment, unified lexical search.
5. **Browsing interface**, then the **curator interface**.
6. **Remaining faces and operations**, then the **cloud version**.

## Licence

The code is licensed under the [Apache License 2.0](LICENSE). Content served from NCI
Thesaurus releases is CC BY 4.0 and carries its attribution (`docs/DECISIONS.md`, D4).
