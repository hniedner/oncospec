# Commands

Every command of the project with its explanation. Those needed each time are also in [`AGENTS.md`](../AGENTS.md).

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
- `tests/test_call_counts.py` records how many SQL statements each route sends, over N and 2N rows; a change of a number
  is made in its table `SENT`, where a reviewer sees it.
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
  `--without-maps <id>` (or `ONCOSPEC_WITHOUT_MAPS`, ids separated by commas) leaves a map set out (README).
- A change of the table layout (`store.TERMINOLOGY_LAYOUT`, 6 since the mappings of A10; `store.REGISTRY_LAYOUT`, 7
  since D56) needs the built state loaded again, into a new database; the service answers a state of another layout with 501.
- `uv run oncospec index <state-dir> <directory>` writes the index for the search by words, and
  `uv run --env-file .env oncospec serve --search <directory>` serves it; `--search-processes <1 to 16>` sets how many
  searches run at once (README, "The search index"). Without it every search by words is `/problems/search-not-built`.
- `uv run --env-file .env oncospec index-meaning <state-dir> <model-dir>` makes the index for the search by meaning of
  a loaded state, and `oncospec serve --meaning <model-dir>` serves it. The database needs more memory for it:
  `docker compose -f compose.yaml -f compose.meaning.yaml up --detach --wait` (README, "The search by meaning").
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
- A mutation run needs a database server, or at least a role and a database, that holds nothing of value: a planted
  fault can turn a test away from its own database to the one with the name of `PGUSER`. On 31 December 2026 one
  wrote over the index by meaning of a whole release that way. The tests now refuse that one way
  (`only_databases_of_the_tests` in `tests/conftest.py`); a fault may find another.
- `uv run python scripts/cut_fixture.py <Thesaurus.owl> tests/fixtures/ncit/fixture-codes.txt
  tests/fixtures/ncit/ncit-26.09d-fixture.owl` re-cuts the committed fixture from the 26.09d
  release (the result is byte-identical).
- `uv run python scripts/cut_history_fixture.py <subset_cumulative_history_26.09d.zip>
  tests/fixtures/ncit/fixture-codes.txt tests/fixtures/ncit/subset_cumulative_history_26.09d-fixture.zip` re-cuts
  the committed history fixture (byte-identical).
- `uv run python scripts/cut_cadsr_fixture.py <releasedCDEsXML-OD.zip> tests/fixtures/cadsr/fixture-ids.txt
  <empty-dir>` re-cuts the committed caDSR fixture `tests/fixtures/cadsr/2026-07-01/` from the export of
  1 July 2026 (the result is byte-identical).

## Changing to a new release

The sequence is in the README ("Changing to a new release"). What is behind it:

- `oncospec load` and `oncospec activate` end with one line naming the state, the database, its host and port, and
  what is current there. Without `PGDATABASE=<name>` before the command, the database is the one `.env` names.
- A service opens the search indexes when it starts. A release that was loaded or indexed later is shown but not
  searched until the service is started again.
- The reader role holds 16 connections, and one service takes up to 14 under load. While two services run on one
  server, the one being checked can be refused connections and so can the one that serves. Check at a quiet hour.
- `scripts/compare_release.py` reads `Thesaurus.owl` itself, so it holds for any release. On 26.09d it took 29 minutes
  with four services (a base URL each); one takes longer. `--sample <N> --seed <S>` reads a draw of `N` concepts.
- These hold for release 26.09d only, since they compare with EVS's recordings of it: `scripts/compare_recordings.py`,
  `scripts/check_a4.py`, `scripts/check_a5.py` and `scripts/check_d5.py`. `scripts/compare_registry.py` with the
  committed `tests/fixtures/cadsr/fixture-ids.txt` holds for the export of 1 July 2026 only. On another release or
  export their failures do not show a fault.
