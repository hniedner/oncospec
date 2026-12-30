# pyright: reportAny=false, reportExplicitAny=false
"""The timed check of the top concepts (A17) and of the worst `childCount` page (#113; docs/DECISIONS.md, D5, D6 and
D31): the routes through HTTP on a loaded state, against a count from the state's files.

Usage: python -m scripts.check_a17 <state-dir> <report.json> --base-url URL [--passes N] [--untimed]

The count takes the state's concepts from `concepts.jsonl` and its edges from `parents.jsonl`, a pair of codes once
however many rows name it. It reads neither `reference_queries` nor the builder's or the service's code.

Against `oncospec serve` at `--base-url`, serving the state `<state-dir>`'s manifest names (its terminology and
version, read pinned):

1. The list: the concepts without a row of their own in `parents.jsonl`, by code number, each with its number of
   distinct children. Every page of `/top-concepts` is walked by `next`.
2. The worst page, by rule: over all concepts, their children in pages of 100 by code number, the page whose items have
   the most children together (a tie goes to the lower code number, then the earlier page); the same for a concept's
   parents. A code without a concept counts with the rows that name it as parent. That concept's list is walked up to
   and including the page.

A failure is:
- an answer that is not 200;
- a code missing, not expected, served twice or in the wrong place, or with another `childCount` than the count (none
  for a code without a concept);
- in the list of top concepts, a page whose `total` is not the count's, `nextCursor` not agreeing with `next`, or
  another number of pages than its codes need;
- a worst page's list that ends before the page;
- unless `--untimed`, the p95 of the timed requests of the list's pages, or of either worst page, over `LIMIT_MS`.

The report gives the machine with its load averages; the state, the passes, whether timed and the limit;
`top_concepts`, with `total`, `pages` walked, `first_ms` (the first, untimed request of the list, on which the service
may have to search: information, not a failure) and the timed summary; `most_children_together` and
`most_parents_together`, each with `code`, `page` (from 0), `children` and the timed summary; and every `failures`.
Exit 1 if there is a failure.
"""

import http
import json
import math
import os
import sys
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast

from scripts.check_a4 import LIMIT_MS
from scripts.check_a4 import Client
from scripts.check_a4 import command
from scripts.check_a4 import report_head
from scripts.check_a4 import timed_summary
from scripts.check_a4 import walk_all
from scripts.check_a4 import walk_list
from scripts.check_a6 import list_failures

if TYPE_CHECKING:
    import argparse
    from collections.abc import Iterator
    from collections.abc import Sequence
    from pathlib import Path

_PAGE: Final = 100
_TOPS: Final = 'top concepts'

type _Links = dict[str, set[str]]
type _Worst = tuple[str, int, int]
"""A page: the concept whose list it is of, the page from 0, and the children its items have together."""


def _number(code: str) -> int:
    return int(code[1:])


def _lines(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(encoding='utf-8') as lines:
        for line in lines:
            yield json.loads(line)


class _Count:
    """The state's concepts and edges, counted from its files."""

    def __init__(self, state_dir: Path) -> None:
        self.concepts: Final = frozenset(row['code'] for row in _lines(state_dir / 'concepts.jsonl'))
        self.above: Final[_Links] = {}
        self.below: Final[_Links] = {}
        for row in _lines(state_dir / 'parents.jsonl'):
            self.above.setdefault(row['code'], set()).add(row['parent'])
            self.below.setdefault(row['parent'], set()).add(row['code'])

    def items(self, codes: Sequence[str]) -> list[dict[str, Any]]:
        """What an answer's items of `codes` must hold."""
        return [
            {'code': code, **({'childCount': len(self.below.get(code, ()))} if code in self.concepts else {})}
            for code in codes
        ]

    def tops(self) -> list[str]:
        return sorted(self.concepts - self.above.keys(), key=_number)

    def worst(self, links: _Links) -> _Worst:
        """Of the lists `links` gives the concepts, the page whose items have the most children together."""
        pages = (
            (code, page, sum(len(self.below.get(near, ())) for near in ordered[page * _PAGE : (page + 1) * _PAGE]))
            for code in sorted(self.concepts & links.keys(), key=_number)
            for ordered in (sorted(links[code], key=_number),)
            for page in range(math.ceil(len(ordered) / _PAGE))
        )
        return max(pages, key=lambda page: page[2])  # the first of equals: the lower code, then the earlier page


def _served(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The served items, as far as they are compared."""
    return [{key: item[key] for key in ('code', 'childCount') if key in item} for item in items]


def _page_failures(answers: list[dict[str, Any]], total: int) -> list[str]:
    """Failures of the walked list of top concepts in its `total`, its cursors and its end."""
    failures: list[str] = []
    for number, answer in enumerate(answers, 1):
        if answer['total'] != total:
            failures.append(f'{_TOPS}: total {answer["total"]}, expected {total}, page {number}')
        if (answer['next'] is None) != (answer['nextCursor'] is None):
            failures.append(f'{_TOPS}: nextCursor does not agree with next, page {number}')
    needed = max(1, math.ceil(total / _PAGE))
    if len(answers) != needed:
        failures.append(f'{_TOPS}: {len(answers)} pages, expected {needed}')
    return failures


class _Check:
    """The requests of one run: their failures, the list's first request and pages, and the timed requests."""

    def __init__(self, client: Client, root: str, count: _Count) -> None:
        self.client: Final = client
        self.root: Final = root
        self.count: Final = count
        self.tops: Final = count.tops()
        self.worst: Final = {'children': count.worst(count.below), 'parents': count.worst(count.above)}
        self.failures: Final[list[str]] = []
        self.first_ms: float | None = None
        self.pages: int | None = None
        self.paths: Final[dict[str, str]] = {}  # the worst page's, as the walk to it was told
        self.times: Final[dict[str, list[float]]] = {name: [] for name in (_TOPS, *self.worst)}

    def warm(self, name: str) -> None:
        """The untimed walk of one of the three, compared."""
        if name == _TOPS:
            self._warm_tops()
        else:
            self._warm_worst(name)

    def _warm_tops(self) -> None:
        answers, timed, failure = walk_list(self.client, f'{self.root}/top-concepts', _TOPS)
        if timed:
            self.first_ms = round(timed[0][0] * 1000, 2)
        if answers is None:
            self.failures.append(str(failure))
            return
        self.pages = len(answers)
        served = _served([item for answer in answers for item in answer['topConcepts']])
        self.failures.extend(list_failures(_TOPS, served, self.count.items(self.tops)))
        self.failures.extend(_page_failures(answers, len(self.tops)))

    def _warm_worst(self, direction: str) -> None:
        code, page, _ = self.worst[direction]
        name = f'{direction} of {code}'
        path: str | None = f'{self.root}/concepts/{code}/{direction}'
        served: list[dict[str, Any]] = []
        for number in range(page + 1):
            if path is None:
                self.failures.append(f'{name}: ends before page {page}')
                break
            status, body, _ = self.client.get(path)
            if status != http.HTTPStatus.OK:
                self.failures.append(f'{name}: HTTP {status} for {path}')
                return
            served += body[direction]
            if number == page:
                self.paths[direction] = path
            path = body['next']
        links = self.count.below if direction == 'children' else self.count.above
        expected = self.count.items(sorted(links[code], key=_number)[: (page + 1) * _PAGE])
        self.failures.extend(list_failures(name, _served(served), expected))

    def timed(self, name: str) -> None:
        if name == _TOPS:
            _, timed, failure = walk_list(self.client, f'{self.root}/top-concepts', _TOPS)
            self.times[name].extend(seconds for seconds, _ in timed)
            if failure is not None:
                self.failures.append(failure)
        elif path := self.paths.get(name):
            status, _, seconds = self.client.get(path)
            self.times[name].append(seconds)
            if status != http.HTTPStatus.OK:
                self.failures.append(f'{name} of {self.worst[name][0]}: HTTP {status} for {path}')

    def judged(self, label: str, name: str, *, untimed: bool) -> dict[str, Any]:
        """The timed summary of one of the three; a p95 over the limit is a failure named by `label`."""
        part = timed_summary(self.times[name])
        if not untimed and part['n'] and part['p95'] > LIMIT_MS:
            self.failures.append(f'{label}: p95 {part["p95"]} ms, over the limit of {LIMIT_MS} ms')
        return part

    def worst_report(self, direction: str, *, untimed: bool) -> dict[str, Any]:
        code, page, children = self.worst[direction]
        label = f'{direction} of {code}, page {page}'
        return {'code': code, 'page': page, 'children': children, **self.judged(label, direction, untimed=untimed)}


def run(options: argparse.Namespace) -> dict[str, Any]:
    start = os.getloadavg()  # before this script's own work: reading the files, the warm-up
    state_dir = cast('Path', options.state_dir)
    manifest = json.loads((state_dir / 'manifest.json').read_text(encoding='utf-8'))
    root = f'/terminology/{manifest["terminology"]}@{manifest["version"]}'
    check = _Check(Client(cast('str', options.base_url)), root, _Count(state_dir))
    loads = walk_all(check.client, [_TOPS, *check.worst], (check.warm, check.timed), options.passes)
    return {
        **report_head(manifest, options, (start, *loads), LIMIT_MS),
        'top_concepts': {
            'total': len(check.tops),
            'pages': check.pages,
            'first_ms': check.first_ms,
            **check.judged(_TOPS, _TOPS, untimed=options.untimed),
        },
        **{
            f'most_{direction}_together': check.worst_report(direction, untimed=options.untimed)
            for direction in check.worst
        },
        'failures': check.failures,
    }


def main(argv: Sequence[str]) -> int:
    return command(
        'The check of the top concepts and the worst childCount page through HTTP (D5).', argv, run, second=None
    )


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
