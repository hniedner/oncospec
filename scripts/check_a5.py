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
  (`check_a4.reference_item` of the reference's document, with `active` read apart from the service's), a role's
  `in`, `expression` and `nesting`; the total; and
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

from collections import Counter
import json
import os
import sys
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast

from oncospec.service.hierarchy import PAGE
from scripts.check_a4 import Client
from scripts.check_a4 import command
from scripts.check_a4 import reference_item
from scripts.check_a4 import report_head
from scripts.check_a4 import timed_summary
from scripts.check_a4 import walk_all
from scripts.check_a4 import walk_list
from scripts.reference_queries import Reference

if TYPE_CHECKING:
    import argparse
    from collections.abc import Iterator
    from collections.abc import Sequence
    from pathlib import Path

    from oncospec.queries import Direction
    from oncospec.queries import RelationshipPage

LIMIT_MS: Final = 300.0
"""D5's limit for a page, at the 95th percentile."""

NAME: Final = 'relationships'
CASES: Final = ('incoming', 'incoming roles', 'outgoing', 'outgoing roles', 'all')
FIELDS: Final = ('associations', 'inverseAssociations', 'inverseRoles', 'roles')

type _Walk = tuple[str, str | None, str | None]
"""A walk: the concept, its `kind` and its `direction` (None for none)."""
type _Pair = tuple[str, str]


def _number(code: str) -> int:
    return int(code[1:])


def _lines(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(encoding='utf-8') as lines:
        for line in lines:
            yield json.loads(line)


def _top(count: Counter[str], allowed: frozenset[str] | None = None) -> str | None:
    """The code with the highest count (of those `allowed`), a tie to the lower number."""
    ranked = sorted(
        ((code, total) for code, total in count.items() if allowed is None or code in allowed),
        key=lambda item: (-item[1], _number(item[0])),
    )
    return ranked[0][0] if ranked else None


def _counts(state_dir: Path) -> tuple[dict[str, Counter[str]], dict[tuple[str, str], Counter[str]]]:
    """Per worst case, the rows of each concept; per (direction, concept), its roles by kind."""
    rows: dict[str, Counter[str]] = {case: Counter() for case in CASES}
    kinds: dict[tuple[str, str], Counter[str]] = {}
    for table, kind_field, is_role in (('roles', 'role', True), ('associations', 'association', False)):
        for row in _lines(state_dir / f'{table}.jsonl'):
            code, target, kind = row['code'], row['target'], row[kind_field]
            rows['outgoing'][code] += 1
            rows['incoming'][target] += 1
            rows['all'].update((code, target))
            if is_role:
                rows['outgoing roles'][code] += 1
                rows['incoming roles'][target] += 1
                kinds.setdefault(('outgoing', code), Counter())[kind] += 1
                kinds.setdefault(('incoming', target), Counter())[kind] += 1
    return rows, kinds


def worst_walks(state_dir: Path, concepts: frozenset[str]) -> dict[str, _Walk]:
    """Rule 2: each worst case's walk, from the rows of `roles.jsonl` and `associations.jsonl`."""
    rows, kinds = _counts(state_dir)
    walks: dict[str, _Walk] = {}
    for case in CASES:
        code = _top(rows[case], concepts)
        if code is None:
            continue
        direction = None if case == 'all' else case.split()[0]
        kind = _top(kinds[cast('str', direction), code]) if case.endswith('roles') else None
        walks[case] = (code, kind, direction)
    return walks


def _query(walk: _Walk) -> str:
    _, kind, direction = walk
    return ''.join(f'{name}={value}&' for name, value in (('kind', kind), ('direction', direction)) if value)


def _path(root: str, walk: _Walk) -> str:
    query = _query(walk)
    return f'{root}/{walk[0]}/{NAME}' + (f'?{query[:-1]}' if query else '')


def _expected(page: RelationshipPage) -> list[dict[str, Any]]:
    return [
        {
            'direction': row.direction,
            'kind': {'code': row.kind, 'type': row.type},
            'concept': reference_item(row.other, row.document),
            **(row.place or {}),
        }
        for row in page.relationships
    ]


def _row(item: dict[str, Any]) -> str:
    return json.dumps(
        [
            item['direction'],
            item['kind']['code'],
            item['concept']['code'],
            item.get('in'),
            item.get('expression'),
            item.get('nesting'),
        ],
        separators=(',', ':'),
    )


def _page_failures(answer: dict[str, Any], page: RelationshipPage, walk: _Walk, where: str) -> list[str]:
    """Failures of one page against the reference's page after the same key."""
    failures: list[str] = []
    if answer[NAME] != _expected(page):
        failures.append(f'{where}: the items differ from the reference')
    if answer['total'] != page.total:
        failures.append(f'{where}: total {answer["total"]}, the reference {page.total}')
    cursor, following = answer['nextCursor'], answer['next']
    kept = f'?{_query(walk)}cursor={cursor}'
    if (cursor is None) != (following is None) or (cursor is not None and not following.endswith(kept)):
        failures.append(f'{where}: nextCursor does not agree with next')
    return failures


def _compared(answers: list[Any], walk: _Walk, reference: Reference) -> list[str]:
    """Failures of one walked list against the reference's pages, and of the walk itself."""
    code, kind, direction = walk
    where = f'{NAME} of {code} ({_query(walk) or "unfiltered"})'
    failures: list[str] = []
    after: tuple[str, str, str, str, str] | None = None
    for number, answer in enumerate(answers):
        page = reference.relationships(
            code, kind=kind, direction=cast('Direction | None', direction), after=after, limit=PAGE
        )
        failures.extend(_page_failures(answer, page, walk, f'{where}, page {number + 1}'))
        after = page.after
    served = [_row(item) for answer in answers for item in answer[NAME]]
    if len(served) != len(set(served)):
        failures.append(f'{where}: a row is served twice')
    if len(served) != answers[0]['total']:
        failures.append(f'{where}: {len(served)} served, total {answers[0]["total"]}')
    return failures


def _theirs(entries: list[dict[str, Any]]) -> set[_Pair]:
    """A recorded field's (code, relatedCode) pairs, without those EVS computed (as `compare_recordings` reads them)."""
    return {
        (entry['code'], entry['relatedCode'])
        for entry in entries
        if not any(qualifier.get('type') == 'computed' for qualifier in entry.get('qualifiers', []))
    }


def _ours(items: list[dict[str, Any]], direction: str, kind_type: str) -> set[_Pair]:
    return {
        (item['kind']['code'], item['concept']['code'])
        for item in items
        if item['direction'] == direction and item['kind']['type'] == kind_type
    }


_OURS: Final = {
    'associations': ('outgoing', 'association'),
    'inverseAssociations': ('incoming', 'association'),
    'inverseRoles': ('incoming', 'role'),
    'roles': ('outgoing', 'role'),
}


class _Check:
    """The walks of one run: their failures, the recordings compared, the timed pages and each walk's size."""

    def __init__(self, client: Client, root: str, reference: Reference, recordings: dict[str, Any]) -> None:
        self.client: Final = client
        self.root: Final = root
        self.reference: Final = reference
        self.recordings: Final = recordings
        self.failures: Final[list[str]] = []
        self.recorded: Final[dict[str, int]] = dict.fromkeys(FIELDS, 0)
        self.exact: Final[dict[str, Any]] = {'equal': 0, 'differences': []}
        self.times: Final[dict[_Walk, list[float]]] = {}
        self.walked: Final[dict[_Walk, tuple[int, int]]] = {}

    def warm(self, walk: _Walk) -> None:
        """The untimed walk: compared with the reference and, unfiltered, with the recording."""
        answers, _, failure = walk_list(self.client, _path(self.root, walk), NAME)
        if answers is None:
            self.failures.append(f'{walk[0]} {failure}')
            return
        self.walked[walk] = (answers[0]['total'], len(answers))
        self.failures.extend(_compared(answers, walk, self.reference))
        body = self.recordings.get(walk[0], {}).get('body', {})
        if walk[1:] == (None, None):
            self.record(walk[0], [item for answer in answers for item in answer[NAME]], body)

    def record(self, code: str, items: list[dict[str, Any]], body: dict[str, Any]) -> None:
        """The recorded fields against our rows, and EVS's roles against the own and inherited ones."""
        for field in FIELDS:
            if field not in body:
                continue
            self.recorded[field] += 1
            ours, theirs = _ours(items, *_OURS[field]), _theirs(body[field])
            if (field == 'roles' and not ours <= theirs) or (field != 'roles' and ours != theirs):
                self.failures.append(f'{NAME} of {code}: {field} differ from the recording')
        if 'roles' in body:
            self.exact_roles(code, _theirs(body['roles']))

    def exact_roles(self, code: str, theirs: set[_Pair]) -> None:
        """EVS's roles against the own and inherited ones (`roles_exact`): information, not a failure."""
        inherited = set(self.reference.inherited_roles(code))
        if theirs == inherited:
            self.exact['equal'] += 1
            return
        self.exact['differences'].append(
            {
                'code': code,
                'evs_only': sorted(map(list, theirs - inherited)),
                'ours_only': sorted(map(list, inherited - theirs)),
            }
        )

    def timed(self, walk: _Walk) -> None:
        _, timed, failure = walk_list(self.client, _path(self.root, walk), NAME)
        self.times.setdefault(walk, []).extend(seconds for seconds, _ in timed)
        if failure is not None:
            self.failures.append(f'{walk[0]} {failure}')

    def judged(self, label: str, times: list[float], *, untimed: bool) -> dict[str, Any]:
        part = timed_summary(times)
        if not untimed and part['n'] and part['p95'] > LIMIT_MS:
            self.failures.append(f'{label}: p95 {part["p95"]} ms a page, over the limit of {LIMIT_MS} ms')
        return part

    def worst(self, case: str, walk: _Walk, *, untimed: bool) -> dict[str, Any]:
        code, kind, direction = walk
        total, pages = self.walked.get(walk, (None, None))
        part = self.judged(f'{NAME} of {code}, the {case} case', self.times.get(walk, []), untimed=untimed)
        return {'code': code, 'kind': kind, 'direction': direction, 'total': total, 'pages': pages, **part}


def run(options: argparse.Namespace) -> dict[str, Any]:
    start = os.getloadavg()  # before this script's own work: reading the files, the warm-up walks
    state_dir = cast('Path', options.state_dir)
    manifest = json.loads((state_dir / 'manifest.json').read_text(encoding='utf-8'))
    reference = Reference(state_dir)
    recordings = json.loads(cast('Path', options.cut).read_text(encoding='utf-8'))['concepts']
    recorded = sorted((code for code in recordings if code in reference.concepts), key=_number)
    worst = worst_walks(state_dir, reference.concepts)
    walks = list(
        dict.fromkeys(
            [
                *((code, None, direction) for code in recorded for direction in (None, 'outgoing', 'incoming')),
                *worst.values(),
            ]
        )
    )
    root = f'/terminology/{manifest["terminology"]}@{manifest["version"]}/concepts'
    check = _Check(Client(cast('str', options.base_url)), root, reference, recordings)
    loads = walk_all(check.client, walks, (check.warm, check.timed), options.passes)
    every = [seconds for times in check.times.values() for seconds in times]
    whole = check.judged(f'{NAME}, every page', every, untimed=options.untimed)
    return {
        **report_head(manifest, options, (start, *loads), LIMIT_MS),
        'walks': len(walks),
        'all': whole,
        'worst': {case: check.worst(case, walk, untimed=options.untimed) for case, walk in worst.items()},
        'recorded': check.recorded,
        'roles_exact': check.exact,
        'failures': check.failures,
    }


def main(argv: Sequence[str]) -> int:
    return command("A5's check of the relationships route through HTTP (D5).", argv, run)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
