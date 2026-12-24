# pyright: reportAny=false, reportExplicitAny=false
"""A5's check (#38; docs/DECISIONS.md, D5 and D6): the relationships route through HTTP on a loaded state, against
the reference reading and EVS's recordings, timed.

Usage: python -m scripts.check_a5 <state-dir> <cut.json> <report.json> --base-url URL [--passes N] [--untimed]

Against `oncospec serve` at `--base-url`, serving the state `<state-dir>`'s manifest names, read pinned. Each walk is
a concept and its filters, `kind` and `direction` (None for none), fixed by rule from the files before anything is
timed; a walk the rules give twice is walked once:

1. for each code of `<cut.json>` the state has a concept for: unfiltered, and each direction alone;
2. the worst cases, each the concept of the state with the most rows, ties going to the lower code number:
   - `incoming`: incoming rows of every kind, walked with `direction=incoming`;
   - `incoming roles`: incoming role rows, walked with `direction=incoming` and that concept's most frequent incoming
     role as `kind` (a tie goes to the lower kind number);
   - `outgoing`: outgoing rows of every kind, walked with `direction=outgoing`;
   - `outgoing roles`: outgoing role rows, walked with `direction=outgoing` and its most frequent outgoing role as
     `kind`;
   - `all`: rows over both directions and every kind, walked with no filter.

Each walk goes by `next` from the first page to its end (`check_a4.walk_list`, which stops a `next` that goes on past
its total's pages), once to warm up and compare, untimed, then `--passes` times (default 5), each page timed
(`time.perf_counter`) on one kept-alive connection (`check_a4.Client`).

A failure is:
- an answer that is not 200;
- a page that is not the reference's page after the same key (`reference_queries.Reference.relationships` with the
  walk's filters, limit 100): each item's direction, kind code and type, the other end's summary
  (`hierarchy.item_summary` of the reference's document), a role's `in`, `expression` and `nesting`; the total; and
  `nextCursor` agreeing with `next`, which keeps the walk's filters (`?kind=...&direction=...&cursor=...`, each only
  where given);
- a walk that repeats a row or does not hold the total;
- for a recorded concept, from its unfiltered walk, where its recording holds the field:
  - `associations`: our outgoing associations as a set of (kind, other) are not the recording's (`code`,
    `relatedCode`), read as `compare_recordings` reads them (an entry EVS computes, qualified `computed`, left out);
  - `inverseAssociations`: our incoming associations, the same way;
  - `inverseRoles`: our incoming roles, the same way;
  - `roles`: our outgoing roles as (kind, other) that the recording does not hold (EVS's roles are own and inherited,
    so ours must be a subset);
- unless `--untimed`, the p95 over all walks' timed pages over `LIMIT_MS` (D5), and each worst case's own pages' p95
  over it apart: a miss there is a miss although the whole passes.

The report gives:
- `all`: the timed summary (`n`, p50, p95, p99, max in milliseconds) over every walk's pages;
- `worst`: per case (`incoming`, `incoming roles`, `outgoing`, `outgoing roles`, `all`), flat: the `code`, `kind`
  and `direction` walked, `total`, `pages` and its timed summary;
- `recorded`: per compared field (`associations`, `inverseAssociations`, `inverseRoles`, `roles`), the number of
  recorded concepts compared; an entry EVS computes is left out of each field, `roles` included;
- `roles_exact`: for each recorded concept whose recording holds `roles`, EVS's roles against
  `Reference.inherited_roles` (own and every ancestor's): `equal`, the number of concepts where they are the same, and
  `differences`, per concept that differs, `{code, evs_only, ours_only}` with the pairs as `[kind, other]`.
  This is information, not a failure (#38, the advisor's second change);
- the machine with its load averages (1, 5 and 15 minutes) at the start, before the timed passes and after them;
- every `failures`, each naming the concept.

Exit 1 if there is a failure. Nothing here changes the set, the page size or the limit to pass.
"""

from typing import TYPE_CHECKING
from typing import Final

if TYPE_CHECKING:
    from collections.abc import Sequence

LIMIT_MS: Final = 300.0
"""D5's limit for a page, at the 95th percentile."""


def main(argv: Sequence[str]) -> int:
    """Not implemented yet (#38)."""
    del argv
    raise NotImplementedError
