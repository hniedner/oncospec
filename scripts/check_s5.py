# pyright: reportAny=false, reportExplicitAny=false
"""S5's check (#231; docs/DECISIONS.md, D6 and D57): what stored values mean, through HTTP on the loaded states, against
the built states' files, timed.

Usage: python -m scripts.check_s5 <ncit-state-dir> <cadsr-state-dir> <report.json> --base-url URL [--passes N]
[--untimed]

The reference reads the two directories' files alone, not the loader's or the service's code: the values of each
domain, the meanings, the data elements with their domains, and of the release the concepts and the merges of its
history.

Against `oncospec serve` at `--base-url`, serving the export and the release that the manifests name (the export
current, the release named in every request), questions are sent 100 a call and every result is compared whole:

1. every different value of every domain, asked for with the first data element of the file that has the domain;
2. for every domain, its first value with the letter case of each letter turned and a blank at its end;
3. for the first `DRAWN` data elements whose domain lists no value, the value `1`;
4. each of the first `DRAWN` data elements in a version that it lacks, and an id that the export lacks.

A failure is an answer that is not 200, a result that is not the files', or an answer that names another export or
release. Then four reads, fixed by rule from the files, are sent `--passes` times by four callers at once: the 100
largest domains asked for a value that none has; 100 values of the largest domain; the 100 questions with the most
permissible values; and the 100 whose meanings name the most retired concepts. Unless `--untimed`, a p95 over
`LIMIT_MS` (D6) is a failure. The report holds counts, times and the places of differing results, no value.
"""

from concurrent.futures import ThreadPoolExecutor
import http
import json
import os
import platform
import re
import sys
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast

from scripts.check_a3 import PostingClient
from scripts.check_a4 import command
from scripts.check_a4 import reference_item
from scripts.check_a4 import timed_summary

if TYPE_CHECKING:
    import argparse
    from collections.abc import Iterator
    from collections.abc import Sequence
    from pathlib import Path

ROUTE: Final = '/semantic/values:resolve'
BOUND: Final = 100
CALLERS: Final = 4
DRAWN: Final = 500
LIMIT_MS: Final = 300.0
NOWHERE: Final = 'a value that no domain of the export has'
_ORIGINS: Final = frozenset({'NCI Thesaurus', 'CTCAE'})
_CODE: Final = re.compile(r'C[1-9][0-9]*')

type _Key = tuple[str, str]
type _Row = dict[str, Any]
type _Question = tuple[_Key, str]


def _lines(path: Path) -> Iterator[_Row]:
    with path.open(encoding='utf-8') as lines:
        for line in lines:
            yield json.loads(line)


def _present(row: _Row) -> _Row:
    return {name: value for name, value in row.items() if value}


def _plain(text: str) -> str:
    """`text` without its blanks and its letter case."""
    return ''.join(text.split()).lower()


class _Release:
    """What the release says of the codes that the meanings name."""

    def __init__(self, state_dir: Path, codes: set[str]) -> None:
        self.merged: Final[dict[str, list[_Row]]] = {}
        for row in _lines(state_dir / 'history.jsonl'):
            if row['action'] == 'merge' and row['code'] in codes and row.get('reference') not in {None, row['code']}:
                self.merged.setdefault(row['code'], []).append(row)
        wanted = codes | {row['reference'] for rows in self.merged.values() for row in rows}
        self.concepts: Final = {
            row['code']: reference_item(row['code'], row)
            for row in _lines(state_dir / 'concepts.jsonl')
            if row['code'] in wanted
        }

    def check(self, code: str) -> _Row:
        held = self.concepts.get(code)
        if held is None:
            return {'stage': 'absent'}
        said = {name: held[name] for name in ('name', 'stage') if name in held}
        if held['stage'] == 'retired':
            said['replacements'] = [
                {
                    **self.concepts.get(row['reference'], {'code': row['reference']}),
                    'action': 'merge',
                    'date': row['date'],
                }
                for row in self.merged.get(code, [])
            ]
        return said


class _Files:
    """What the two states' files answer to a question."""

    def __init__(self, ncit: Path, cadsr: Path) -> None:
        self.values: Final[dict[_Key, list[_Row]]] = {}
        for row in _lines(cadsr / 'permissible_values.jsonl'):
            domain = row['value_domain']
            self.values.setdefault((domain['PublicId'], domain['Version']), []).append(row)
        self.domains: Final = {(row['PublicId'], row['Version']): row for row in _lines(cadsr / 'value_domains.jsonl')}
        self.meanings: Final = {
            (row['VMPUBLICID'], row['VMVERSION']): row for row in _lines(cadsr / 'value_meanings.jsonl')
        }
        self.elements: Final[dict[_Key, _Key]] = {
            (row['PUBLICID'], row['VERSION']): (row['VALUEDOMAIN']['PublicId'], row['VALUEDOMAIN']['Version'])
            for row in _lines(cadsr / 'data_elements.jsonl')
        }
        self.versions: Final[dict[str, list[str]]] = {}
        for public_id, version in sorted(self.elements, key=lambda key: float(key[1])):
            self.versions.setdefault(public_id, []).append(version)
        self.release: Final = _Release(ncit, {code for row in self.meanings.values() for code in _codes(row)})

    def _meaning(self, row: _Row) -> _Row:
        read = row.get('parsed_by_builder', {})
        concepts = [
            _present(
                {
                    'system': concept.get('origin', 'unknown'),
                    'code': concept['code'],
                    'role': 'value meaning',
                    'order': concept.get('display_order'),
                    'limits': concept.get('limits'),
                    'check': self.release.check(concept['code']) if _refers(concept) else None,
                }
            )
            for concept in read.get('concepts', [])
        ]
        return _present(
            {
                'id': row['VMPUBLICID'],
                'version': row['VMVERSION'],
                'name': row.get('VALUEMEANING'),
                'description': row.get('MEANINGDESCRIPTION'),
                'limits': read.get('limits'),
                'origins': row.get('MEANINGCONCEPTORIGIN') if read.get('limits') else None,
                'concepts': concepts,
            }
        )

    def _value(self, row: _Row) -> _Row:
        meaning = self._meaning(self.meanings[row['VMPUBLICID'], row['VMVERSION']])
        dates = {'beginDate': row.get('PVBEGINDATE'), 'endDate': row.get('PVENDDATE')}
        return _present({'value': row['VALIDVALUE'], **dates, 'meaning': meaning})

    def result(self, question: _Question) -> _Row:
        element, value = question
        asked = {'question': _body(question)}
        if element not in self.elements:
            known = self.versions.get(element[0])
            return {**asked, 'outcome': 'unknown-data-element', **({'versions': known} if known else {})}
        domain = self.elements[element]
        listed = self.values.get(domain, [])
        names = {'longName': 'LongName', 'type': 'ValueDomainType'}
        said = _present({name: self.domains[domain].get(tag) for name, tag in names.items()})
        asked['valueDomain'] = {'id': domain[0], 'version': domain[1], **said, 'valueCount': len(listed)}
        same = [self._value(row) for row in listed if row['VALIDVALUE'] == value]
        if same:
            return {**asked, 'outcome': 'found' if len(same) == 1 else 'ambiguous', 'permissibleValues': same}
        alike = dict.fromkeys(row['VALIDVALUE'] for row in listed if _plain(row['VALIDVALUE']) == _plain(value))
        return {**asked, 'outcome': 'no-such-value', **({'alike': list(alike)} if alike else {})}

    def asked(self) -> dict[str, list[_Question]]:
        """The questions of the module docstring, by what they ask."""
        first: dict[_Key, _Key] = {}
        for element, domain in self.elements.items():
            _ = first.setdefault(domain, element)
        listed = {first[domain]: rows for domain, rows in self.values.items() if domain in first}
        elements = list(self.elements)[:DRAWN]
        empty = [element for element, domain in self.elements.items() if domain not in self.values][:DRAWN]
        return {
            'every value': [
                (element, value) for element, rows in listed.items() for value in dict.fromkeys(map(_text, rows))
            ],
            'written otherwise': [(element, f'{_text(rows[0]).swapcase()} ') for element, rows in listed.items()],
            'no listed value': [(element, '1') for element in empty],
            'unknown': [((public_id, '9999'), '1') for public_id in dict.fromkeys(key[0] for key in elements)]
            + [(('9999999999', '1'), '1')],
        }

    def widest(self, every: list[_Question]) -> dict[str, list[_Question]]:
        """The timed reads, by rule; a tie goes to the earlier question."""
        sizes = {element: len(self.values.get(self.elements[element], [])) for element, _ in every}
        largest = sorted(sizes, key=lambda element: -sizes[element])[:BOUND]
        held: dict[_Question, tuple[int, int]] = {}
        for element, rows in {element: self.values[self.elements[element]] for element in sizes}.items():
            for row in rows:
                count, retired = held.get((element, _text(row)), (0, 0))
                held[element, _text(row)] = (count + 1, retired + self._retired(row))
        return {
            'the largest domains, a value that none has': [(element, NOWHERE) for element in largest],
            'values of the largest domain': [question for question in every if question[0] == largest[0]][:BOUND],
            'the most permissible values': sorted(every, key=lambda question: -held[question][0])[:BOUND],
            'the most retired concepts': sorted(every, key=lambda question: -held[question][1])[:BOUND],
        }

    def _retired(self, row: _Row) -> int:
        codes = _codes(self.meanings[row['VMPUBLICID'], row['VMVERSION']])
        return sum(self.release.concepts.get(code, {}).get('stage') == 'retired' for code in codes)


def _text(row: _Row) -> str:
    return cast('str', row['VALIDVALUE'])


def _refers(concept: _Row) -> bool:
    return concept.get('origin') in _ORIGINS and _CODE.fullmatch(concept['code']) is not None


def _codes(meaning: _Row) -> set[str]:
    return {concept['code'] for concept in meaning.get('parsed_by_builder', {}).get('concepts', []) if _refers(concept)}


def _body(question: _Question) -> _Row:
    (public_id, version), value = question
    return {'dataElement': {'id': public_id, 'version': version}, 'value': value}


class _Check:
    """The calls of one run and their failures."""

    def __init__(self, base_url: str, files: _Files, export: str, release: str) -> None:
        self.base_url: Final = base_url
        self.files: Final = files
        self.export: Final = export
        self.release: Final = release
        self.failures: Final[list[str]] = []
        self.largest: int = 0
        """The most bytes an answer had."""

    def call(self, client: PostingClient, questions: list[_Question], expected: list[_Row], where: str) -> float:
        asked = {'questions': [_body(question) for question in questions]}
        answer = client.ask(f'{ROUTE}?terminology=ncit@{self.release}', asked)
        self.largest = max(self.largest, len(answer.content))
        body = answer.body()
        if answer.status != http.HTTPStatus.OK or body is None:
            self.failures.append(f'{where}: HTTP {answer.status}')
            return answer.seconds
        if (body['state']['version'], body.get('checkedAgainst', {}).get('version')) != (self.export, self.release):
            self.failures.append(f'{where}: read from another export, or checked against another release')
        served = body['results']
        if len(served) != len(expected):
            self.failures.append(f'{where}: {len(served)} results for {len(expected)} questions')
        wrong = [place for place, (one, other) in enumerate(zip(served, expected, strict=False)) if one != other]
        if wrong:
            self.failures.append(f'{where}: {len(wrong)} results are not the files, the first at {wrong[0]}')
        return answer.seconds

    def whole(self, name: str, questions: list[_Question]) -> dict[str, int]:
        """Every question of one kind, compared; how many of each outcome the files expect."""
        client = PostingClient(self.base_url)
        outcomes: dict[str, int] = {'questions': len(questions)}
        for start in range(0, len(questions), BOUND):
            part = questions[start : start + BOUND]
            expected = [self.files.result(question) for question in part]
            for result in expected:
                outcomes[result['outcome']] = outcomes.get(result['outcome'], 0) + 1
            _ = self.call(client, part, expected, f'{name}, questions from {start}')
        return outcomes

    def timed(self, name: str, questions: list[_Question], passes: int) -> list[float]:
        expected = [self.files.result(question) for question in questions]

        def caller(_number: int) -> list[float]:
            client = PostingClient(self.base_url)
            return [self.call(client, questions, expected, name) for _ in range(passes)]

        with ThreadPoolExecutor(CALLERS) as callers:
            return [seconds for times in callers.map(caller, range(CALLERS)) for seconds in times]


def run(options: argparse.Namespace) -> dict[str, Any]:
    start = os.getloadavg()
    ncit, cadsr = cast('Path', options.state_dir), cast('Path', options.cut)
    release = json.loads((ncit / 'manifest.json').read_text(encoding='utf-8'))['version']
    export = json.loads((cadsr / 'manifest.json').read_text(encoding='utf-8'))['version']
    files = _Files(ncit, cadsr)
    check = _Check(cast('str', options.base_url), files, export, release)
    asked = files.asked()
    compared = {name: check.whole(name, questions) for name, questions in asked.items()}
    before = os.getloadavg()
    widest: list[dict[str, Any]] = []
    for name, questions in files.widest(asked['every value']).items():
        part = timed_summary(check.timed(name, questions, cast('int', options.passes)))
        widest.append({'read': name, 'questions': len(questions), **part})
        if not options.untimed and part['p95'] > LIMIT_MS:
            check.failures.append(f'{name}: p95 {part["p95"]} ms, over the limit of {LIMIT_MS} ms')
    return {
        'machine': {
            'platform': platform.platform(),
            'cpus': os.cpu_count(),
            'load': {'start': list(start), 'before': list(before), 'after': list(os.getloadavg())},
        },
        'states': {'ncit': release, 'cadsr': export},
        'passes': options.passes,
        'callers': CALLERS,
        'limit_ms': LIMIT_MS,
        'compared': compared,
        'largest_answer_bytes': check.largest,
        'widest': widest,
        'failures': check.failures,
    }


def main(argv: Sequence[str]) -> int:
    about = "S5's check of what stored values mean, through HTTP (D6)."
    return command(about, argv, run, source='ncit-state-dir', second='cadsr-state-dir')


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
