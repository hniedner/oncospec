# OncoSpec

A local implementation of the target-state API for NCI Thesaurus (EVS) and caDSR content:
terminology, registry, the bridge between them, and the platform functions they share. The
target is the one the NCI SIP MCP project specifies.

**Status:** milestone 0, the walking skeleton: an NCIt release builds into a content state and
loads into PostgreSQL, and `oncospec serve` serves A2, a concept by code. This is an independent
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
or Docker) for the PostgreSQL server in `compose.yaml`.

```sh
uv sync
# The server's credentials and the service's read-only role, in an uncommitted .env that only you can read:
(umask 077 && printf 'PGHOST=127.0.0.1\nPGPORT=54329\nPGUSER=oncospec\nPGDATABASE=oncospec\nPGPASSWORD=%s\n' \
  "$(openssl rand -hex 24)" > .env &&
  printf 'ONCOSPEC_READER_USER=oncospec_reader\nONCOSPEC_READER_PASSWORD=%s\n' "$(openssl rand -hex 24)" >> .env)
docker compose up --detach --wait   # or: podman compose up -d --wait; both read .env
uv run --env-file .env pytest --cov
```

The read-only role is made when the server's volume is first created (`db/init/10-reader.sh`). A volume made before
the role existed lacks it: add the two `ONCOSPEC_READER_*` lines to `.env`, then recreate the volume with
`docker compose down --volumes` and `up` again, and reload the states (the volume holds nothing that is not rebuilt
from the state directories).

Build, load and switch a release (`data/` is not committed):

```sh
uv run oncospec build ncit data/ncit/26.09d/Thesaurus.owl data/states/ncit-26.09d
uv run --env-file .env oncospec load data/states/ncit-26.09d
uv run --env-file .env oncospec activate ncit@26.09d
```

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
