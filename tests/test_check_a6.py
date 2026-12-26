# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# (the answers and the report are JSON)
"""`python -m scripts.check_a6 <Thesaurus.owl> <report.json> --base-url URL [--passes N] [--untimed]` (#40): the
relationship kinds route through HTTP, against the release file's own declarations, timed.

The release is the OWL text below; the service is a fake of the two routes whose answers are stated by hand beside it,
served on a port behind `check_support.Front`. `Front.change` edits a 200 and the fake's `plant` replaces any answer,
so each fault is planted where the script reads it. Times come from a clock that moves only when `Front` answers.

Not seen: the real service and the full release (that run is recorded by hand), and real durations.
"""

from dataclasses import dataclass
import json
import time
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from urllib.parse import parse_qs

import pytest

from scripts import check_a6
from tests.check_support import Front
from tests.service_support import serving

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from starlette.types import Receive
    from starlette.types import Scope
    from starlette.types import Send

type Body = dict[str, Any]
type Edit = Callable[[Body], object]

ROOT: Final = '/terminology/ncit@26.09d'
PINNED: Final = f'{ROOT}/relationship-kinds'
CURRENT: Final = '/terminology/ncit@current/relationship-kinds'
STATE: Final = {'terminology': 'ncit', 'version': '26.09d', 'date': 'September 28, 2026'}


def declared(element: str, code: str, label: str | None) -> str:
    text = '' if label is None else f'<rdfs:label>{label}</rdfs:label>'
    return f'<owl:{element} rdf:about="http://example.org/Thesaurus.owl#{code}">{text}</owl:{element}>'


def owl(roles: dict[str, str | None], associations: dict[str, str | None], late: str = '') -> str:
    """A release of these declarations, then one concept, then `late`. An annotation property among them and a class
    before the concept have no code, so neither is read."""
    return ''.join(
        [
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"',
            ' xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#" xmlns:owl="http://www.w3.org/2002/07/owl#">',
            '<owl:Ontology><owl:versionInfo>26.09d</owl:versionInfo></owl:Ontology>',
            declared('AnnotationProperty', 'P90', 'FULL_SYN'),
            declared('AnnotationProperty', 'hasDbXref', None),
            declared('AnnotationProperty', 'Alternate_Name', None),
            *(declared('AnnotationProperty', code, label) for code, label in associations.items()),
            *(declared('ObjectProperty', code, label) for code, label in roles.items()),
            '<owl:Class/>',
            '<owl:Class rdf:about="http://example.org/Thesaurus.owl#C12">',
            '<owl:Class rdf:about="http://example.org/Thesaurus.owl#C99"/></owl:Class>',
            declared('Class', 'C13', None),
            late,
            '</rdf:RDF>',
        ]
    )


_OVERRIDDEN: Final = (
    'Primary_Anatomic_Site Metastatic_Anatomic_Site Normal_Tissue_Origin Normal_Cell_Origin Abnormal_Cell '
    'Molecular_Abnormality Cytogenetic_Abnormality Finding'
)
_EXCLUDING: Final = {f'R{n}': f'Disease_Excludes_{what}' for n, what in enumerate(_OVERRIDDEN.split(), start=135)}
ROLES: Final[dict[str, str | None]] = {'R900': 'Disease_Excludes_Something', 'R10': None, 'R2': 'Has_Part'}
ROLES_ALL: Final = {**ROLES, 'R156': None, **_EXCLUDING}
"""Declared out of order; R156 is one of D22's, here without its label."""
_SOURCED: Final = {
    'A10': ('Has_CDRH_Parent', 'CDRH'),
    'A11': ('Has_NICHD_Parent', 'NICHD'),
    'A15': ('Has_CTCAE_5_Parent', 'CTCAE_5'),
    'A16': ('Has_INC_Parent', 'INC'),
    'A53': ('Has_PRO-CTCAE_Parent', 'PRO-CTCAE'),
    'A54': ('Has_Ped-PRO-CTCAE_Parent', 'Ped-PRO-CTCAE'),
}
ASSOCIATIONS: Final[dict[str, str | None]] = {
    'A3': 'Role_Parent',
    **{code: label for code, (label, _) in _SOURCED.items()},
    'A2': 'Role_Has_Range',
}
"""A3 is labelled otherwise than D22 expects."""


def role(code: str, label: str | None, mark: str = 'ordinary') -> Body:
    return {'code': code, 'type': 'role', **({} if label is None else {'label': label}), 'mark': mark}


def association(code: str, label: str, hierarchy: Body | None = None) -> Body:
    marked = {'mark': 'ordinary'} if hierarchy is None else {'mark': 'hierarchical', 'hierarchy': hierarchy}
    return {'code': code, 'type': 'association', 'label': label, **marked}


def answer() -> Body:
    """The route's answer for `ROLES_ALL` and `ASSOCIATIONS`, by hand."""
    return {
        'state': dict(STATE),
        'license': {'spdx': 'CC-BY-4.0'},
        'classification': {'by': 'oncospec', 'decision': 'D22', 'decided': '2026-12-23'},
        'kinds': [
            {
                'code': 'rdfs:subClassOf',
                'type': 'parent',
                'mark': 'hierarchical',
                'hierarchy': {'of': 'terminology'},
                'edges': ['stated', 'defining'],
            },
            role('R2', 'Has_Part'),
            role('R10', None),
            *(role(code, label, 'excluding') for code, label in _EXCLUDING.items()),
            role('R156', None, 'excluding'),
            role('R900', 'Disease_Excludes_Something'),
            association('A2', 'Role_Has_Range'),
            association('A3', 'Role_Parent', {'of': 'role'}),
            *(association(code, label, {'of': 'source', 'source': of}) for code, (label, of) in _SOURCED.items()),
        ],
        'unmatched': [
            {'code': 'R156', 'expected': 'Allele_Absent_From_Wild-type_Chromosomal_Location', 'reason': 'label'},
            {'code': 'A3', 'expected': 'Role_Has_Parent', 'reason': 'label', 'label': 'Role_Parent'},
        ],
    }


class Fake:
    """The kinds route and A5's kind check as an ASGI app. `plant` may replace any answer's status and body."""

    def __init__(self) -> None:
        self.kinds: Body = answer()
        self.etag: Callable[[str], str] = lambda _method: '"e"'
        self.plant: Callable[[str, str, int, Body], tuple[int, Body]] = lambda _method, _url, status, body: (
            status,
            body,
        )

    def answered(self, path: str, query: dict[str, list[str]]) -> tuple[int, Body]:
        declared_codes = {entry['code'] for entry in answer()['kinds'][1:]}
        if path in {PINNED, CURRENT}:
            return (400, {'type': '/problems/invalid-request'}) if query else (200, self.kinds)
        if path == f'{ROOT}/concepts/C12/relationships':
            kind = query['kind'][0]
            if kind in declared_codes:
                return 200, {'relationships': []}
            return 400, {'type': '/problems/invalid-request', 'detail': f'kind {kind} is not declared'}
        return 404, {'type': '/problems/not-found'}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        del receive
        if scope['type'] != 'http':
            return
        query = scope['query_string'].decode()
        url = scope['path'] + (f'?{query}' if query else '')
        method = scope['method']
        status, body = self.plant(method, url, *self.answered(scope['path'], parse_qs(query)))
        kind = b'application/json' if status == 200 else b'application/problem+json'
        headers = [(b'content-type', kind), (b'etag', self.etag(method).encode())]
        await send({'type': 'http.response.start', 'status': status, 'headers': headers})
        await send({'type': 'http.response.body', 'body': json.dumps(body).encode()})


@dataclass
class Run:
    directory: Path
    front: Front
    fake: Fake
    url: str

    def __call__(self, *extra: str, release: str | None = None) -> tuple[int, Body]:
        """The script's exit status and its report."""
        source = self.directory / 'Thesaurus.owl'
        _ = source.write_text(release or owl(ROLES_ALL, ASSOCIATIONS), encoding='utf-8')
        report = self.directory / 'report.json'
        status = check_a6.main([str(source), str(report), '--base-url', self.url, *extra])
        return status, json.loads(report.read_text(encoding='utf-8'))


@pytest.fixture
def check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Run]:
    fake = Fake()
    front = Front(fake)
    monkeypatch.setattr(time, 'perf_counter', lambda: front.now)
    with serving(front) as port:
        yield Run(tmp_path, front, fake, f'http://127.0.0.1:{port}')


def failed(run: Run, *failures: str, release: str | None = None) -> None:
    """The check fails with exactly `failures`, each given by a part of its text."""
    status, report = run('--passes', '1', '--untimed', release=release)
    assert status == 1
    assert len(report['failures']) == len(failures), report['failures']
    for failure, part in zip(report['failures'], failures, strict=True):
        assert part in failure, report['failures']


def test_a_service_that_agrees_passes_and_the_report_holds_the_figures(check: Run) -> None:
    """Given a service that answers what the file declares, when the check runs, then it exits 0 and reports the file's
    roles and associations, those without a label, the unmatched codes, the answer's size, the reading's duration and
    the limit. What the file holds without a code is neither a kind nor the concept."""
    status, report = check('--passes', '2')

    assert (status, report['failures']) == (0, [])
    assert [report[key] for key in ('roles', 'associations', 'kinds', 'concept')] == [12, 8, 21, 'C12']
    assert report['unlabelled'] == ['R10', 'R156']
    assert report['unmatched'] == answer()['unmatched']
    assert report['bytes'] == len(json.dumps(answer()))
    assert report['read']['n'] == 2
    assert report['limit_ms'] == 300
    assert report['reading_seconds'] >= 0
    assert check.front.urls().count(PINNED) == 4  # warm GET, HEAD and the two passes


def test_every_declared_kind_and_one_undeclared_of_each_form_is_asked_of_a5(check: Run) -> None:
    """Given the file's 20 declared kinds, when the check runs, then A5 is asked on the first concept with each of them
    and with R901 and A55, one past the highest."""
    _ = check('--passes', '1')

    prefix = f'{ROOT}/concepts/C12/relationships?kind='
    asked = sorted(url.removeprefix(prefix) for url in check.front.urls() if url.startswith(prefix))
    assert asked == sorted([*ROLES_ALL, *ASSOCIATIONS, 'R901', 'A55'])


def test_a_release_without_d22_s_codes_expects_all_16_unmatched_in_order(check: Run) -> None:
    """Given a release that declares none of D22's codes and a service that names none, when the check runs, then each
    of the 16 is reported missing from `unmatched`, roles first."""
    check.fake.kinds['unmatched'] = []

    status, report = check('--passes', '1', '--untimed', release=owl({}, {}))

    missing = [line.split()[1].rstrip(':') for line in report['failures'] if line.startswith('unmatched')]
    assert status == 1
    assert missing == [*_EXCLUDING, 'R156', 'A3', *_SOURCED]
    assert {entry['reason'] for entry in report['unmatched']} == {'undeclared'}


def test_a_declaration_after_the_first_concept_is_expected_too(check: Run) -> None:
    """Given a role declared after the concepts, when the service does not serve it, then the check names it."""
    release = owl(ROLES_ALL, ASSOCIATIONS, late=declared('ObjectProperty', 'R901', 'Late'))

    status, report = check('--passes', '1', '--untimed', release=release)

    assert status == 1
    assert 'kinds R901: missing' in report['failures']


def kinds(body: Body) -> list[Body]:
    return body['kinds']


def entry(body: Body, code: str) -> Body:
    return next(kind for kind in kinds(body) if kind['code'] == code)


def moved(body: Body) -> None:
    kinds(body).insert(1, kinds(body).pop())


FAULTS: Final[dict[str, tuple[Edit, list[str]]]] = {
    'a kind missing': (lambda body: kinds(body).remove(entry(body, 'R10')), ['kinds R10: missing']),
    'the parents missing': (lambda body: kinds(body).pop(0), ['kinds rdfs:subClassOf: missing']),
    'a kind extra': (lambda body: kinds(body).append(role('R77', 'X')), ['kinds R77: not expected']),
    'a kind twice': (
        lambda body: kinds(body).append(entry(body, 'A2')),
        ['kinds A2: served twice'],
    ),
    'a kind in the wrong place': (moved, ['kinds A54: in the wrong place']),
    'a label': (lambda body: entry(body, 'R2').update(label='Part'), ["kinds R2: label 'Part', expected 'Has_Part'"]),
    'a member the file lacks, null': (
        lambda body: entry(body, 'R10').update(label=None),
        ["kinds R10: label None, expected '(absent)'"],
    ),
    'a label invented': (lambda body: entry(body, 'R10').update(label=''), ["kinds R10: label ''"]),
    'a mark': (lambda body: entry(body, 'R142').update(mark='ordinary'), ["kinds R142: mark 'ordinary'"]),
    'a mark read from the label': (
        lambda body: entry(body, 'R900').update(mark='excluding'),
        ["kinds R900: mark 'excluding'"],
    ),
    'a hierarchy': (lambda body: entry(body, 'A3').update(hierarchy={'of': 'terminology'}), ['kinds A3: hierarchy']),
    'a hierarchy dropped': (lambda body: entry(body, 'A10').pop('hierarchy'), ["hierarchy '(absent)'"]),
    'a source': (
        lambda body: entry(body, 'A54').update(hierarchy={'of': 'source', 'source': 'PRO-CTCAE'}),
        ['kinds A54: hierarchy'],
    ),
    'an unmatched missing': (lambda body: body['unmatched'].pop(0), ['unmatched R156: missing']),
    'an unmatched extra': (
        lambda body: body['unmatched'].append({'code': 'A10'}),
        ['unmatched A10: not expected'],
    ),
    'an unmatched reason': (
        lambda body: body['unmatched'][1].update(reason='undeclared'),
        ["unmatched A3: reason 'undeclared'"],
    ),
    'unmatched out of order': (lambda body: body['unmatched'].reverse(), ['unmatched A3: in the wrong place']),
    'kinds no list': (lambda body: body.update(kinds=None), ['kinds: not a list']),
    'the classification': (lambda body: body['classification'].update(decision='D2'), ["'decision': 'D2', 'decided'"]),
    'no licence': (lambda body: body.pop('license'), ['members', 'no license']),
    'a member more': (lambda body: body.update(total=21), ['members']),
}


@pytest.mark.parametrize(('edit', 'words'), list(FAULTS.values()), ids=list(FAULTS))
def test_a_fault_in_the_answer_fails_naming_it(check: Run, edit: Edit, words: list[str]) -> None:
    """Given the service's answer, pinned and current, with one fault, when the check runs, then it exits 1 and names
    the fault and nothing else."""
    _ = edit(check.fake.kinds)

    failed(check, *words)


def test_another_version_in_the_state_fails_pinned_and_current(check: Run) -> None:
    """Given a service whose state is another release, when the check runs, then both reads say so."""
    check.fake.kinds['state']['version'] = '26.09e'

    failed(check, 'pinned: state', 'current: state')


def test_a_current_answer_that_is_not_the_pinned_one_fails(check: Run) -> None:
    """Given `current` answering without a kind, when the check runs, then it says the two differ."""

    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if url == CURRENT:
            body['kinds'].pop()
        return 200, body

    check.front.change = change

    failed(check, 'current: the answer differs')


A5: Final = f'{ROOT}/concepts/C12/relationships?kind='
UNDECLARED: Final = {'type': '/problems/invalid-request', 'detail': 'kind R901 is not declared'}
STATUSES: Final[dict[str, tuple[str, str, tuple[int, Body], list[str]]]] = {
    'pinned': ('GET', PINNED, (503, {}), ['pinned: HTTP 503', 'timed: HTTP 503']),
    'current': ('GET', CURRENT, (404, {}), ['current: HTTP 404']),
    'HEAD': ('HEAD', PINNED, (405, {}), ['HEAD: HTTP 405']),
    'a query parameter taken': ('GET', f'{PINNED}?cursor=x', (200, {}), ['HTTP 200']),
    'a query parameter, another problem': (
        'GET',
        f'{PINNED}?cursor=x',
        (400, {'type': '/problems/internal'}),
        ['/problems/internal'],
    ),
    'an undeclared kind taken': ('GET', f'{A5}R901', (200, {}), ['HTTP 200']),
    'the kind not named': (
        'GET',
        f'{A5}R901',
        (400, {**UNDECLARED, 'detail': 'kind is not declared'}),
        ["naming ['kind', 'R901']"],
    ),
    'a declared kind refused': ('GET', f'{A5}R10', (400, UNDECLARED), ['declared kind R10: HTTP 400']),
}


@pytest.mark.parametrize(('method', 'target', 'served', 'words'), list(STATUSES.values()), ids=list(STATUSES))
def test_a_request_answered_otherwise_fails_naming_it(
    check: Run, method: str, target: str, served: tuple[int, Body], words: list[str]
) -> None:
    """Given one request answered with another status or problem, when the check runs, then it names it."""
    check.fake.plant = lambda how, url, status, body: served if (how, url) == (method, target) else (status, body)

    failed(check, *words)


def test_a_head_with_another_etag_fails(check: Run) -> None:
    """Given HEAD answering with another `ETag` than GET, when the check runs, then it says so."""
    check.fake.etag = lambda method: f'"{method}"'

    failed(check, 'HEAD: HTTP 200 with ETag "HEAD", GET has ETag "GET"')


@pytest.mark.parametrize(
    ('seconds', 'options', 'status'),
    [(0.3, (), 0), (0.301, (), 1), (0.301, ('--untimed',), 0)],
    ids=['at the limit', 'over', 'over but untimed'],
)
def test_the_p95_of_the_timed_reads_is_held_to_the_limit(
    check: Run, seconds: float, options: tuple[str, ...], status: int
) -> None:
    """Given timed reads of the pinned route at or over 300 ms and the warm-up fast, when the check runs, then only an
    over-limit timed run fails, naming the p95."""
    check.front.seconds = lambda url, times: seconds if url == PINNED and times >= 2 else 0.001

    got, report = check('--passes', '3', *options)

    assert got == status
    assert report['failures'] == (['relationship kinds: p95 301.0 ms, over the limit of 300.0 ms'] if status else [])
