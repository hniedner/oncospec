# pyright: reportAny=false, reportExplicitAny=false
"""A6's check (#40; docs/DECISIONS.md, D5, D6 and D22): the relationship kinds route through HTTP on a loaded state,
against an independent reading of the release's OWL file, timed.

Usage: python -m scripts.check_a6 <Thesaurus.owl> <report.json> --base-url URL [--passes N] [--untimed]

The reading takes from the file, read whole (no declaration is assumed to stand before the classes): the release's
`owl:versionInfo`; every declared `owl:ObjectProperty` with an R-code (a role) and `owl:AnnotationProperty` with an
A-code (an association), each with its `rdfs:label` if it has one; and the first concept, on which A5 is asked. It
reads neither the builder's code nor the state's files. The marks are written here from D22, by code.

Against `oncospec serve` at `--base-url`, serving the file's release, a failure is:
- the route, pinned to the file's version, not 200; or its answer's members other than `state`, `license`,
  `classification`, `kinds` and `unmatched`; a `state` that is not `ncit` at the file's version; no `license`; another
  `classification`;
- `kinds` or `unmatched` not the expected list, whole and in order: each code missing, not expected, served twice, in
  the wrong place, or with a member (label, type, mark, hierarchy, ...) that differs;
- under `current`: not 200, a `state` that is not the file's, or an answer other than the pinned one;
- HEAD not 200, or with another `ETag` than GET's;
- a query parameter not refused with 400 `/problems/invalid-request`;
- A5 on the first concept: an undeclared kind (one past the highest role, and association) not 400
  `/problems/invalid-request` with a `detail` naming `kind` and the code; a declared kind not 200;
- unless `--untimed`, the p95 of the pinned read's timed requests over `LIMIT_MS` (D5).

The report gives the machine with its load averages; the state, the passes, whether timed and the limit; `roles`,
`associations` and `unlabelled` (declared without a label), as the file declares them; `kinds`, the number expected;
`unmatched`, the expected list; `concept`, the one A5 is asked on; `bytes`, the pinned answer's size; `reading_seconds`;
`read`, the timed summary; and every `failures`. Exit 1 if there is a failure.
"""

from abc import ABC
from abc import abstractmethod
from dataclasses import dataclass
from difflib import SequenceMatcher
import http
import json
import os
import re
import sys
import time
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast
from typing import override

from defusedxml.ElementTree import iterparse

from scripts.check_a4 import Client
from scripts.check_a4 import command
from scripts.check_a4 import report_head
from scripts.check_a4 import timed_summary
from scripts.check_a4 import walk_all

if TYPE_CHECKING:
    import argparse
    from collections.abc import Iterator
    from collections.abc import Sequence
    from pathlib import Path
    from xml.etree.ElementTree import Element

LIMIT_MS: Final = 300.0
"""D5's limit for a read, at the 95th percentile."""

_OWL: Final = '{http://www.w3.org/2002/07/owl#}'
_ABOUT: Final = '{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about'
_LABEL: Final = '{http://www.w3.org/2000/01/rdf-schema#}label'
_DECLARED: Final = {f'{_OWL}ObjectProperty': 'R', f'{_OWL}AnnotationProperty': 'A'}
_CODE: Final = re.compile('[ACR][1-9][0-9]*')

EXPECTED: Final = {
    'R135': 'Disease_Excludes_Primary_Anatomic_Site',
    'R136': 'Disease_Excludes_Metastatic_Anatomic_Site',
    'R137': 'Disease_Excludes_Normal_Tissue_Origin',
    'R138': 'Disease_Excludes_Normal_Cell_Origin',
    'R139': 'Disease_Excludes_Abnormal_Cell',
    'R140': 'Disease_Excludes_Molecular_Abnormality',
    'R141': 'Disease_Excludes_Cytogenetic_Abnormality',
    'R142': 'Disease_Excludes_Finding',
    'R156': 'Allele_Absent_From_Wild-type_Chromosomal_Location',
    'A3': 'Role_Has_Parent',
    'A10': 'Has_CDRH_Parent',
    'A11': 'Has_NICHD_Parent',
    'A15': 'Has_CTCAE_5_Parent',
    'A16': 'Has_INC_Parent',
    'A53': 'Has_PRO-CTCAE_Parent',
    'A54': 'Has_Ped-PRO-CTCAE_Parent',
}
"""D22's codes, roles then associations by number, each with 26.09d's label it was decided on."""
_SOURCES: Final = {
    'A10': 'CDRH',
    'A11': 'NICHD',
    'A15': 'CTCAE_5',
    'A16': 'INC',
    'A53': 'PRO-CTCAE',
    'A54': 'Ped-PRO-CTCAE',
}
_PARENT: Final = {
    'code': 'rdfs:subClassOf',
    'type': 'parent',
    'mark': 'hierarchical',
    'hierarchy': {'of': 'terminology'},
    'edges': ['stated', 'defining'],
}
_CLASSIFICATION: Final = {'by': 'oncospec', 'decision': 'D22', 'decided': '2026-12-23'}
_MEMBERS: Final = ('classification', 'kinds', 'license', 'state', 'unmatched')
_INVALID: Final = (http.HTTPStatus.BAD_REQUEST, '/problems/invalid-request')
_ABSENT: Final = '(absent)'

type _Body = dict[str, Any]


@dataclass(frozen=True)
class Release:
    """What the check takes from the OWL file: each declared kind's label (None without one), by code."""

    version: str
    labels: dict[str, str | None]
    concept: str


def _number(code: str) -> int:
    return int(code[1:])


def top_level(path: Path) -> Iterator[Element]:
    """Each child of the file's root, whole, dropped again after it is read."""
    events = iterparse(path, events=('start', 'end'))
    _, root = next(events)
    depth = 0
    for event, element in events:
        depth += 1 if event == 'start' else -1
        if event == 'end' and depth == 0:
            yield element
            root.clear()


def _code(element: Element, letter: str) -> str | None:
    """The code the element is about, where it is one of `letter`'s."""
    code = element.get(_ABOUT, '').rpartition('#')[2]
    return code if code.startswith(letter) and _CODE.fullmatch(code) else None


def read_release(path: Path) -> Release:
    """A file without a version or a concept gives '' for it, which no service's answer agrees with."""
    version = concept = ''
    labels: dict[str, str | None] = {}
    for element in top_level(path):
        if element.tag == f'{_OWL}Ontology':
            version = element.findtext(f'{_OWL}versionInfo', '')
        elif element.tag == f'{_OWL}Class':
            concept = concept or _code(element, 'C') or ''
        elif (letter := _DECLARED.get(element.tag)) and (code := _code(element, letter)):
            labels[code] = element.findtext(_LABEL)
    return Release(version, labels, concept)


def _ordered(labels: dict[str, str | None], letter: str) -> list[str]:
    return sorted((code for code in labels if code.startswith(letter)), key=_number)


def _marked(code: str) -> _Body:
    """D22's mark of a code, never read from its label."""
    if code == 'A3':
        return {'mark': 'hierarchical', 'hierarchy': {'of': 'role'}}
    if code in _SOURCES:
        return {'mark': 'hierarchical', 'hierarchy': {'of': 'source', 'source': _SOURCES[code]}}
    return {'mark': 'excluding' if code in EXPECTED else 'ordinary'}


def expected_kinds(release: Release) -> list[_Body]:
    kinds: list[_Body] = [dict(_PARENT)]
    for letter, kind in (('R', 'role'), ('A', 'association')):
        for code in _ordered(release.labels, letter):
            label = release.labels[code]
            named = {} if label is None else {'label': label}
            kinds.append({'code': code, 'type': kind, **named, **_marked(code)})
    return kinds


def expected_unmatched(release: Release) -> list[_Body]:
    unmatched: list[_Body] = []
    for code, expected in EXPECTED.items():
        entry = {'code': code, 'expected': expected}
        if code not in release.labels:
            unmatched.append({**entry, 'reason': 'undeclared'})
        elif (label := release.labels[code]) != expected:
            unmatched.append({**entry, 'reason': 'label', **({} if label is None else {'label': label})})
    return unmatched


def _misplaced(expected: list[str], served: list[str]) -> list[str]:
    """The codes of both lists that are outside the runs the two have in common."""
    matcher = SequenceMatcher(None, expected, served, autojunk=False)
    kept = {code for block in matcher.get_matching_blocks() for code in served[block.b : block.b + block.size]}
    return [code for code in dict.fromkeys(served) if code in set(expected) - kept]


def _entry_failures(name: str, served: _Body, expected: _Body) -> list[str]:
    return [
        f'{name} {expected["code"]}: {key} {served.get(key, _ABSENT)!r}, expected {expected.get(key, _ABSENT)!r}'
        for key in dict.fromkeys([*expected, *served])
        if served.get(key, _ABSENT) != expected.get(key, _ABSENT)
    ]


def list_failures(name: str, served: object, expected: list[_Body]) -> list[str]:
    """Every difference of a served list from the expected one, whole and in order, by code."""
    if not isinstance(served, list):
        return [f'{name}: not a list']
    entries = cast('list[_Body]', served)
    codes = [str(entry.get('code')) for entry in entries]
    wanted = {entry['code']: entry for entry in expected}
    failures = [f'{name} {code}: missing' for code in wanted if code not in codes]
    failures += [f'{name} {code}: not expected from the file' for code in dict.fromkeys(codes) if code not in wanted]
    failures += [f'{name} {code}: served twice' for code in dict.fromkeys(codes) if codes.count(code) > 1]
    failures += [f'{name} {code}: in the wrong place' for code in _misplaced(list(wanted), codes)]
    for code, entry in zip(codes, entries, strict=True):
        failures += _entry_failures(name, entry, wanted[code]) if code in wanted else []
    return failures


class Check(ABC):
    """The requests of one run on `route`, which answers one whole list of the release at `version`: their failures,
    the pinned answer's size and its timed requests. A subclass names the answer's `members` and compares the ones
    beside `state` and `license` with the file (`content_failures`)."""

    def __init__(self, client: Client, version: str, route: str, members: Sequence[str]) -> None:
        self.client: Final = client
        self.state: Final = {'terminology': 'ncit', 'version': version}
        self.root: Final = f'/terminology/ncit@{version}'
        self.route: Final = route
        self.path: Final = f'{self.root}/{route}'
        self.members: Final = sorted(members)
        self.failures: Final[list[str]] = []
        self.times: Final[list[float]] = []
        self.bytes: int | None = None

    @abstractmethod
    def content_failures(self, body: _Body) -> list[str]:
        """Every difference of the answer's own members from the file."""

    def fetch(self, method: str, path: str) -> tuple[int, str | None, bytes]:
        """The status, `ETag` and body of a request on a connection of its own."""
        connection = self.client.connection
        connection.close()  # the request opens it again
        connection.request(method, f'{self.client.prefix}{path}')
        response = connection.getresponse()
        return response.status, response.getheader('ETag'), response.read()

    def state_failures(self, body: _Body, where: str) -> list[str]:
        state = cast('_Body', body.get('state') or {})
        served = {key: state.get(key) for key in self.state}
        return [] if served == self.state else [f'{where}: state {served}, the file {self.state}']

    def answer_failures(self, body: _Body) -> list[str]:
        failures = self.state_failures(body, 'pinned')
        if sorted(body) != self.members:
            failures.append(f'pinned: members {sorted(body)}, expected {self.members}')
        if not body.get('license'):
            failures.append('pinned: no license')
        return failures + self.content_failures(body)

    def pinned(self) -> _Body | None:
        """The pinned answer compared, and HEAD against GET's headers; the answer, if it was 200."""
        status, etag, content = self.fetch('GET', self.path)
        head, head_etag, _ = self.fetch('HEAD', self.path)
        if (head, head_etag) != (http.HTTPStatus.OK, etag):
            self.failures.append(f'HEAD: HTTP {head} with ETag {head_etag}, GET has ETag {etag}')
        if status != http.HTTPStatus.OK:
            self.failures.append(f'pinned: HTTP {status} for {self.path}')
            return None
        self.bytes = len(content)
        body = cast('_Body', json.loads(content))
        self.failures.extend(self.answer_failures(body))
        return body

    def current(self, pinned: _Body | None) -> None:
        status, body, _ = self.client.get(f'/terminology/ncit@current/{self.route}')
        if status != http.HTTPStatus.OK:
            self.failures.append(f'current: HTTP {status}')
            return
        self.failures.extend(self.state_failures(body, 'current'))
        if pinned is not None and body != pinned:
            self.failures.append('current: the answer differs from the pinned one')

    def refused(self, path: str, *words: str) -> None:
        """`path` must be refused as an invalid request, its `detail` holding each of `words`."""
        status, body, _ = self.client.get(path)
        problem: _Body = body or {}
        detail = str(problem.get('detail'))
        if (status, problem.get('type')) != _INVALID or not all(word in detail for word in words):
            wanted = f'{_INVALID[0].value} {_INVALID[1]} naming {list(words)}'
            self.failures.append(f'HTTP {status} {problem.get("type")} {detail!r}, not {wanted}, for {path}')

    def warm(self) -> None:
        """Everything asked once, untimed."""
        self.current(self.pinned())
        self.refused(f'{self.path}?cursor=x')

    def timed(self) -> None:
        status, _, seconds = self.client.get(self.path)
        self.times.append(seconds)
        if status != http.HTTPStatus.OK:
            self.failures.append(f'timed: HTTP {status} for {self.path}')

    def judged(self, name: str, *, untimed: bool) -> dict[str, Any]:
        """The timed summary; unless `untimed`, a p95 over the limit is a failure."""
        read = timed_summary(self.times)
        if not untimed and read['p95'] > LIMIT_MS:
            self.failures.append(f'{name}: p95 {read["p95"]} ms, over the limit of {LIMIT_MS} ms')
        return read


class _Kinds(Check):
    """A6's route, and A5's refusal of a kind the release does not declare."""

    def __init__(self, client: Client, release: Release) -> None:
        super().__init__(client, release.version, 'relationship-kinds', _MEMBERS)
        self.release: Final = release

    @override
    def content_failures(self, body: _Body) -> list[str]:
        failures: list[str] = []
        if body.get('classification') != _CLASSIFICATION:
            failures.append(f'pinned: classification {body.get("classification")!r}, expected {_CLASSIFICATION}')
        failures += list_failures('kinds', body.get('kinds'), expected_kinds(self.release))
        return failures + list_failures('unmatched', body.get('unmatched'), expected_unmatched(self.release))

    @override
    def warm(self) -> None:
        super().warm()
        path = f'{self.root}/concepts/{self.release.concept}/relationships?kind='
        for letter in ('R', 'A'):
            highest = max(map(_number, _ordered(self.release.labels, letter)), default=0)
            code = f'{letter}{highest + 1}'
            self.refused(f'{path}{code}', 'kind', code)
        for code in self.release.labels:
            status, _, _ = self.client.get(f'{path}{code}')
            if status != http.HTTPStatus.OK:
                self.failures.append(f'A5 with the declared kind {code}: HTTP {status}')


def run(options: argparse.Namespace) -> dict[str, Any]:
    start = os.getloadavg()  # before this script's own work: reading the file, the warm-up
    started = time.monotonic()
    release = read_release(cast('Path', options.state_dir))  # the OWL file: `command`'s first argument
    reading = round(time.monotonic() - started, 1)
    check = _Kinds(Client(cast('str', options.base_url)), release)
    loads = walk_all(check.client, [check], (_Kinds.warm, _Kinds.timed), options.passes)
    read = check.judged('relationship kinds', untimed=options.untimed)
    return {
        **report_head(check.state, options, (start, *loads), LIMIT_MS),
        'roles': len(_ordered(release.labels, 'R')),
        'associations': len(_ordered(release.labels, 'A')),
        'unlabelled': sorted(code for code, label in release.labels.items() if label is None),
        'kinds': len(expected_kinds(release)),
        'unmatched': expected_unmatched(release),
        'concept': release.concept,
        'bytes': check.bytes,
        'reading_seconds': reading,
        'read': read,
        'failures': check.failures,
    }


def main(argv: Sequence[str]) -> int:
    return command(
        "A6's check of the relationship kinds route through HTTP (D5).", argv, run, second=None, source='owl'
    )


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
