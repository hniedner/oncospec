# pyright: reportAny=false, reportExplicitAny=false
"""A7's check (#48; docs/DECISIONS.md, D5, D6 and D27): a code's history and the replacements of many, through HTTP on
a loaded state, against an independent reading of the release's own files, timed.

Usage: python -m scripts.check_a7 <Thesaurus.owl> <history.zip> <report.json> --base-url URL [--passes N] [--untimed]

The history is read by `reference_history`, whose author had not seen the builder, and the concepts by
`release_reader`; neither shares code with the builder or the service, and no file of the state is read. Against
`oncospec serve` at `--base-url`, serving that release, read pinned, everything is compared once, then a set fixed by
rule is timed.

Compared, over every code that has a row in the file or is a concept of the release, by number:
- `/history`, code by code: `state`, `concept`, `events`, `predecessors` (the merges of the file, read from the code
  that remains), `notIncluded`, and no other member but `license`;
- `:replacements`, `BOUND` codes at a time: `state`, `results`, and no other member but `license`;
- `MIXED`, one batch of a code of the file, the code past the highest number (`not-found`) and keys of no code form
  (`malformed`), and that code's history: 404 `/problems/unknown-concept`.
Each answer is 200 (but that 404), its licence names the release's history file, and a batch's answer is
`Cache-Control: no-store` without `ETag` or `Content-Location`.

Timed, `--passes` times (default 5) on one kept-alive connection: the history of the ten codes with the most rows; of
the codes a merge names twice or more; of those with a merge that the release holds as active; and the batches of the
`BOUND` codes with the most rows, of the `BOUND` concepts with the most annotations, of the first `BOUND` with a
replacement, and of a quarter of these. A failure is a difference, or, unless `--untimed`, a p95 over `LIMIT_MS` (D5)
for either route.

The report gives the machine with its load averages; `rows`; `codes`, those with a row; `without_row`, concepts
without one; `without_concept`, codes with rows alone; `most`, the ten with the most rows and their number; `replaced`,
the codes with a replacement; `twice`, those with more than one; `active`, those the release holds as active;
`retired_survivors`, the replacements it holds as retired; `preceded`, the codes that others were merged into and the
most into one; `compared`, the histories and results compared; `history`
and `replacements`, the timed summary of each route; and every `failures`, each naming the code or the batch. Exit 1 if
there is a failure.
"""

import http
import os
import sys
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast

from scripts import reference_history
from scripts import release_reader
from scripts.check_a3 import PostingClient
from scripts.check_a3 import header_failures
from scripts.check_a4 import command
from scripts.check_a4 import report_head
from scripts.check_a4 import timed_summary
from scripts.check_a4 import walk_all

if TYPE_CHECKING:
    import argparse
    from collections.abc import Sequence
    from pathlib import Path

    from scripts.check_a3 import Answer

LIMIT_MS: Final = 300.0
"""D5's limit for a read, at the 95th percentile."""
BOUND: Final = 100
"""The most keys the contract lets a batch send."""
MALFORMED: Final = ('', 'C0', 'c1', 'NCIT:C1')
_MOST: Final = 10
HISTORY: Final = 'history'
REPLACEMENTS: Final = 'replacements'

type _Body = dict[str, Any]
type _Codes = tuple[str, ...]
type _Read = tuple[str, _Codes]
"""What is asked: the route, `HISTORY` of the one code or `REPLACEMENTS` of all."""


def _number(code: str) -> int:
    return int(code[1:])


class Expected:
    """What the release's files say each route answers."""

    def __init__(self, owl: Path, history: Path) -> None:
        self.release: Final = release_reader.read_release(owl)
        self.rows: Final = reference_history.read_history(history)
        self.codes: Final = sorted(self.rows.keys() | self.release.concepts.keys(), key=_number)
        self.replaced: Final = {
            code: found
            for code in self.codes
            if (found := reference_history.replacements(self.rows.get(code, []), code))
        }
        self.preceded: Final[dict[str, list[tuple[str, str]]]] = {}
        """For each code that another was merged into: the date and code of each such merge, by date, then number."""
        for old, found in self.replaced.items():
            for row in found:
                self.preceded.setdefault(cast('str', row.reference), []).append((row.date, old))
        for merged in self.preceded.values():
            merged.sort(key=lambda entry: (entry[0], _number(entry[1])))
        self.most: Final = sorted(self.rows, key=lambda code: (-len(self.rows[code]), _number(code)))
        self.active: Final = [code for code in self.replaced if self.item(code).get('stage') == 'active']
        self.state: Final = {'terminology': 'ncit', 'version': self.release.version, 'date': self.release.date}

    def item(self, code: str) -> _Body:
        return release_reader.item(self.release, code)

    def history(self, code: str) -> _Body:
        events = [
            {'action': row.action, 'date': row.date}
            | ({} if row.reference is None else {'reference': self.item(row.reference)})
            | ({} if row.text is None else {'referenceText': row.text})
            for row in self.rows.get(code, [])
        ]
        predecessors = [
            {**self.item(old), 'action': 'merge', 'date': date} for date, old in self.preceded.get(code, [])
        ]
        return {
            'state': self.state,
            'concept': self.item(code),
            'events': events,
            'predecessors': predecessors,
            'notIncluded': ['modify'],
        }

    def result(self, key: str) -> _Body:
        if key in MALFORMED:
            return {'key': key, 'outcome': 'malformed'}
        if key not in self.rows and key not in self.release.concepts:
            return {'key': key, 'outcome': 'not-found'}
        merged = [
            {**self.item(cast('str', row.reference)), 'action': row.action, 'date': row.date}
            for row in self.replaced.get(key, [])
        ]
        held = {name: value for name, value in self.item(key).items() if name == 'stage'}
        return {'key': key, 'outcome': 'found', **held, 'replacements': merged}

    def replacements(self, codes: _Codes) -> _Body:
        return {'state': self.state, 'results': [self.result(code) for code in codes]}

    def timed(self) -> list[_Read]:
        """The reads timed, by rule (the module's docstring), each once."""
        twice = [code for code, found in self.replaced.items() if len(found) > 1]
        singles = dict.fromkeys([*self.most[:_MOST], *twice, *self.active])
        merged = tuple(self.replaced)
        concepts = self.release.concepts
        largest = sorted(concepts, key=lambda code: (-len(concepts[code].annotations), _number(code)))
        batches = dict.fromkeys(
            [tuple(self.most[:BOUND]), tuple(largest[:BOUND]), merged[:BOUND], merged[: BOUND // 4]]
        )
        return [*((HISTORY, (code,)) for code in singles), *((REPLACEMENTS, codes) for codes in batches if codes)]


class _Check:
    """One run: the failures, and each route's times."""

    def __init__(self, client: PostingClient, expected: Expected) -> None:
        self.client: Final = client
        self.expected: Final = expected
        self.root: Final = f'/terminology/ncit@{expected.release.version}/concepts'
        self.failures: Final[list[str]] = []
        self.times: Final[dict[str, list[float]]] = {HISTORY: [], REPLACEMENTS: []}

    def send(self, read: _Read) -> Answer:
        route, codes = read
        if route == HISTORY:
            return self.client.send(f'{self.root}/{codes[0]}/history')
        return self.client.send(f'{self.root}:replacements', codes)

    def compare(self, read: _Read) -> None:
        """One read, untimed, against the files."""
        route, codes = read
        where = f'{route} of {codes[0]}' if route == HISTORY else f'{route} of {len(codes)} codes from {codes[0]}'
        answer = self.send(read)
        expected = self.expected.history(codes[0]) if route == HISTORY else self.expected.replacements(codes)
        failures = [] if route == HISTORY else header_failures(answer.headers, refused=False)
        if answer.status != http.HTTPStatus.OK:
            self.failures.append(f'{where}: HTTP {answer.status}')
            return
        body = answer.body() or {}
        named = f'subset_cumulative_history_{self.expected.release.version}.zip'
        if named not in body.pop('license', {}).get('attribution', ''):
            failures.append(f'the licence does not name {named}')
        failures += [
            f'{name} {body.get(name, "absent")!r}, the files give {expected.get(name, "absent")!r}'
            for name in sorted(body.keys() | expected.keys())
            if name not in body or name not in expected or (name != 'results' and body[name] != expected[name])
        ]
        failures += _result_failures(body.get('results', []), expected.get('results', []))
        self.failures.extend(f'{where}: {failure}' for failure in failures)

    def unknown(self) -> None:
        """The code past the highest number and keys of no code form."""
        past = f'C{_number(self.expected.codes[-1]) + 1}'
        self.compare((REPLACEMENTS, (self.expected.codes[0], past, *MALFORMED)))
        answer = self.send((HISTORY, (past,)))
        found = (answer.status, (answer.body() or {}).get('type'))
        if found != (http.HTTPStatus.NOT_FOUND, '/problems/unknown-concept'):
            self.failures.append(f'history of {past}, which the files do not hold: HTTP {found[0]} {found[1]}')

    def timed(self, read: _Read) -> None:
        answer = self.send(read)
        self.times[read[0]].append(answer.seconds)
        if answer.status != http.HTTPStatus.OK:
            self.failures.append(f'{read[0]} of {read[1][0]}, timed: HTTP {answer.status}')

    def judged(self, route: str, *, untimed: bool) -> _Body:
        part = timed_summary(self.times[route])
        if not untimed and part['p95'] > LIMIT_MS:
            self.failures.append(f'{route}: p95 {part["p95"]} ms, over the limit of {LIMIT_MS} ms')
        return part


def _result_failures(results: list[_Body], expected: list[_Body]) -> list[str]:
    if len(results) != len(expected):
        return [f'{len(results)} results for {len(expected)} keys']
    return [
        f'{found!r}, the files give {right!r}' for found, right in zip(results, expected, strict=True) if found != right
    ]


def run(options: argparse.Namespace) -> _Body:
    start = os.getloadavg()  # before this script's own work: reading the files, the comparison
    expected = Expected(cast('Path', options.state_dir), cast('Path', options.cut))  # `command`'s first two arguments
    check = _Check(PostingClient(cast('str', options.base_url)), expected)
    codes = expected.codes
    for code in codes:
        check.compare((HISTORY, (code,)))
    for at in range(0, len(codes), BOUND):
        check.compare((REPLACEMENTS, tuple(codes[at : at + BOUND])))
    check.unknown()
    loads = walk_all(check.client, expected.timed(), (check.compare, check.timed), options.passes)
    replacing = [row for found in expected.replaced.values() for row in found]
    return {
        **report_head(cast('_Body', expected.state), options, (start, *loads), LIMIT_MS),
        'rows': sum(map(len, expected.rows.values())),
        'codes': len(expected.rows),
        'without_row': len(expected.release.concepts.keys() - expected.rows.keys()),
        'without_concept': len(expected.rows.keys() - expected.release.concepts.keys()),
        'most': {code: len(expected.rows[code]) for code in expected.most[:_MOST]},
        'replaced': len(expected.replaced),
        'twice': [code for code, found in expected.replaced.items() if len(found) > 1],
        'active': expected.active,
        'retired_survivors': [expected.item(cast('str', row.reference)).get('stage') for row in replacing].count(
            'retired'
        ),
        'preceded': {'codes': len(expected.preceded), 'most': max(map(len, expected.preceded.values()), default=0)},
        'compared': {'histories': len(codes), 'results': len(codes)},
        'history': check.judged(HISTORY, untimed=options.untimed),
        'replacements': check.judged(REPLACEMENTS, untimed=options.untimed),
        'failures': check.failures,
    }


def main(argv: Sequence[str]) -> int:
    return command(
        "A7's check of the history and the replacements through HTTP.", argv, run, source='owl', second='history'
    )


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
