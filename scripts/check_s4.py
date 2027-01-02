# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# (the answers are JSON)
"""S4's check (#34, #230; docs/DECISIONS.md, D6 and D56): the use of a concept and of those below it, through HTTP on
the loaded states, against the built states' files, timed with four callers at once.

Usage: python -m scripts.check_s4 <ncit-state-dir> <cadsr-state-dir> <report.json> --base-url URL [--passes N]
[--untimed]

The questions are fixed by rule, picked from the files before anything is timed:

1. the broadest root: of the release's concepts without a parent the one whose code and descendants the most data
   elements use (a tie goes to the lower code number), with descendants;
2. a quarter of it: of the concepts without a parent and those directly below them, the one whose number is nearest to a
   quarter of the broadest's, so that the cost shows at N and at 4N;
3. the broadest root with the status filters `RELEASED`, and `none` or `RELEASED`, and in each role alone;
4. C3262 (Neoplasm) with descendants;
5. the ten codes of the release that the most data elements use directly, each with and without descendants;
6. the lowest-numbered concept that no data element uses, directly or through a descendant.

Against `oncospec serve` at `--base-url`, serving the export and the release that the two directories' manifests name,
each list is walked whole by `next`. The reference is `reference_queries.UsageReference`, which reads the files and
neither the store nor the service's code; the names come from `names.jsonl`. A failure is an answer that is not 200; a
data element missing, served twice, out of place, or with other statements, uses, values or counts; a whole list of uses
(`allUses` of the data element with the most in each question) that is not the files'; a page that names another export,
release or total; without descendants, other data elements than `/registry/data-elements` lists (B6).

Then four callers at once walk each list `--passes` times; for more than `TIMED` pages the first, the last and others
evenly between are asked, each by its own cursor. So are the pages of all uses of the data element that has the most.
Unless `--untimed`, a p95 over `LIMIT_MS` (D6) is a failure.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import gc
import http
import json
import os
import platform
import sys
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast
from urllib.parse import quote

from oncospec.store import ROLES
from oncospec.usage import ALL_ROLES
from oncospec.usage import Asked
from scripts.check_a4 import Client
from scripts.check_a4 import command
from scripts.check_a4 import timed_summary
from scripts.check_a4 import walk_list
from scripts.reference_queries import Reference
from scripts.reference_queries import UsageReference
from scripts.reference_queries import number

if TYPE_CHECKING:
    import argparse
    from collections.abc import Sequence
    from pathlib import Path

    from oncospec.usage import Use

CALLERS: Final = 4
LIMIT_MS: Final = 300.0
TIMED: Final = 100
"""The most pages of a list that a caller asks for in one pass."""
NEOPLASM: Final = 'C3262'
MOST_USED: Final = 10
_SHOWN: Final = 10
_PARTS: Final = 4


@dataclass(frozen=True)
class Question:
    """What a list is asked for, with the rule that chose it."""

    rule: str
    asked: Asked

    @property
    def query(self) -> str:
        """The filters as an address names them."""
        asked = self.asked
        roles = [role for role in ROLES if role in asked.roles] if asked.roles != ALL_ROLES else []
        statuses = ['none' if value is None else value for value in asked.workflow]
        parts = [('includeDescendants', 'true')] if asked.descendants else []
        parts += [('roles', role) for role in roles] + [('workflowStatus', value) for value in statuses]
        return ''.join(f'&{name}={quote(value)}' for name, value in parts)


def questions(reference: Reference, files: UsageReference) -> list[Question]:
    """The questions of the rules of the module docstring, each asked once."""

    def used(code: str, *, below: bool = True) -> int:
        return files.count(Asked(code, below))

    roots = sorted(reference.roots, key=number)
    counted = {code: used(code) for code in roots}
    broadest = max(roots, key=counted.__getitem__)
    second = {code for root in roots for depth, code in reference.below(root) if depth == 1}
    counted |= {code: used(code) for code in second - counted.keys()}
    near = min(counted, key=lambda code: (abs(_PARTS * counted[code] - counted[broadest]), number(code)))
    known = [code for code in files.lines if code in reference.concepts]
    direct = {code: used(code, below=False) for code in known}
    ten = sorted(known, key=lambda code: (-direct[code], number(code)))[:MOST_USED]
    unused = next((code for code in sorted(reference.concepts, key=number) if used(code) == 0), None)
    found = [
        Question('the broadest root', Asked(broadest, descendants=True)),
        Question('a quarter of it', Asked(near, descendants=True)),
        Question('the broadest root, released', Asked(broadest, descendants=True, workflow=('RELEASED',))),
        Question('the broadest root, two statuses', Asked(broadest, descendants=True, workflow=(None, 'RELEASED'))),
        *(Question(f'the broadest root, {role}', Asked(broadest, True, frozenset({role}))) for role in ROLES),
        *([Question('neoplasm', Asked(NEOPLASM, descendants=True))] if NEOPLASM in reference.concepts else []),
        *(Question('of the most used', Asked(code, below)) for code in ten for below in (True, False)),
        *([] if unused is None else [Question('the first without a use', Asked(unused, descendants=True))]),
    ]
    kept: dict[Asked, Question] = {}
    for question in found:
        _ = kept.setdefault(question.asked, question)
    return list(kept.values())


def _names(state_dir: Path) -> dict[str, str]:
    with (state_dir / 'names.jsonl').open(encoding='utf-8') as lines:
        rows = (json.loads(line) for line in lines)
        return {row['code']: row['text'] for row in rows if row['kind'] == 'P108'}


class _Check:
    """The walks of one run and their failures."""

    def __init__(self, base_url: str, files: UsageReference, names: dict[str, str], export: str, release: str) -> None:
        self.base_url: Final = base_url
        self.client: Final = Client(base_url)
        self.files: Final = files
        self.names: Final = names
        self.export: Final = export
        self.release: Final = release
        self.failures: Final[list[str]] = []
        self.longest: tuple[int, list[str]] = (0, [])
        """The longest whole list of uses: how many, and the path of each page."""

    def _walked(self, path: str, name: str, where: str) -> list[dict[str, Any]]:
        answers, _, failure = walk_list(self.client, path, name)
        if answers is None:
            self.failures.append(f'{where}: {failure}')
            return []
        return answers

    def compared(self, question: Question) -> tuple[dict[str, Any], list[str]]:
        """The question's list walked once and held to the files: its counts, and the path of each page."""
        asked, where = question.asked, f'{question.rule}, {question.asked.code}{question.query}'
        first = f'/semantic/usage?concept={asked.code}&terminology=ncit@{self.release}{question.query}'
        answers = self._walked(first, 'dataElements', where)
        whole = self.files.whole(asked)
        expected = [
            {
                **_element(entry.data_element, entry.stated, entry.domain),
                'usesTotal': entry.total,
                'uses': [self._use(use, asked.code) for use in entry.uses[:_SHOWN]],
                'allUses': entry.total > _SHOWN,
            }
            for entry in whole
        ]
        served = [
            {**entry, 'allUses': entry['allUses'] is not None} for page in answers for entry in page['dataElements']
        ]
        if served != expected:
            pairs = enumerate(zip(served, expected, strict=False))
            place = next((place for place, (ours, files) in pairs if ours != files), min(len(served), len(expected)))
            counts = f'{len(served)} data elements, the files {len(expected)}'
            self.failures.append(f'{where}: {counts}; first difference at {place}')
        self._heads(answers, asked, len(whole), where)
        most = max(whole, key=lambda entry: entry.total, default=None)
        if most is not None and most.total > _SHOWN:
            path = next(
                (
                    entry['allUses']
                    for page in answers
                    for entry in page['dataElements']
                    if (entry['id'], entry['version']) == most.data_element
                ),
                None,
            )
            self._all_uses(path, most.uses, asked, where)
        if not asked.descendants:
            self._same_as_registry(asked.code, [entry.data_element for entry in whole], where)
        counts = {'total': len(whole), 'pages': len(answers), 'most_uses': 0 if most is None else most.total}
        return counts, [first, *(page['next'] for page in answers if page['next'] is not None)]

    def _use(self, use: Use, code: str) -> dict[str, Any]:
        return {
            'concept': {'code': use.code, **({'name': self.names[use.code]} if use.code in self.names else {})},
            'match': 'exact' if use.code == code else 'narrower',
            'role': use.role,
            'item': {'id': use.item[0], 'version': use.item[1]},
            **({} if use.value is None else {'value': use.value}),
        }

    def _all_uses(self, path: str | None, uses: list[Use], asked: Asked, where: str) -> None:
        answers = [] if path is None else self._walked(path, 'uses', f'{where}, all uses')
        if [use for page in answers for use in page['uses']] != [self._use(use, asked.code) for use in uses]:
            self.failures.append(f'{where}: the whole list of the uses of one data element is not the files')
        self._heads(answers, asked, len(uses), f'{where}, all uses')
        if path is not None and len(uses) > self.longest[0]:
            self.longest = len(uses), [path, *(page['next'] for page in answers if page['next'] is not None)]

    def _heads(self, answers: list[dict[str, Any]], asked: Asked, total: int, where: str) -> None:
        said = (self.export, self.release, asked.code, asked.descendants, total)
        for place, page in enumerate(answers, 1):
            sources = page['state']['version'], page['hierarchyOf']['version']
            found = (*sources, page['concept']['code'], page['includeDescendants'], page['total'])
            if found != said:
                self.failures.append(f'{where}, page {place}: says {found}, the files {said}')
            if (page['next'] is None) != (page['nextCursor'] is None):
                self.failures.append(f'{where}, page {place}: nextCursor does not agree with next')

    def _same_as_registry(self, code: str, expected: list[tuple[str, str]], where: str) -> None:
        path = f'/registry/data-elements?concept={code}&terminology=ncit@{self.release}'
        answers = self._walked(path, 'dataElements', f'{where}, B6')
        if [(entry['id'], entry['version']) for page in answers for entry in page['dataElements']] != expected:
            self.failures.append(f'{where}: not the data elements that /registry/data-elements lists')

    def judged(self, paths: list[str], where: str, options: argparse.Namespace) -> dict[str, Any]:
        """The times of the pages in short; a failure where they are over the limit, unless untimed."""
        part = timed_summary(self.timed(paths, cast('int', options.passes), where))
        if not options.untimed and part.get('p95', 0) > LIMIT_MS:
            self.failures.append(f'{where}: p95 {part["p95"]} ms a page, over the limit of {LIMIT_MS} ms')
        return part

    def timed(self, paths: list[str], passes: int, where: str) -> list[float]:
        """The seconds of the pages asked by four callers at once, each on a connection of its own."""
        chosen = paths
        if len(paths) > TIMED:
            chosen = [paths[round(place * (len(paths) - 1) / (TIMED - 1))] for place in range(TIMED)]

        def caller(_number: int) -> list[float]:
            client = Client(self.base_url)
            answers = [client.get(path) for _ in range(passes) for path in chosen]
            for status, _, _ in answers:
                if status != http.HTTPStatus.OK:
                    self.failures.append(f'{where}: HTTP {status} with {CALLERS} callers')
            return [seconds for _, _, seconds in answers]

        with ThreadPoolExecutor(CALLERS) as callers:
            return [seconds for times in callers.map(caller, range(CALLERS)) for seconds in times]


def _element(key: tuple[str, str], stated: dict[str, str], domain: tuple[str, str] | None) -> dict[str, Any]:
    held = {} if domain is None else {'valueDomain': {'id': domain[0], 'version': domain[1]}}
    return {'id': key[0], 'version': key[1], **stated, **held}


def run(options: argparse.Namespace) -> dict[str, Any]:
    start = os.getloadavg()  # before this script's own work: reading the files, the walks that are compared
    ncit, cadsr = cast('Path', options.state_dir), cast('Path', options.cut)
    release, export = (
        json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))['version'] for directory in (ncit, cadsr)
    )
    reference = Reference(ncit)
    files = UsageReference(reference, cadsr)
    check = _Check(cast('str', options.base_url), files, _names(ncit), export, release)
    asked = questions(reference, files)
    compared = [check.compared(question) for question in asked]
    gc.freeze()  # the files held here are out of the collector's way, whose half a second would count as a page's
    before = os.getloadavg()
    reported: list[dict[str, Any]] = []
    for question, (counts, paths) in zip(asked, compared, strict=True):
        where = f'{question.rule}, {question.asked.code}{question.query}'
        part = check.judged(paths, where, options)
        reported.append({'rule': question.rule, 'code': question.asked.code, 'query': question.query, **counts, **part})
    most, paths = check.longest
    longest = {'uses': most, 'pages': len(paths), **check.judged(paths, 'the longest list of uses', options)}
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
        'judged': not options.untimed,
        'questions': reported,
        'longest_uses': longest,
        'failures': check.failures,
    }


def main(argv: Sequence[str]) -> int:
    return command(
        "S4's check of the use of a concept and of those below it, through HTTP (D6).",
        argv,
        run,
        source='ncit-state-dir',
        second='cadsr-state-dir',
    )


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
