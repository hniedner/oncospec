# pyright: reportAny=false, reportExplicitAny=false
"""A4's check for parents and children (#35; docs/DECISIONS.md, D5 and D6): the two routes through HTTP on a loaded
state, against the reference reading and EVS's recordings, timed.

Usage: python -m scripts.check_a4 <state-dir> <cut.json> <report.json> --base-url URL [--passes N] [--untimed]

Against `oncospec serve` at `--base-url`, serving the state `<state-dir>`'s manifest names (its terminology and
version, read pinned). The set of concepts is fixed by rule, from the files, before anything is timed:

1. the codes of `<cut.json>` (`scripts/cut_recordings.py`) that the state has a concept for;
2. the ten concepts of the state with the most children, and the ten with the most parents (counted in
   `parents.jsonl` as distinct related codes; a tie goes to the lower code number).

For each concept, both lists are walked from the first page by `next` to the end: once to warm up and compare,
untimed, then `--passes` times (default 5), each page timed (`time.perf_counter`) on one kept-alive connection.

A failure is:
- an answer that is not 200;
- a page that is not the reference's page after the same code (`reference_queries.Reference.parents`/`children`,
  limit 100): the items' codes and edges, each item's summary (A2's projection of the reference's document, or `code`
  and `edges` alone where it has none), the total, and `nextCursor` agreeing with `next`;
- a walk that repeats a code or does not hold the total;
- for a recorded concept whose recording holds `parents` or `children`: our parents as (code, defining) pairs, one per
  edge, that are not the recorded pairs (a recorded pair without `defining` reads as false), or our children's codes
  that are not the recorded children's;
- unless `--untimed`, a list (parents or children) whose pages' p95 is over `LIMIT_MS` (D5).

The report gives `lists`, per list (`parents`, `children`), the pages timed (`n`) and their p50, p95, p99 and max in
milliseconds (the nearest-rank percentile of `scripts.reports`), and `recorded`, the number of recorded concepts
compared; `most_children` and `most_parents`, rule 2's ten each with their `total` and `pages`; the machine with its
load averages (1, 5 and 15 minutes) at the start, before the timed passes (every list is warmed up first) and after
them; and every `failures`, each naming the concept and the list. Exit 1 if there is one. Nothing here changes the set,
the page size or the limit to pass.
"""

from typing import TYPE_CHECKING
from typing import Final

if TYPE_CHECKING:
    from collections.abc import Sequence

LIMIT_MS: Final = 300.0
"""D5's limit for an A4 page, at the 95th percentile."""


def main(argv: Sequence[str]) -> int:
    """Not implemented yet (#35)."""
    del argv
    raise NotImplementedError
