# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# (the files and the answers are JSON)
"""A10's check (#205; docs/DECISIONS.md, D6 and D51): both map sets whole, through HTTP, against the built NCIt state's
files, with what is left out counted; and the widest reads timed with four callers at once.

Usage: python -m scripts.check_a10 <ncit-state-dir> <report.json> --base-url URL [--passes N] [--untimed]

The reference reads `concepts.jsonl` alone: each `Maps_To` (P375) value with its qualifiers, those of GDC and of ICD-O-3
in version 3.2 by set, the others counted by terminology and version; the concepts in code-number order and each
concept's rows in the file's order. It does not use the loader's or the service's code.

Against `oncospec serve` at `--base-url`, serving the release the directory's manifest names, each set is walked whole:
for each target code of the files by `target`, and for the concepts with a row without one by `source`. A failure is an
answer that is not 200; a walk whose rows, each with the set and its two sides, are not the files' in their order, or
whose total is not their number;
a set whose `rows`, target or version, or whose `leftOut`, is not the files'; and states that do not name the two sets.

The widest reads are fixed by rule from the files: the concept with the most rows in both sets (its maps), and for each
set the target code and the term with the most rows (a tie to the first in code-point order). Each is compared, then
walked `--passes` times by four callers at once; unless `--untimed`, a p95 over `LIMIT_MS` (D6) is a failure. The
report holds counts and times only: no target code and no term.
"""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import http
import json
import os
import platform
import sys
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast
from urllib.parse import urlencode

from scripts.check_a4 import Client
from scripts.check_a4 import command
from scripts.check_a4 import timed_summary
from scripts.check_a4 import walk_list

if TYPE_CHECKING:
    import argparse
    from collections.abc import Sequence
    from pathlib import Path

SETS: Final = {'ncit-gdc': ('GDC', None), 'ncit-icdo3-3.2': ('ICDO3', '3.2')}
CALLERS: Final = 4
LIMIT_MS: Final = 300.0
_FIELDS: Final = {'targetCode': 'P395', 'relation': 'P393', 'termType': 'P394'}

type _Row = dict[str, str]


def _plain(text: str) -> str:
    return ' '.join(text.split())


class _Files:
    """What the built state's concepts say: each set's rows, which name the set's two sides, and the rows in none."""

    def __init__(self, state_dir: Path, release: str) -> None:
        self.rows: Final[dict[str, list[_Row]]] = {name: [] for name in SETS}
        self.left_out: Final[Counter[tuple[str | None, str | None]]] = Counter()
        self.versions: Final[dict[str, set[str]]] = {name: set() for name in SETS}
        with (state_dir / 'concepts.jsonl').open(encoding='utf-8') as lines:
            concepts = [json.loads(line) for line in lines]
        for concept in sorted(concepts, key=lambda each: int(each['code'][1:])):
            self._read(concept)
        for name, rows in self.rows.items():
            version = self.target_version(name)
            sides = {'set': name, 'setVersion': release, 'target': SETS[name][0]}
            for row in rows:
                row.update(sides, **({} if version is None else {'targetVersion': version}))

    def target_version(self, name: str) -> str | None:
        """The target's version: the set's own, or for GDC the one that its rows state, if they state one."""
        return SETS[name][1] or next(iter(self.versions[name]), None)

    def _read(self, concept: dict[str, Any]) -> None:
        names = [entry['value'] for entry in concept['annotations'] if entry['code'] == 'P108']
        for entry in concept['annotations']:
            if entry['code'] != 'P375':
                continue
            for axiom in entry.get('axioms', [[]]):
                row = {'code': concept['code'], 'name': names[0] if names else '', 'targetName': entry['value']}
                self._row(row, {each['code']: each['value'] for each in axiom})

    def _row(self, row: _Row, stated: dict[str, str]) -> None:
        target, version = stated.get('P396'), stated.get('P397')
        name = next((name for name, (word, asked) in SETS.items() if _is(word, asked, target, version)), None)
        if name is None:
            self.left_out[target, version] += 1
            return
        if version is not None:
            self.versions[name].add(version)
        self.rows[name].append(row | {member: stated[code] for member, code in _FIELDS.items() if code in stated})


def _is(word: str, asked: str | None, target: str | None, version: str | None) -> bool:
    return target == word and (asked is None or version == asked)


def _served(items: list[dict[str, Any]]) -> list[_Row]:
    return [
        {'code': item['concept']['code'], 'name': item['concept'].get('name', '')}
        | {name: value for name, value in item.items() if name != 'concept'}
        for item in items
    ]


def _widest(rows: list[_Row], member: str, key: str) -> str | None:
    counted = Counter(key if key == '' else row[member] for row in rows if member in row)
    return min(counted, key=lambda value: (-counted[value], value), default=None)


class _Check:
    """The walks of one run and their failures. A walk is named by its set and number, never by what it asks for."""

    def __init__(self, base_url: str, files: _Files, release: str) -> None:
        self.base_url: Final = base_url
        self.files: Final = files
        self.release: Final = release
        self.client: Final = Client(base_url)
        self.failures: Final[list[str]] = []

    def walk(self, client: Client, path: str, expected: list[_Row], where: str) -> list[float]:
        answers, timed, failure = walk_list(client, path, 'maps')
        if answers is None:
            self.failures.append(f'{where}: {(failure or "").split(" for /")[0]}')
        else:
            served = _served([item for answer in answers for item in answer['maps']])
            if served != expected:
                self.failures.append(f'{where}: {len(served)} rows, the files {len(expected)}, or others')
            if any(answer['total'] != len(expected) for answer in answers):
                self.failures.append(f'{where}: a total that is not the files')
        return [seconds for seconds, _ in timed]

    def _list(self, name: str, **asked: str) -> str:
        return f'/terminology/maps/{name}@{self.release}/maps?{urlencode(asked)}'

    def whole(self, name: str) -> dict[str, int]:
        """The set `name`, walked whole and held to the files; its counts."""
        rows = self.files.rows[name]
        self._head(name)
        by_target: dict[str, list[_Row]] = {}
        for row in rows:
            if 'targetCode' in row:
                by_target.setdefault(row['targetCode'], []).append(row)
        for number, (target, expected) in enumerate(sorted(by_target.items())):
            _ = self.walk(self.client, self._list(name, target=target), expected, f'{name}, target {number}')
        without = sorted({row['code'] for row in rows if 'targetCode' not in row})
        for code in without:
            expected = [row for row in rows if row['code'] == code]
            _ = self.walk(self.client, self._list(name, source=code), expected, f'{name}, source {code}')
        return {'rows': len(rows), 'targets': len(by_target), 'concepts_without_target_code': len(without)}

    def _head(self, name: str) -> None:
        status, body, _ = self.client.get(f'/terminology/maps/{name}@{self.release}')
        if status != http.HTTPStatus.OK:
            self.failures.append(f'{name}: HTTP {status} for the set')
            return
        target, _ = SETS[name]
        found = body['set']
        said = (found['target'], found.get('targetVersion'), found['rows'])
        if said != (target, self.files.target_version(name), len(self.files.rows[name])):
            self.failures.append(f'{name}: the set says {said[2]} rows of {said[0]} {said[1]}, not the files')
        left = Counter({(each.get('target'), each.get('targetVersion')): each['rows'] for each in body['leftOut']})
        if left != self.files.left_out:
            self.failures.append(f'{name}: what is left out is not the files')

    def states(self) -> None:
        status, body, _ = self.client.get('/platform/states')
        named = [
            [each['id'] for each in state.get('maps', [])]
            for state in (body or {}).get('states', [])
            if state['source'] == 'ncit' and state['version'] == self.release
        ]
        if status != http.HTTPStatus.OK or named != [list(SETS)]:
            self.failures.append('the list of states does not name the two sets for the release')

    def widest(self) -> list[tuple[str, str, list[_Row]]]:
        """The widest reads: what chose each, its path and the rows it must serve."""
        every = [row for rows in self.files.rows.values() for row in rows]
        chosen: list[tuple[str, str, list[_Row]]] = []
        if code := _widest(every, 'code', 'code'):
            expected = [row for row in every if row['code'] == code]
            path = f'/terminology/ncit@{self.release}/concepts/{code}/maps'
            chosen.append(('the concept with the most rows', path, expected))
        for name, rows in self.files.rows.items():
            if target := _widest(rows, 'targetCode', 'targetCode'):
                expected = [row for row in rows if row.get('targetCode') == target]
                chosen.append((f'{name}: the widest target', self._list(name, target=target), expected))
            keys = [{**row, 'key': _plain(row['targetName']).casefold()} for row in rows]
            if term := _widest(keys, 'key', 'key'):
                found = [row for row in rows if _plain(row['targetName']).casefold() == term]
                exact = sorted(found, key=lambda row: _plain(row['targetName']) != term)
                chosen.append((f'{name}: the widest term', self._list(name, targetTerm=term), exact))
        return chosen

    def timed(self, path: str, expected: list[_Row], rule: str, passes: int) -> list[float]:
        def caller(_number: int) -> list[float]:
            client = Client(self.base_url)
            return [seconds for _ in range(passes) for seconds in self.walk(client, path, expected, rule)]

        with ThreadPoolExecutor(CALLERS) as callers:
            return [seconds for times in callers.map(caller, range(CALLERS)) for seconds in times]


def run(options: argparse.Namespace) -> dict[str, Any]:
    start = os.getloadavg()
    state_dir = cast('Path', options.state_dir)
    release = json.loads((state_dir / 'manifest.json').read_text(encoding='utf-8'))['version']
    files = _Files(state_dir, release)
    check = _Check(cast('str', options.base_url), files, release)
    check.states()
    sets = {name: check.whole(name) for name in SETS}
    before = os.getloadavg()
    widest = []
    for rule, path, expected in check.widest():
        times = check.timed(path, expected, rule, cast('int', options.passes))
        part = timed_summary(times)
        widest.append({'read': rule, 'rows': len(expected), **part})
        if not options.untimed and part['p95'] > LIMIT_MS:
            check.failures.append(f'{rule}: p95 {part["p95"]} ms, over the limit of {LIMIT_MS} ms')
    left = [
        {'target': target, 'targetVersion': version, 'rows': rows}
        for (target, version), rows in sorted(files.left_out.items(), key=str)
    ]
    return {
        'machine': {
            'platform': platform.platform(),
            'cpus': os.cpu_count(),
            'load': {'start': list(start), 'before': list(before), 'after': list(os.getloadavg())},
        },
        'states': {'ncit': release},
        'passes': options.passes,
        'callers': CALLERS,
        'limit_ms': LIMIT_MS,
        'sets': sets,
        'leftOut': left,
        'widest': widest,
        'failures': sorted(set(check.failures)),
    }


def main(argv: Sequence[str]) -> int:
    return command("A10's check of the map sets, through HTTP (D6).", argv, run, source='ncit-state-dir', second=None)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
