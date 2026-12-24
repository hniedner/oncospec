# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (the answers are JSON and schemathesis's loader is untyped)
"""Behaviour of `GET|HEAD /terminology/{t}@{v}/concepts/{code}/parents` and `/children` (A4, #35), through the
service: the answer's shape, the walk over its pages, the cursor and the query.

The rules these routes share with the others (tag, 304, lifetime, HEAD, trace context, CORS, 405, 404, 501, 503) are
in test_service_http.py and test_service_problems.py.
"""

import base64
import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from urllib.parse import parse_qsl
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
import pytest
import schemathesis

from oncospec import store
from oncospec.service import create_app
from scripts.reference_queries import Reference
from tests.hierarchy_support import BOTH
from tests.hierarchy_support import CHILDREN
from tests.hierarchy_support import FEW
from tests.hierarchy_support import HUNDRED
from tests.hierarchy_support import HUNDRED_CHILDREN
from tests.hierarchy_support import MANY
from tests.hierarchy_support import MANY_PARENTS
from tests.hierarchy_support import TOP
from tests.hierarchy_support import load_hierarchy
from tests.service_support import CONTRACT
from tests.service_support import assert_problem
from tests.service_support import concept_path
from tests.store_support import SYNTHETIC_VERSION

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from httpx2 import Response

    from oncospec.store import State
    from tests.service_support import Reader
    from tests.store_support import Database

ROUTES: Final = ('parents', 'children')


def path(code: str, route: str, version: str = '26.09d') -> str:
    return f'{concept_path(code, version)}/{route}'


def answered(client: TestClient, url: str) -> dict[str, Any]:
    """The 200 answer's body."""
    response = client.get(url)
    assert response.status_code == 200, response.text
    return response.json()


def assert_conforms(response: Response, route: str) -> None:
    """The response is one the contract allows for the route: its status, headers and body schema."""
    contract = schemathesis.openapi.from_path(CONTRACT)
    _ = contract[f'/terminology/{{t}}@{{v}}/concepts/{{code}}/{route}']['GET'].validate_response(response)


def cursor_of(client: TestClient, url: str) -> str:
    """The `nextCursor` of the page at `url`, which must have a next page."""
    cursor = answered(client, url)['nextCursor']
    assert isinstance(cursor, str)
    return cursor


@pytest.fixture
def tree(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the synthetic hierarchy (26.09d, current), with the same hierarchy loaded as a second version
    that is not current."""
    del reader
    _ = load_hierarchy(database, tmp_path, second=True)
    with TestClient(create_app(), follow_redirects=False) as running:
        yield running


@pytest.mark.parametrize('route', ROUTES)
def test_every_fixture_concepts_list_is_the_references_answered_as_the_contract_states_with_a2s_summaries(
    client: TestClient, loaded: State, tmp_path: Path, route: str
) -> None:
    """Given every concept of the fixture (no list of which is longer than a page), when its parents or children are
    read, then 200 as the contract states, with A2's `state` and `license` of that concept and its `code`; the items
    are those `scripts/reference_queries.py` reads from the state's files, in its order and with its edges, each with
    A2's summary of that concept (its `code` alone where the reference has no document); `total` is the reference's,
    and there is no next page."""
    del loaded
    reference = Reference(tmp_path / 'state')
    query = reference.parents if route == 'parents' else reference.children
    items = 0

    for code in sorted(reference.concepts):
        expected = query(code, limit=len(reference.concepts) + 100)
        response = client.get(path(code, route))
        assert response.status_code == 200, code
        assert_conforms(response, route)
        body = response.json()
        concept = answered(client, concept_path(code))
        assert set(body) == {'state', 'license', 'code', route, 'total', 'next', 'nextCursor'}
        assert (body['state'], body['license'], body['code']) == (concept['state'], concept['license'], code)
        assert (body['total'], body['next'], body['nextCursor']) == (expected.total, None, None), code
        assert [item['code'] for item in body[route]] == [related.code for related in expected.related], code
        for item, related in zip(body[route], expected.related, strict=True):
            summary = (
                {'code': related.code}
                if related.document is None
                else answered(client, concept_path(related.code))['concept']
            )
            assert item == summary | {'edges': list(related.edges)}, code
        items += len(body[route])

    assert len(reference.concepts) == 31
    assert items > 0


def test_a_list_names_each_related_concept_with_its_edges(client: TestClient) -> None:
    """Given C3810, whose definition names C3263 (a concept of the fixture, with a status) and C27574 (none), when its
    parents are read, then exactly those two, by code number."""
    body = answered(client, path('C3810', 'parents'))

    assert body['parents'] == [
        {'code': 'C3263', 'name': 'Neoplasm by Site', 'status': ['Header_Concept'], 'edges': ['defining']},
        {'code': 'C27574', 'edges': ['defining']},
    ]
    assert body['total'] == 2


def test_retired_deprecated_unnamed_and_twice_linked_children_are_shown_as_a2_shows_them(tree: TestClient) -> None:
    """Given C7's children with a retired and deprecated one (C20), one with two statuses (C22), one without a
    preferred name (C23) and one linked by both kinds (C188), then each item is A2's summary of it plus its edges, and
    C188 comes once."""
    children = answered(tree, path(TOP, 'children'))['children']
    by_code = {item['code']: item for item in children}

    for code in ('C20', 'C22', 'C23'):
        summary = answered(tree, concept_path(code))['concept']
        assert by_code[code] == summary | {'edges': ['stated']}
    assert by_code['C20']['deprecated'] is True
    assert 'name' not in by_code['C23']
    assert [item['edges'] for item in children if item['code'] == BOTH] == [['stated', 'defining']]


@pytest.mark.parametrize(
    ('code', 'route', 'expected'),
    [(TOP, 'children', CHILDREN), (MANY, 'parents', MANY_PARENTS)],
    ids=['205 children', '101 parents'],
)
@pytest.mark.parametrize('version', ['26.09d', 'current'])
def test_following_next_walks_the_whole_list_once_in_order_on_the_release_first_read(
    tree: TestClient, code: str, route: str, expected: list[str], version: str
) -> None:
    """Given a list longer than one page, when it is read, pinned or as `current`, and `next` is followed to the end,
    then the pages hold 100 items but the last, together every item once by code number, each states the whole list's
    `total`, `next` is the path of the same list of 26.09d with `nextCursor` as its one query parameter, and both are
    null on the last page."""
    url: str | None = path(code, route, version)
    sizes: list[int] = []
    seen: list[str] = []

    while url is not None and len(sizes) < len(expected):
        response = tree.get(url)
        assert response.status_code == 200, response.text
        assert_conforms(response, route)
        body = response.json()
        assert body['total'] == len(expected)
        assert body['state']['version'] == '26.09d'
        sizes.append(len(body[route]))
        seen += [item['code'] for item in body[route]]
        url = body['next']
        if url is None:
            assert body['nextCursor'] is None
        else:
            split = urlsplit(url)
            assert (split.scheme, split.netloc, split.path) == ('', '', path(code, route))
            assert parse_qsl(split.query) == [('cursor', body['nextCursor'])]

    assert seen == expected
    assert sizes == [100] * (len(expected) // 100) + [len(expected) % 100]


def test_a_list_of_exactly_one_page_has_no_next(tree: TestClient) -> None:
    """Given C9 with exactly 100 children, when they are read, then all 100, `total` 100, and `next` and `nextCursor`
    null."""
    body = answered(tree, path(HUNDRED, 'children'))

    assert [item['code'] for item in body['children']] == HUNDRED_CHILDREN
    assert (body['total'], body['next'], body['nextCursor']) == (100, None, None)


@pytest.mark.parametrize(('code', 'route'), [(TOP, 'parents'), (FEW, 'children')], ids=['a root', 'a leaf'])
def test_a_roots_parents_and_a_leafs_children_are_an_empty_list(tree: TestClient, code: str, route: str) -> None:
    """Given a root's parents or a leaf's children, then 200 with `[]`, `total` 0, and `next` and `nextCursor`
    null."""
    body = answered(tree, path(code, route))

    assert (body[route], body['total'], body['next'], body['nextCursor']) == ([], 0, None, None)


def test_a_current_read_names_the_pinned_url_of_the_page_it_answered(tree: TestClient) -> None:
    """Given `current`, when the first and the second page of C7's children are read, then `Content-Location` is the
    pinned URL of the same read, the cursor included; a pinned read has none."""
    first = tree.get(path(TOP, 'children', 'current'))
    assert first.status_code == 200
    query = f'?cursor={first.json()["nextCursor"]}'
    second = tree.get(path(TOP, 'children', 'current') + query)

    assert first.headers['content-location'] == path(TOP, 'children')
    assert second.status_code == 200
    assert second.headers['content-location'] == path(TOP, 'children') + query
    assert 'content-location' not in tree.get(path(TOP, 'children')).headers


def test_a_head_of_a_next_page_answers_the_gets_headers(tree: TestClient) -> None:
    """Given the second page of C7's children, when it is requested by HEAD, then 200 with the GET's `ETag`."""
    url = path(TOP, 'children') + f'?cursor={cursor_of(tree, path(TOP, "children"))}'

    response = tree.head(url)

    assert response.status_code == 200
    assert response.headers['etag'] == tree.get(url).headers['etag']


FOREIGN_CURSORS: Final = {
    "the other list's (children's, on parents)": (path(TOP, 'children'), path(TOP, 'parents')),
    "the other list's (parents', on children)": (path(MANY, 'parents'), path(MANY, 'children')),
    "another concept's": (path(TOP, 'children'), path(HUNDRED, 'children')),
    "another release's": (path(TOP, 'children', SYNTHETIC_VERSION), path(TOP, 'children')),
}
"""Where each cursor was issued, and where it is sent."""


@pytest.mark.parametrize(('issued', 'sent'), FOREIGN_CURSORS.values(), ids=FOREIGN_CURSORS.keys())
def test_a_cursor_issued_for_another_list_concept_or_release_is_an_invalid_request(
    tree: TestClient, issued: str, sent: str
) -> None:
    """Given a cursor that continues one list, when it is sent to another list, concept or release, then 400
    `invalid-request` whose detail names the cursor; where it was issued it is still answered."""
    cursor = cursor_of(tree, issued)

    body = assert_problem(tree.get(f'{sent}?cursor={cursor}'), '/problems/invalid-request')

    assert 'cursor' in body['detail']
    assert tree.get(f'{issued}?cursor={cursor}').status_code == 200


def test_a_current_walk_cannot_continue_on_a_release_made_current_since(tree: TestClient, database: Database) -> None:
    """Given the cursor of a `current` read of 26.09d, when another release is made current and the cursor is sent to
    `current`, then 400 `invalid-request`; on 26.09d, which `next` names, the walk goes on."""
    first = answered(tree, path(TOP, 'children', 'current'))
    database.run(lambda connection: store.activate(connection, 'ncit', SYNTHETIC_VERSION))

    refused = tree.get(path(TOP, 'children', 'current') + f'?cursor={first["nextCursor"]}')

    _ = assert_problem(refused, '/problems/invalid-request')
    assert answered(tree, first['next'])['state']['version'] == '26.09d'


def test_a_refused_cursor_says_why_and_names_the_state_it_was_sent_to(tree: TestClient) -> None:
    """Given a cursor that does not decode, one of another list, one of another concept and one of another release,
    when each is refused, then the four details differ from one another (each says why), and each problem names the
    state that was resolved, with its release's date."""
    children = cursor_of(tree, path(TOP, 'children'))
    second = cursor_of(tree, path(TOP, 'children', SYNTHETIC_VERSION))
    sent = [
        path(TOP, 'children') + '?cursor=AAAA',
        path(TOP, 'parents') + f'?cursor={children}',
        path(HUNDRED, 'children') + f'?cursor={children}',
        path(TOP, 'children') + f'?cursor={second}',
    ]

    bodies = [assert_problem(tree.get(url), '/problems/invalid-request') for url in sent]

    assert len({body['detail'] for body in bodies}) == 4, bodies
    state = {'terminology': 'ncit', 'version': '26.09d', 'date': 'September 28, 2026'}
    assert [body.get('state') for body in bodies] == [state] * 4


BAD_CURSORS: Final = {
    'a length no base64 has': 'A',
    'no JSON': 'AAAA',
    'text': 'aGVsbG8',
    'a JSON list': 'W10',
    'an object without the fields': 'e30',
    'bytes that are no UTF-8': '_____w',
    'a character outside the alphabet': 'AA%2BA',
    'padding': 'e30%3D',
    'empty': '',
    'too long': 'A' * 513,
    'a lone surrogate in the list': 'WyJcdWQ4MDAiLCJuY2l0IiwiMjYuMDlkIiwiQzQ4MzUiLCJDMiJd',
    'five items that are no strings': 'WzEsMiwzLDQsNV0',
}
"""Each decodes to nothing the service issues. The lone surrogate (JSON `"\\ud800"`) cannot be written as UTF-8, so a
detail that echoed it could not be sent."""


@pytest.mark.parametrize('route', ROUTES)
@pytest.mark.parametrize('cursor', BAD_CURSORS.values(), ids=BAD_CURSORS.keys())
def test_a_cursor_that_does_not_decode_or_breaks_the_contracts_form_is_an_invalid_request(
    client: TestClient, cursor: str, route: str
) -> None:
    """Given a cursor that does not decode to what the service issues, or that breaks the contract's pattern or
    length, then 400 `invalid-request` whose detail names the cursor, never a server error."""
    body = assert_problem(client.get(f'{path("C4835", route)}?cursor={cursor}'), '/problems/invalid-request')

    assert 'cursor' in body['detail']


def encoded(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).rstrip(b'=').decode()


def parts_of(cursor: str) -> list[str]:
    """What an issued cursor holds: the list, terminology, version, concept and last code served."""
    return json.loads(base64.urlsafe_b64decode(cursor + '=' * (-len(cursor) % 4)))


OUTSIDE_THE_CONTRACTS_FORM: Final[dict[str, Callable[[str], str]]] = {
    'a character the decoder would skip': lambda cursor: f'{cursor[:8]}.{cursor[8:]}',
    'base64 padding': lambda cursor: cursor + '=' * (-len(cursor) % 4 or 4),
    'longer than 512 characters': lambda cursor: encoded(json.dumps(parts_of(cursor)) + ' ' * 400),
}
"""Each rewrites an issued cursor so that it still decodes to what was issued: only the contract's pattern or length
refuses it."""


@pytest.mark.parametrize('rewrite', OUTSIDE_THE_CONTRACTS_FORM.values(), ids=OUTSIDE_THE_CONTRACTS_FORM.keys())
def test_an_issued_cursor_rewritten_outside_the_contracts_form_is_refused_as_an_invalid_parameter(
    tree: TestClient, rewrite: Callable[[str], str]
) -> None:
    """Given an issued cursor rewritten so that it says the same but breaks the contract's pattern or length, when it
    is sent, then 400 `invalid-request` naming the query parameter; as issued it is answered."""
    cursor = cursor_of(tree, path(TOP, 'children'))
    changed = rewrite(cursor)
    assert changed != cursor

    body = assert_problem(tree.get(path(TOP, 'children'), params={'cursor': changed}), '/problems/invalid-request')

    assert body['detail'].startswith('query cursor: '), body['detail']
    assert tree.get(path(TOP, 'children'), params={'cursor': cursor}).status_code == 200


@pytest.mark.parametrize('after', ['x', ''], ids=['text', 'empty'])
def test_a_cursor_of_the_right_list_whose_last_code_is_no_code_is_an_invalid_request(
    tree: TestClient, after: str
) -> None:
    """Given an issued cursor with its list, release and concept kept and its last code served replaced by something
    that is no code, when it is sent, then 400 `invalid-request` naming the cursor."""
    parts = parts_of(cursor_of(tree, path(TOP, 'children')))
    changed = encoded(json.dumps([*parts[:4], after]))

    body = assert_problem(tree.get(path(TOP, 'children'), params={'cursor': changed}), '/problems/invalid-request')

    assert 'cursor' in body['detail']


@pytest.mark.parametrize('query', ['limit=10', 'view=summary', 'cursor={c}&cursor={c}', 'cursor={c}&color=blue'])
def test_a_query_other_than_one_cursor_is_an_invalid_request(tree: TestClient, query: str) -> None:
    """Given a query parameter other than `cursor`, or a good cursor given twice, then 400 `invalid-request`; the good
    cursor alone is answered."""
    cursor = cursor_of(tree, path(TOP, 'children'))

    _ = assert_problem(tree.get(f'{path(TOP, "children")}?{query.format(c=cursor)}'), '/problems/invalid-request')
    assert tree.get(f'{path(TOP, "children")}?cursor={cursor}').status_code == 200
