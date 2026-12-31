# AGENTS.md · OncoSpec

Rules for every agent and harness working in this repository. The owner's global standards apply as well; this file
adds only what is specific to the project: a local implementation of the target-state API for NCI Thesaurus and caDSR
content. Scope: `spec/operations.yaml`. Decisions: `docs/DECISIONS.md`. Parts: `docs/ARCHITECTURE.md`. Every command
with its explanation: [`docs/COMMANDS.md`](docs/COMMANDS.md).

## Roles (owner, 2026-12-19; D7)
- **Coordinator** (`oncospec-coordinator`): manages the implementation. It plans, builds and decides in its own
  context, and delegates only work that needs little of that context.
- **Advisor** (`oncospec-advisor`): reviews each plan before it is built on and each finished milestone before it merges,
  gives a second opinion, and breaks ties. Where the two disagree the advisor decides; the owner can overrule either.

## Scope rules
- An operation is built only when the catalogue lists it with `scope: in`. Changing a scope value is the owner's
  decision and gets an entry in `docs/DECISIONS.md`.
- The catalogue follows the harmonization milestone of `CBIIT/nci-sip-mcp`. Read that tracker with `gh`; local checkouts
  of that repository may be stale. Never write to that repository or its tracker from here.
- Serve only what a source file contains. No field is invented, defaulted or backfilled. What the source lacks is
  reported as absent.
- Anything this project computes itself (matching, search by meaning) says so in every answer and names its model version.

## Hard rules
- Content comes from published files only. No test and no build calls the live EVS or caDSR APIs. A live call for any
  other purpose needs the owner's approval first.
- Licensed content (ICD-O, MedDRA) and secrets are never committed. The one exception: MedDRA-coded rows that come from
  caDSR's public export may be (owner, 2026-12-24; D25).
- A published content state is never changed. A correction is a new build.
- Never signal a process you did not start.

## Working
- Standard tooling, no custom solution where a standard one does the job. Every test states a behaviour and is shown to
  fail when that behaviour is broken; line and branch coverage stay above 95 % without padding; no flaky test.
- Work is tracked in GitHub milestones and issues (D18): a milestone's plan is its issues, the advisor reviews them before
  building starts, and a pull request closes its issues with `Closes #n`. Keep the `blocked` label current; minor findings
  go on a theme-list issue.
- The check for an operation is the conformance suite and the content comparison of D6.

## Commands needed each time
- `uv sync`, once per clone `uv run pre-commit install`; `uv run pre-commit run --all-files` is every static check of CI.
- `CONTAINER_CONNECTION=oncospec-vm podman compose up -d --wait` starts the PostgreSQL that the tests need; its variables
  are in the uncommitted `.env`.
- `uv run --env-file .env pytest --cov` runs the tests.
- In `web/`: `npm ci --ignore-scripts`, `npm run static`, `npm run test`, `npm run build`, then
  `uv run --env-file ../.env npm run test:browser`.
- Mutation testing runs before a pull request that changes `src/` or `scripts/` merges, and a timeout is never read as a
  kill (how: `docs/COMMANDS.md`). GitHub keeps one waiting run and cancels it when another is started.
- Two traps: `scripts/drop_test_databases.sh` runs only while no test or mutation run is in progress, and `oncospec serve`
  connects as the reader role, never as the loader's `PGUSER`.
