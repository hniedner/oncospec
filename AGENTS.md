# AGENTS.md · OncoSpec

Rules for every agent and harness working in this repository. The owner's global standards
apply as well; this file adds only what is specific to the project.

## What this project is

A local implementation of the target-state API for NCI Thesaurus and caDSR content. Scope:
`spec/operations.yaml`. Decisions: `docs/DECISIONS.md`. Parts: `docs/ARCHITECTURE.md`.

## Roles

Set by the owner on 2026-12-19 (`docs/DECISIONS.md`, D7).

- **Coordinator** (`oncospec-coordinator`): manages the implementation. It plans, builds and
  decides in its own context, and delegates only work that needs little of that context.
- **Advisor** (`oncospec-advisor`): reviews each plan before it is built on and each finished
  milestone before it merges, gives a second opinion, and breaks ties. Where the two disagree
  the advisor decides; the owner can overrule either.

## Quality bar

- Production code, tests and documentation of release quality. Standard tooling and
  industry practice; no custom solution where a standard one does the job. Simple but
  effective wins (KISS, DRY).
- Line and branch coverage above 95 %, without padding: every test states a behaviour.
- No flaky test. Every test is shown to fail when the behaviour it claims to check is broken.

## Scope rules

- An operation is built only when the catalogue lists it with `scope: in`. Changing a scope
  value is the owner's decision and gets an entry in `docs/DECISIONS.md`.
- The catalogue follows the harmonization milestone of `CBIIT/nci-sip-mcp`. Read that tracker
  with `gh`; local checkouts of that repository may be stale. Never write to that repository
  or its tracker from here.
- Serve only what a source file contains. No field is invented, defaulted or backfilled. What
  the source lacks is reported as absent.
- Anything this project computes itself (matching, search by meaning) says so in every answer
  and names its model version.

## Hard rules

- Content comes from published files only. No test and no build calls the live EVS or caDSR
  APIs. A live call for any other purpose needs the owner's approval first.
- Licensed content (ICD-O, MedDRA) and secrets are never committed. The one exception: MedDRA-coded rows that come
  from caDSR's public export may be (owner, 2026-12-24; `docs/DECISIONS.md`, D25).
- A published content state is never changed. A correction is a new build.
- Never signal a process you did not start.

## Working

- Work is tracked in the GitHub milestones and issues of `hniedner/oncospec` (`docs/DECISIONS.md`, D18): the plan
  of a milestone is its issues, the advisor reviews them before building starts, and a pull request closes its
  issues with `Closes #n`. Keep the `blocked` label current, and put minor findings on a theme-list issue.
- Write the failing test first, see it fail for the stated reason, then make it pass.
- The check for an operation is the conformance suite and the content comparison described in
  `docs/DECISIONS.md` (D6).
- Commands:
  - `uv sync` installs the tools; `uv run pre-commit install` once per clone installs the
    pre-commit and commit-msg hooks.
  - `uv run pre-commit run --all-files` runs every check CI's `pre-commit` job runs: ruff
    (format and lint, with complexity and function length), basedpyright, vulture (dead code),
    pylint (duplicate code; module length: 800 lines in `src/` and `scripts/`, 2,000 in `tests/`),
    the lock check, actionlint, zizmor and the file checks. Their limits are in `pyproject.toml`.
  - `uv audit --locked` checks the locked packages against the OSV advisory database, as the
    daily `Audit` workflow does.
  - `CONTAINER_CONNECTION=oncospec-vm podman compose up -d --wait` starts the local PostgreSQL
    from `compose.yaml` (CI runs `docker compose up --detach --wait`); its libpq variables are in
    the uncommitted `.env` (README, "Run it locally"). The tests need it and fail without it.
  - `uv run --env-file .env pytest --cov` runs the tests with branch coverage (at least 95 %); CI also runs
    `uv run diff-cover coverage.xml --compare-branch=<base> --fail-under=95` on a pull request.
  - `uv run --env-file .env mutmut run`, then `uv run mutmut results`: stock mutation testing of `src/` and
    `scripts/`, run before a pull request that changes them merges; its survivors are triaged
    in the pull request. It forks each mutant from a fork server (`process_isolation` in
    `pyproject.toml`). Forked instead from mutmut's own process (the default), which has run the
    suite, a mutant that passes every test hangs and is reported as a timeout. A timeout is never read as a kill: it
    is classified by plain pytest in mutmut's copy (`cd mutants && MUTANT_UNDER_TEST=<name> PYTHONPATH=$PWD/src uv run
    --env-file ../.env pytest -x -q`; without `PYTHONPATH` the editable install's `src/` is imported, not the mutant's).
  - `gh workflow run mutmut.yml -f ref=<ref> -f patterns='<pattern> ...' -f parts=16` runs the same on GitHub's
    runners (`.github/workflows/mutmut.yml`): the selected mutants (empty patterns: all) are dealt out by name to the
    parts by `scripts/mutmut_parts.py`, at most 8 at once, each with its own PostgreSQL. Its summary counts each status
    and lists every survived, timeout and suspicious mutant (a mutant that breaks a fixture shows as suspicious, to be
    classified by plain pytest as above). It fails unless every selected mutant has a result, every part has one, and
    each part generated exactly the mutants the selection was drawn from.
  - `uv run oncospec build ncit <Thesaurus.owl> <state-dir> --history <subset_cumulative_history_<v>.zip>` (or
    `--without-history`) builds an NCIt content state from a release file and its history file;
    `uv run --env-file .env oncospec load <state-dir>` loads it, and
    `uv run --env-file .env oncospec activate ncit@<version>` makes it current.
  - `uv run oncospec build cadsr <releasedCDEsXML-OD.zip> <state-dir>` builds a caDSR registry state from the
    public XML export; `oncospec load` and `oncospec activate cadsr@<version>` load it and make it current.
  - `uv run --env-file .env oncospec serve` serves the loaded states at http://127.0.0.1:8000 as the reader role
    (`ONCOSPEC_READER_USER`, `ONCOSPEC_READER_PASSWORD` in `.env`; never the loader's `PGUSER`).
  - The web pages (`web/`, Node 26 or later), in `web/`: `npm ci --ignore-scripts` installs the locked packages (no
    install script runs) and `npm run build` builds the pages into `web/build`, which
    `uv run --env-file .env oncospec serve --pages web/build`, in the repository's root, serves beside the API.
  - Their checks, in `web/`, as CI's `web` job runs them: `npm run static` (format, lint, types), `npm run test` (unit
    tests, coverage at least 95 %) and, on the built pages, `uv run --env-file ../.env npm run test:browser` in
    Chromium, Firefox and WebKit (`npx --no-install playwright install` once installs the three). It serves two small
    releases of its own (`tests/web_service.py`), so no state needs to be loaded.
  - Each test makes a database `oncospec_test_<pid>_<hex>` (and the service and role tests a role
    `oncospec_test_role_<hex>`) and drops it; what a killed run left behind (mutmut kills mutants
    on timeout) is dropped, only while no test or mutmut run is in progress, by
    `scripts/drop_test_databases.sh`.
  - `uv run python scripts/cut_fixture.py <Thesaurus.owl> tests/fixtures/ncit/fixture-codes.txt
    tests/fixtures/ncit/ncit-26.09d-fixture.owl` re-cuts the committed fixture from the 26.09d
    release (the result is byte-identical).
  - `uv run python scripts/cut_history_fixture.py <subset_cumulative_history_26.09d.zip>
    tests/fixtures/ncit/fixture-codes.txt tests/fixtures/ncit/subset_cumulative_history_26.09d-fixture.zip` re-cuts
    the committed history fixture (byte-identical).
  - `uv run python scripts/cut_cadsr_fixture.py <releasedCDEsXML-OD.zip> tests/fixtures/cadsr/fixture-ids.txt
    <empty-dir>` re-cuts the committed caDSR fixture `tests/fixtures/cadsr/2026-07-01/` from the export of
    1 July 2026 (the result is byte-identical).
