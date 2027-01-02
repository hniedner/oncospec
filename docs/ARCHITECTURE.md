# Architecture

The parts of the local installation.
Decisions and their reasons are in `DECISIONS.md`; this file describes the parts.

## Flow

Content moves left to right, once per content state. A request moves right to left.

```text
source files ──▶ builder ──▶ state store ──▶ read store ──▶ service ──▶ client
(NCIt release,   checks,     immutable       PostgreSQL     FastAPI,
 caDSR export)   precomputes files           schemas        keeps no session
```

## Content states

| Kind | Identity | Example |
|---|---|---|
| Terminology release | terminology and version | `ncit@26.11e` |
| Registry export | registry and the export's date, with the export file's checksum | `cadsr@2026-07-01` |
| Check, planned | one registry export with one terminology release | that export checked against `ncit@26.11e` |
| Overlay, later | a base state with one named set of curator proposals | `ncit@26.11e` with proposal set 3 |

A loaded content state is never changed. Its address is not for ever, though: a corrected build of the same release can
be loaded into a new database and stand at the same address, so every answer is asked for again (D40). The alias `current`
resolves to a named terminology release or registry export, and the response reports which. A registry or bridge
read that names no release is checked against the release that `current` names, and the answer
always names it (D37). A read never includes curator proposals unless the state it
names is an overlay.

## Parts

**Builder.** A command-line build per content state. It validates the source file, writes the
parsed content to the state store with a checksum, and precomputes much of what readers ask for:
the descendants of each concept with shortest-path depth, the members of each value set, and the
data elements that use each concept by role. It runs acceptance checks before it publishes.
Planned, and not built: the completion entries, and the status of every referenced code in each
loaded terminology release. Today a reference is checked when it is read, and related data
elements are worked out at each request (D39).

**State store.** A directory of immutable, checksummed files, one folder per content state.
Every load and every recovery starts from it.

**Read store.** PostgreSQL, one schema per content state, loaded beside its predecessor
(`DECISIONS.md`, D13). A catalogue schema, `oncospec`, lists the loaded states, and a small
table in it names the state that `current` resolves to; changing it makes a state current, and
changing it back is the rollback. A state's schema is `state_<id>`, from its catalogue row. Items and precomputed lists are
tables, read by key and by keyset cursor. Our own search and
completion on PostgreSQL's full-text search are a yardstick for tests and are not served (D34).

**Search index.** One SQLite file of `terminology-semantic-index` for each terminology state, written by `oncospec index`
from the state's names, concepts and associations: the names are searched, and stage, status, property and value set
narrow a search (D45). Its SHA-256 lies beside it (D34). It lies in a folder the service may only read
(`oncospec serve --search`) and is opened, and checked, once at the start.

**Index by meaning.** One schema of the store, `meaning_<id>` beside the state's `state_<id>`, written by `oncospec
index-meaning` with pgvector (D44): a vector for each name and definition, made by a language model that runs in the
process of the command, and for a question in that of the service (`oncospec serve --meaning`). The search takes
connections of its own, for blocking calls in four threads; each question may use two helper processes of the server.
Which model it is and how it is used is one block of settings (`oncospec.model`), and which texts are compared is one
named rule (`oncospec.meaning`): an index records both and is served only with them, so each can be exchanged by making
the indexes anew.

**Service.** One FastAPI process that keeps no session, serving the terminology, registry, bridge and
platform operations of `spec/operations.yaml`. With `--search` it starts further processes that run the
searches by words, four unless told otherwise (D41). Cursors are self-contained. The rules that are
behaviour live here: content state in every response (X1), status codes and problem details
(X2), paging (X4), batch accounting (X5), views (X6), cache validators (X11), the served
OpenAPI contract (X12), request identifiers (X13) and cross-origin headers on terminology
routes (X14). Routes that read caDSR carry a security scheme in the contract that is
switched off locally. Tiers, quotas and compression belong to the cloud phase.

**Interfaces for people, later.** A browsing interface built with `@coding_doc/sveltedt`, sveltekg and
`datatables-backend`, reading the same read store (D7, D20); and a curator interface with its own
PostgreSQL database on the same server. The curator interface writes proposals; it never
writes served content.
A proposal reaches readers only through a build, and only in an overlay state that names the
proposal set.

## What is deliberately absent

- No call from the service to EVS or caDSR at request time.
- No shared database between curation and serving.
- No triple store until the SPARQL face is built.
- No job queue until an operation needs one.
