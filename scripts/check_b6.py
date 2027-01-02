# pyright: reportAny=false, reportExplicitAny=false
"""B6's check (#205; docs/DECISIONS.md, D6): the data elements that use a concept, through HTTP on the loaded states,
against the built states' files, timed.

Usage: python -m scripts.check_b6 <ncit-state-dir> <cadsr-state-dir> <report.json> --base-url URL [--passes N]
[--untimed]

The reference takes the uses from the export's `concept_usage.jsonl` (the lines marked as NCIt references), each data
element's names and statuses from `data_elements.jsonl`, and the release's codes from `concepts.jsonl`. It reads
neither `reference_queries` nor the service's code. A data element that names a code only in lines not so marked is
counted in `otherwiseLabelled`.

The codes are fixed by rule, from the files: for each role, the code that the most data elements use in it (a tie goes
to the lower code number); the code with the most data elements in `otherwiseLabelled`; the median of all used codes by
how many data elements use each; and ten drawn from all used codes with the seed `SEED`.

Against `oncospec serve` at `--base-url`, serving the export and the release the two directories' manifests name (the
export current, the release named in every request), each code's whole list is walked by `next`, and again narrowed to
the workflow status `RELEASED` and to the data elements in which the code is primary. A failure is an
answer that is not 200; a data element missing, not expected, served twice, out of place or with other names,
statuses or roles; a page whose `total`, `byRole`, `byWorkflowStatus` or `otherwiseLabelled` is not the files', whose
`nextCursor` does not agree with `next`, which names another export or release, or which says wrongly whether the
release holds the code; and another number of pages than the list needs. The times of `--passes` further walks are
reported, not judged.
"""

from collections import Counter
from decimal import Decimal
import http
import json
import math
import os
import platform
import random
import re
import sys
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast

from scripts.check_a4 import Client
from scripts.check_a4 import command
from scripts.check_a4 import timed_summary
from scripts.check_a4 import walk_all
from scripts.check_a4 import walk_list

if TYPE_CHECKING:
    import argparse
    from collections.abc import Iterator
    from collections.abc import Sequence
    from pathlib import Path

SEED: Final = 205
DRAWN: Final = 10
ROLES: Final = ('object class', 'property', 'representation', 'value meaning')
_RELEASED: Final = '&workflowStatus=RELEASED'
_PRIMARY: Final = '&primary=true'
_FIELDS: Final = {
    'longName': 'LONGNAME',
    'workflowStatus': 'WORKFLOWSTATUS',
    'registrationStatus': 'REGISTRATIONSTATUS',
}
_PAGE: Final = 100
_CODE: Final = re.compile(r'C[1-9][0-9]*')  # a code the route takes
_LIST: Final = 'dataElements'

type _Key = tuple[str, str]


def _lines(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(encoding='utf-8') as lines:
        for line in lines:
            yield json.loads(line)


def _number(code: str) -> int:
    return int(code[1:])


def _place(element: _Key) -> tuple[int, Decimal, str]:
    return int(element[0]), Decimal(element[1]), element[1]


class _Files:
    """What the two states' files say of each code's data elements."""

    def __init__(self, ncit: Path, cadsr: Path) -> None:
        self.concepts: Final = frozenset(row['code'] for row in _lines(ncit / 'concepts.jsonl'))
        self.uses: Final[dict[str, dict[_Key, set[str]]]] = {}
        self.primary: Final[set[tuple[str, _Key, str]]] = set()
        named: dict[str, set[_Key]] = {}
        for line in _lines(cadsr / 'concept_usage.jsonl'):
            element = cast('_Key', tuple(line['data_element']))
            named.setdefault(line['code'], set()).add(element)
            if line['ncit']:
                self.uses.setdefault(line['code'], {}).setdefault(element, set()).add(line['role'])
                if line.get('primary') == 'Yes':
                    self.primary.add((line['code'], element, line['role']))
        self.otherwise: Final = Counter(
            {code: len(elements - self.uses.get(code, {}).keys()) for code, elements in named.items()}
        )
        self.elements: Final[dict[_Key, dict[str, str]]] = {
            (row['PUBLICID'], row['VERSION']): {name: row[tag] for name, tag in _FIELDS.items() if row.get(tag)}
            for row in _lines(cadsr / 'data_elements.jsonl')
        }

    def items(self, code: str) -> list[dict[str, Any]]:
        used = self.uses.get(code, {})
        return [
            {
                'id': element[0],
                'version': element[1],
                **self.elements.get(element, {}),
                'roles': [role for role in ROLES if role in used[element]],
                'primaryRoles': [role for role in ROLES if (code, element, role) in self.primary],
            }
            for element in sorted(used, key=_place)
        ]

    def expected(self, asked: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """The list that `asked` names, a code with or without one filter, and what every page says besides it."""
        code, _, _ = asked.partition('&')
        roles = 'primaryRoles' if asked.endswith(_PRIMARY) else 'roles'
        counted = [item for item in self.items(code) if item[roles]]
        kept = [item for item in counted if not asked.endswith(_RELEASED) or item.get('workflowStatus') == 'RELEASED']
        statuses = Counter(item.get('workflowStatus', 'none') for item in counted)
        return kept, {
            'total': len(kept),
            'byRole': {role: sum(role in item[roles] for item in kept) for role in ROLES},
            'byWorkflowStatus': [{'value': value, 'count': statuses[value]} for value in sorted(statuses)],
            'otherwiseLabelled': self.otherwise[code],
        }

    def chosen(self) -> dict[str, list[str]]:
        """The codes of the rules of the module docstring, each with the rules that chose it."""
        codes = sorted(self.uses, key=_number)
        counted = {code: Counter(role for roles in self.uses[code].values() for role in roles) for code in codes}
        picked = [(f'widest {role}', max(codes, key=lambda code: counted[code][role])) for role in ROLES]
        others = sorted((code for code in +self.otherwise if _CODE.fullmatch(code)), key=_number)
        if others:
            picked.append(('widest otherwise labelled', max(others, key=self.otherwise.__getitem__)))
        by_count = sorted(codes, key=lambda code: len(self.uses[code]))
        picked.append(('median', by_count[len(by_count) // 2]))
        drawn = random.Random(SEED).sample(codes, min(DRAWN, len(codes)))  # noqa: S311 (a fixed draw, no secret)
        picked += [('drawn', code) for code in drawn]
        chosen: dict[str, list[str]] = {}
        for rule, code in picked:
            chosen.setdefault(code, []).append(rule)
        return chosen


class _Check:
    """The walks of one run: their failures, sizes, first pages' times and timed pages."""

    def __init__(self, client: Client, files: _Files, export: str, release: str) -> None:
        self.client: Final = client
        self.files: Final = files
        self.export: Final = export
        self.release: Final = release
        self.failures: Final[list[str]] = []
        self.walked: Final[dict[str, dict[str, Any]]] = {}
        self.times: Final[dict[str, list[float]]] = {}

    def _path(self, asked: str) -> str:
        code, filtered, value = asked.partition('&')
        return f'/registry/data-elements?concept={code}&terminology=ncit@{self.release}{filtered}{value}'

    def warm(self, code: str) -> None:
        """The untimed walk: compared with the files."""
        answers, timed, failure = walk_list(self.client, self._path(code), _LIST)
        if answers is None:
            self.failures.append(f'{code} {failure}')
            return
        expected, said = self.files.expected(code)
        served = [item for answer in answers for item in answer[_LIST]]
        self.walked[code] = {'total': len(expected), 'pages': len(answers), 'first_ms': round(timed[0][0] * 1000, 2)}
        if served != expected:
            differing = next(
                (place for place, pair in enumerate(zip(served, expected, strict=False)) if pair[0] != pair[1]),
                min(len(served), len(expected)),
            )
            self.failures.append(
                f'{code}: {len(served)} data elements, the files {len(expected)}; first difference at {differing}'
            )
        if len(answers) != (needed := max(1, math.ceil(len(expected) / _PAGE))):
            self.failures.append(f'{code}: {len(answers)} pages, expected {needed}')
        self._heads(code, answers, said)

    def _heads(self, code: str, answers: list[dict[str, Any]], said: dict[str, Any]) -> None:
        """What every page says besides its data elements."""
        for number, answer in enumerate(answers, 1):
            where = f'{code}, page {number}'
            self.failures.extend(
                f'{where}: {name} {answer[name]}, the files {value}'
                for name, value in said.items()
                if answer[name] != value
            )
            self.failures.extend(f'{where}: {fault}' for fault in self._faults(code, answer))

    def _faults(self, code: str, answer: dict[str, Any]) -> list[str]:
        """What one page says wrongly of itself."""
        absent = answer['concept'].get('check', {}).get('stage') == 'absent'
        found = {
            'nextCursor does not agree with next': (answer['next'] is None) != (answer['nextCursor'] is None),
            'read from another export': answer['state']['version'] != self.export,
            'checked against another release': answer.get('checkedAgainst', {}).get('version') != self.release,
            'says wrongly whether the release holds the code': absent
            != (code.partition('&')[0] not in self.files.concepts),
        }
        return [fault for fault, there in found.items() if there]

    def timed(self, code: str) -> None:
        answers, timed, failure = walk_list(self.client, self._path(code), _LIST)
        self.times.setdefault(code, []).extend(seconds for seconds, _ in timed)
        if answers is None:
            self.failures.append(f'{code} {failure}')


def run(options: argparse.Namespace) -> dict[str, Any]:
    start = os.getloadavg()  # before this script's own work: reading the files, the warm-up
    ncit, cadsr = cast('Path', options.state_dir), cast('Path', options.cut)
    release = json.loads((ncit / 'manifest.json').read_text(encoding='utf-8'))['version']
    export = json.loads((cadsr / 'manifest.json').read_text(encoding='utf-8'))['version']
    files = _Files(ncit, cadsr)
    chosen = files.chosen()
    client = Client(cast('str', options.base_url))
    status, _, _ = client.get('/platform/states')
    if status != http.HTTPStatus.OK:
        raise SystemExit(f'{options.base_url} answers {status} for /platform/states')
    check = _Check(client, files, export, release)
    # A status that the export lacks is refused, so it is asked for only where a data element of the files has it.
    released = any(held.get('workflowStatus') == 'RELEASED' for held in files.elements.values())
    narrowed = [code + each for code in chosen for each in ([_RELEASED, _PRIMARY] if released else [_PRIMARY])]
    before, after = walk_all(client, [*chosen, *narrowed], (check.warm, check.timed), options.passes)
    return {
        'machine': {
            'platform': platform.platform(),
            'cpus': os.cpu_count(),
            'load': {'start': list(start), 'before': list(before), 'after': list(after)},
        },
        'states': {'ncit': release, 'cadsr': export},
        'passes': options.passes,
        'seed': SEED,
        'used_codes': len(files.uses),
        'queries': [
            {'code': code, 'chosen': rules, **check.walked.get(code, {}), **timed_summary(check.times.get(code, []))}
            for code, rules in chosen.items()
        ],
        'narrowed': [
            {'asked': asked, **check.walked.get(asked, {}), **timed_summary(check.times.get(asked, []))}
            for asked in narrowed
        ],
        'failures': check.failures,
    }


def main(argv: Sequence[str]) -> int:
    return command(
        "B6's check of the data elements that use a concept, through HTTP (D6).",
        argv,
        run,
        source='ncit-state-dir',
        second='cadsr-state-dir',
    )


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
