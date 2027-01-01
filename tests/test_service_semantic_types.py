# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (the answers are JSON and schemathesis's loader is untyped)
"""`semanticTypes` in every answer that holds a concept's summary as A2 projects it (#159), through the service over a
synthetic release: the values of the concept's P106 entries in the file's order, one twice where the file says it
twice, the member absent where the concept has none and where the release holds no concept of the code.

The release: `ROOT` (two types, one twice) is the parent of `TYPED` (two types, one twice) and of `BARE` (none);
`TYPED` also has `BARE` and `GHOST`, no concept, as parents; `LEAF` (none) is `TYPED`'s child; `SOLO` (one type) and
`LONE` (none) have no parent. `A8` makes `TYPED` and `BARE` value sets.
"""

from typing import TYPE_CHECKING
from typing import Any
from typing import Final

from fastapi.testclient import TestClient
import pytest
import schemathesis

from oncospec import search
from oncospec.service import create_app
from tests.ncit_support import association
from tests.ncit_support import build_document
from tests.ncit_support import declaration
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import link
from tests.ncit_support import parent
from tests.ncit_support import write_history
from tests.service_support import CONTRACT
from tests.store_support import load_current

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from httpx2 import Response

    from tests.service_support import Reader
    from tests.store_support import Database

ROOT: Final = 'C900001'
TYPED: Final = 'C900002'
BARE: Final = 'C900003'
LEAF: Final = 'C900004'
SOLO: Final = 'C900005'
LONE: Final = 'C900006'
GHOST: Final = 'C900009'

TYPES: Final = {
    ROOT: ['Omega Type', 'Beta Type', 'Omega Type'],
    TYPED: ['Zeta Type', 'Alpha Type', 'Zeta Type'],
    SOLO: ['Single Type'],
}
"""Each concept's P106 values as the file writes them: in no alphabetical order. The others have none."""
ABSENT: Final = 'the member is not there'

BASE: Final = '/terminology/ncit@26.09d'
TEMPLATE: Final = '/terminology/{t}@{v}'


def _concept(code: str, *lines: str) -> str:
    values = ''.join(f'<P106>{value}</P106>' for value in TYPES.get(code, []))
    return klass(code, f'<P108>Gamma {code}</P108>', values, *lines)


def _release() -> str:
    declarations = (
        declaration('owl:AnnotationProperty', 'P108', 'Preferred_Name')
        + declaration('owl:AnnotationProperty', 'P106', 'Semantic_Type')
        + association('A8', 'Concept_In_Subset')
    )
    concepts = (
        _concept(ROOT, link('A8', TYPED))
        + _concept(TYPED, parent(ROOT), parent(BARE), parent(GHOST), link('A8', BARE))
        + _concept(BARE, parent(ROOT), link('A8', TYPED))
        + _concept(LEAF, parent(TYPED), link('A8', TYPED), link('A8', BARE), link('A8', GHOST))
        + _concept(SOLO)
        + _concept(LONE)
    )
    return document(declarations + concepts)


HISTORY_LINES: Final = [
    f'{TYPED}|merge|30-Nov-20|{BARE}',
    f'{TYPED}|split|31-Dec-20|{ROOT}',
    f'{TYPED}|retire|01-Jan-21|{GHOST}',
    f'{GHOST}|create|12-Aug-03|null',
]


@pytest.fixture
def client(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the release, with its history and its search index."""
    del reader
    state = build_document(tmp_path, _release(), history=write_history(tmp_path, *HISTORY_LINES))
    _ = search.build(state, tmp_path / 'index')
    _ = load_current(database, state)
    with TestClient(create_app(search=tmp_path / 'index', search_processes=1), follow_redirects=False) as running:
        yield running


type Items = list[dict[str, Any]]


def _one(url: str) -> Callable[[TestClient], tuple[Response, Items]]:
    def ask(client: TestClient) -> tuple[Response, Items]:
        response = client.get(f'{BASE}/{url}')
        assert response.status_code == 200, response.text
        return response, [response.json()['concept']]

    return ask


def _listed(url: str, member: str, of: str | None = None) -> Callable[[TestClient], tuple[Response, Items]]:
    """The items of the answer's list `member`, each the concept itself or its member `of`."""

    def ask(client: TestClient) -> tuple[Response, Items]:
        response = client.get(f'{BASE}/{url}')
        assert response.status_code == 200, response.text
        items = response.json()[member]
        return response, items if of is None else [item[of] for item in items]

    return ask


def _nearby(code: str) -> Callable[[TestClient], tuple[Response, Items]]:
    """The concepts of A18's three groups."""

    def ask(client: TestClient) -> tuple[Response, Items]:
        response = client.get(f'{BASE}/concepts:nearby?codes={code}')
        assert response.status_code == 200, response.text
        body = response.json()
        return response, [item for name in ('parents', 'children', 'siblings') for item in body[name]['concepts']]

    return ask


def _batch(view: str) -> Callable[[TestClient], tuple[Response, Items]]:
    def ask(client: TestClient) -> tuple[Response, Items]:
        response = client.post(f'{BASE}/concepts:batchGet?view={view}', json={'codes': [TYPED, BARE, SOLO]})
        assert response.status_code == 200, response.text
        return response, [result['concept'] for result in response.json()['results']]

    return ask


def _history(code: str) -> Callable[[TestClient], tuple[Response, Items]]:
    """A7's concept and the references of its events."""

    def ask(client: TestClient) -> tuple[Response, Items]:
        response = client.get(f'{BASE}/concepts/{code}/history')
        assert response.status_code == 200, response.text
        body = response.json()
        return response, [body['concept'], *(event['reference'] for event in body['events'] if 'reference' in event)]

    return ask


CASES: Final[dict[str, tuple[str, Callable[[TestClient], tuple[Response, Items]], set[str]]]] = {
    'A2 summary': ('/concepts/{code}', _one(f'concepts/{TYPED}'), {TYPED}),
    'A2 summary of a concept without one': ('/concepts/{code}', _one(f'concepts/{BARE}'), {BARE}),
    'A2 full': ('/concepts/{code}', _one(f'concepts/{TYPED}?view=full'), {TYPED}),
    'A2 full of a concept without one': ('/concepts/{code}', _one(f'concepts/{BARE}?view=full'), {BARE}),
    'A3 summary': ('/concepts:batchGet', _batch('summary'), {TYPED, BARE, SOLO}),
    'A3 full': ('/concepts:batchGet', _batch('full'), {TYPED, BARE, SOLO}),
    'A4 parents': ('/concepts/{code}/parents', _listed(f'concepts/{TYPED}/parents', 'parents'), {ROOT, BARE, GHOST}),
    'A4 children': ('/concepts/{code}/children', _listed(f'concepts/{ROOT}/children', 'children'), {TYPED, BARE}),
    'A4 ancestors': (
        '/concepts/{code}/ancestors',
        _listed(f'concepts/{LEAF}/ancestors', 'ancestors'),
        {TYPED, ROOT, BARE, GHOST},
    ),
    'A4 descendants': (
        '/concepts/{code}/descendants',
        _listed(f'concepts/{ROOT}/descendants', 'descendants'),
        {TYPED, BARE, LEAF},
    ),
    'A4 paths': (
        '/concepts/{code}/paths',
        _listed(f'concepts/{LEAF}/paths', 'concepts'),
        {LEAF, TYPED, ROOT, BARE, GHOST},
    ),
    'A5 other ends': (
        '/concepts/{code}/relationships',
        _listed(f'concepts/{LEAF}/relationships', 'relationships', 'concept'),
        {TYPED, BARE, GHOST},
    ),
    'A7 concept and references': ('/concepts/{code}/history', _history(TYPED), {TYPED, BARE, ROOT, GHOST}),
    'A7 code without a concept': ('/concepts/{code}/history', _history(GHOST), {GHOST}),
    'A8 hits': (
        '/concepts:search',
        _listed('concepts:search?q=gamma&match=any', 'hits'),
        {ROOT, TYPED, BARE, LEAF, SOLO, LONE},
    ),
    'A9 value set': ('/value-sets/{id}', _one(f'value-sets/{TYPED}'), {TYPED}),
    'A9 members': ('/value-sets/{id}/members', _listed(f'value-sets/{BARE}/members', 'members'), {TYPED, LEAF}),
    'A17 top concepts': ('/top-concepts', _listed('top-concepts', 'topConcepts'), {ROOT, SOLO, LONE}),
    'A18 nearby': ('/concepts:nearby', _nearby(TYPED), {ROOT, BARE, GHOST, LEAF}),
}
"""Per operation: its route in the contract, the request, and the codes whose summaries its answer holds."""


@pytest.mark.parametrize(('route', 'ask', 'codes'), CASES.values(), ids=CASES.keys())
def test_every_summary_of_a_concept_holds_its_semantic_types_as_the_release_states_them(
    client: TestClient, route: str, ask: Callable[[TestClient], tuple[Response, Items]], codes: set[str]
) -> None:
    """Given the release, when the operation is asked, then each summary in its answer holds `semanticTypes` with the
    concept's P106 values in the file's order, repeats kept, and has no such member where the concept has none or the
    release holds no concept of the code; and the answer is one the contract allows."""
    response, items = ask(client)

    assert {item['code']: item.get('semanticTypes', ABSENT) for item in items} == {
        code: TYPES.get(code, ABSENT) for code in codes
    }
    for item in items:
        if 'properties' in item:  # the full view keeps the entries the field is read from
            stated = [entry['value'] for entry in item['properties'] if entry['code'] == 'P106']
            assert stated == TYPES.get(item['code'], [])
    method = response.request.method
    _ = schemathesis.openapi.from_path(CONTRACT)[f'{TEMPLATE}{route}'][method].validate_response(response)
