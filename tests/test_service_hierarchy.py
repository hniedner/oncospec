# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (the answers are JSON and schemathesis's loader is untyped)
"""Behaviour of `GET|HEAD /terminology/{t}@{v}/concepts/{code}/parents` and `/children` (A4, #35), `/ancestors` and
`/descendants` (#36), through the service: the answer's shape, the walk over its pages, the cursor and the query.

The rules these routes share with the others (tag, 304, lifetime, HEAD, trace context, CORS, 405, 404, 501, 503) are
in test_service_http.py and test_service_problems.py.
"""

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
from tests.hierarchy_support import ABSENT
from tests.hierarchy_support import APEX
from tests.hierarchy_support import APEX_DESCENDANTS
from tests.hierarchy_support import BELOW
from tests.hierarchy_support import BELOW_ANCESTORS
from tests.hierarchy_support import BOTH
from tests.hierarchy_support import CHILDREN
from tests.hierarchy_support import FEW
from tests.hierarchy_support import FEW_ANCESTORS
from tests.hierarchy_support import HUNDRED
from tests.hierarchy_support import HUNDRED_CHILDREN
from tests.hierarchy_support import HUNDRED_DESCENDANTS
from tests.hierarchy_support import MANY
from tests.hierarchy_support import MANY_ANCESTORS
from tests.hierarchy_support import MANY_PARENTS
from tests.hierarchy_support import STEP
from tests.hierarchy_support import TOP
from tests.hierarchy_support import TOP_DESCENDANTS
from tests.hierarchy_support import load_hierarchy
from tests.service_support import CONTRACT
from tests.service_support import assert_problem
from tests.service_support import concept_path
from tests.service_support import load_fixture_state
from tests.service_support import stored_documents
from tests.store_support import SYNTHETIC_VERSION

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from httpx2 import Response

    from oncospec.store import State
    from tests.hierarchy_support import Depths
    from tests.service_support import Reader
    from tests.store_support import Database

NEAR: Final = ('parents', 'children')
REACHED: Final = ('ancestors', 'descendants')
ROUTES: Final = (*NEAR, *REACHED)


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


def with_query(url: str, query: str) -> str:
    return f'{url}{"&" if "?" in url else "?"}{query}'


def item_of(client: TestClient, code: str, extra: dict[str, object]) -> dict[str, Any]:
    """The item a list holds for `code`: A2's summary of the concept, `extra` (its edges or depth) and `active`, true
    unless the summary says `deprecated`; `code` and `extra` alone where the state has no concept of the code."""
    response = client.get(concept_path(code))
    if response.status_code == 404:
        return {'code': code} | extra
    assert response.status_code == 200, response.text
    summary = response.json()['concept']
    return summary | extra | {'active': summary.get('deprecated') is not True}


def walk(client: TestClient, url: str, route: str, total: int) -> list[dict[str, Any]]:
    """Every item of the list at `url`, `next` followed to the end, each page stating `total`."""
    following: str | None = url
    found: list[dict[str, Any]] = []
    while following is not None:
        body = answered(client, following)
        assert body['total'] == total, following
        found += body[route]
        assert len(found) <= total, following
        following = body['next']
        assert following is None or body[route], 'an empty page names a next one'
    return found


@pytest.fixture
def tree(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the synthetic hierarchy (26.09d, current), with the same hierarchy loaded as a second version
    that is not current."""
    del reader
    _ = load_hierarchy(database, tmp_path, second=True)
    with TestClient(create_app(), follow_redirects=False) as running:
        yield running


def extra_of(route: str, item: dict[str, Any]) -> dict[str, object]:
    """What a list's item holds beyond the summary and `active`: its edges or its depth."""
    return {key: item[key] for key in (('edges',) if route in NEAR else ('depth',))}


@pytest.mark.parametrize('route', ROUTES)
def test_every_fixture_concepts_list_is_an_answer_the_contract_allows_whose_items_are_a2s_summaries(
    client: TestClient, database: Database, loaded: State, route: str
) -> None:
    """Given every concept of the fixture, when one of its lists is read, then 200 as the contract states, with A2's
    `state` and `license` of that concept, its `code`, and each item its `code` and `edges` or `depth` and, where the
    state has the concept, exactly the fields A2's summary view gives it and `active` (only `code` and `edges` or
    `depth` where it has none)."""
    codes = sorted(stored_documents(database, loaded))
    items = 0

    for code in codes:
        response = client.get(path(code, route))
        assert response.status_code == 200, code
        assert_conforms(response, route)
        body = response.json()
        concept = answered(client, concept_path(code))
        assert set(body) == {'state', 'license', 'code', route, 'total', 'next', 'nextCursor'}
        assert (body['state'], body['license'], body['code']) == (concept['state'], concept['license'], code)
        assert body['total'] == len(body[route])
        assert (body['next'], body['nextCursor']) == (None, None)
        for item in body[route]:
            assert item == item_of(client, item['code'], extra_of(route, item)), code
        items += len(body[route])

    assert len(codes) == 31
    assert items > 0


@pytest.mark.parametrize('route', NEAR)
def test_following_next_gives_every_fixture_concept_the_references_whole_list(
    client: TestClient, loaded: State, tmp_path: Path, route: str
) -> None:
    """Given every concept of the fixture, when its parents or children are read and `next` is followed to the end,
    then the items are those `scripts/reference_queries.py` reads from the state's files, in its order and with its
    edges, each with A2's summary of that concept and `active` (its `code` alone where the reference has no document),
    and every page states the reference's `total`."""
    del loaded
    reference = Reference(tmp_path / 'state')
    query = reference.parents if route == 'parents' else reference.children
    items = 0

    for code in sorted(reference.concepts):
        expected = query(code, limit=len(reference.concepts) + 100)
        assert expected.after is None
        found = walk(client, path(code, route), route, expected.total)
        assert [item['code'] for item in found] == [related.code for related in expected.related], code
        for item, related in zip(found, expected.related, strict=True):
            assert item == item_of(client, related.code, {'edges': list(related.edges)}), code
        items += len(found)

    assert items > 0


ORACLE_STATES: Final = {'fixture': 'state', 'synthetic': 'hierarchy'}
"""Each state the service is run over, and the directory it is built into."""


@pytest.mark.parametrize('state', ORACLE_STATES)
def test_following_next_gives_every_concept_the_references_ancestors_and_descendants(
    database: Database, reader: Reader, tmp_path: Path, state: str
) -> None:
    """Given every concept of the state, when its ancestors and its descendants (whole and to depth 1) are read and
    `next` is followed to the end, then the items are those `scripts/reference_queries.py` reads from the state's
    files, in its order and at its depths, each with A2's summary and `active` (`code` and `depth` alone where the
    state has no such concept), and every page states the reference's `total`."""
    del reader
    _ = (load_fixture_state if state == 'fixture' else load_hierarchy)(database, tmp_path)
    reference = Reference(tmp_path / ORACLE_STATES[state])
    everything = 2 * len(reference.concepts) + 100
    summaries: dict[str, dict[str, Any]] = {}
    items = 0

    with TestClient(create_app(), follow_redirects=False) as client:
        for code in sorted(reference.concepts):
            lists = {
                path(code, 'ancestors'): reference.ancestors(code, limit=everything),
                path(code, 'descendants'): reference.descendants(code, limit=everything),
                path(code, 'descendants') + '?maxDepth=1': reference.descendants(code, max_depth=1, limit=everything),
            }
            for url, expected in lists.items():
                assert expected.after is None
                route = urlsplit(url).path.rsplit('/', 1)[1]
                found = walk(client, url, route, expected.total)
                assert [(item['code'], item['depth']) for item in found] == [
                    (entry.code, entry.depth) for entry in expected.reached
                ], url
                for item in found:
                    if item['code'] not in summaries:
                        summaries[item['code']] = item_of(client, item['code'], {})
                    assert item == summaries[item['code']] | {'depth': item['depth']}, url
                items += len(found)

    assert items > 0


def test_a_list_names_each_related_concept_with_its_edges(client: TestClient) -> None:
    """Given C3810, whose definition names C3263 (a concept of the fixture, with a status) and C27574 (none), when its
    parents are read, then exactly those two, by code number, and only C3263 says whether it is active."""
    body = answered(client, path('C3810', 'parents'))

    assert body['parents'] == [
        {
            'code': 'C3263',
            'name': 'Neoplasm by Site',
            'status': ['Header_Concept'],
            'active': True,
            'edges': ['defining'],
        },
        {'code': 'C27574', 'edges': ['defining']},
    ]
    assert body['total'] == 2


ACTIVE: Final[dict[str, tuple[str, str, str, bool | None]]] = {
    'deprecated child': (TOP, 'children', 'C20', False),
    'deprecated descendant': (TOP, 'descendants', 'C20', False),
    'deprecated parent': (MANY, 'parents', 'C20', False),
    'deprecated ancestor': (MANY, 'ancestors', 'C20', False),
    'deprecated without a status, descendant': (APEX, 'descendants', STEP, False),
    'deprecated without a status, ancestor': (BELOW, 'ancestors', STEP, False),
    'retired by status but not deprecated, child': (TOP, 'children', 'C22', True),
    'retired by status but not deprecated, descendant': (TOP, 'descendants', 'C22', True),
    'no concept, parent': (FEW, 'parents', ABSENT, None),
    'no concept, ancestor': (FEW, 'ancestors', ABSENT, None),
}
"""A list, one item of its first page, and that item's `active` (None: the item has none)."""


@pytest.mark.parametrize(('code', 'route', 'item', 'active'), ACTIVE.values(), ids=ACTIVE.keys())
def test_active_is_false_exactly_on_a_deprecated_concept_and_absent_where_there_is_no_concept(
    tree: TestClient, code: str, route: str, item: str, active: bool | None
) -> None:
    """Given an item of a list, then `active` is false where the release marks the concept `owl:deprecated`, true where
    it does not (whatever its status), and absent, with `deprecated`, where the state has no such concept."""
    [found] = [entry for entry in answered(tree, path(code, route))[route] if entry['code'] == item]

    assert found.get('active') is active
    if active is None:
        assert not {'active', 'deprecated'} & set(found)


def test_retired_deprecated_unnamed_and_twice_linked_children_are_shown_as_a2_shows_them(tree: TestClient) -> None:
    """Given C7's children with a retired and deprecated one (C20), one with two statuses (C22), one without a
    preferred name (C23) and one linked by both kinds (C188), then each item is A2's summary of it plus its edges and
    `active`, and
    C188 comes once."""
    children = answered(tree, path(TOP, 'children'))['children']
    by_code = {item['code']: item for item in children}

    for code in ('C20', 'C22', 'C23'):
        assert by_code[code] == item_of(tree, code, {'edges': ['stated']})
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


REACHED_LISTS: Final[dict[str, tuple[str, str, int | None, Depths]]] = {
    '207 descendants': (TOP, 'descendants', None, TOP_DESCENDANTS),
    '205 descendants within depth 1': (TOP, 'descendants', 1, TOP_DESCENDANTS[:-2]),
    '207 descendants within depth 2': (TOP, 'descendants', 2, TOP_DESCENDANTS),
    '102 descendants': (HUNDRED, 'descendants', None, HUNDRED_DESCENDANTS),
    'exactly one page within depth 1': (HUNDRED, 'descendants', 1, HUNDRED_DESCENDANTS[:100]),
    'a depth no column holds': (TOP, 'descendants', 2**63, TOP_DESCENDANTS),
    '103 ancestors': (MANY, 'ancestors', None, MANY_ANCESTORS),
    'ancestors with one that is no concept': (FEW, 'ancestors', None, FEW_ANCESTORS),
    'descendants by paths of two lengths': (APEX, 'descendants', None, APEX_DESCENDANTS),
    'ancestors by paths of two lengths': (BELOW, 'ancestors', None, BELOW_ANCESTORS),
}


@pytest.mark.parametrize(('code', 'route', 'max_depth', 'expected'), REACHED_LISTS.values(), ids=REACHED_LISTS.keys())
@pytest.mark.parametrize('version', ['26.09d', 'current'])
def test_following_next_walks_the_reached_concepts_by_depth_keeping_max_depth(  # noqa: PLR0913, PLR0917 - the case
    tree: TestClient, code: str, route: str, max_depth: int | None, expected: Depths, version: str
) -> None:
    """Given a list of ancestors or descendants, pinned or as `current`, when it is read and `next` is followed to the
    end, then pages of 100 but the last, every item once by depth then code number; each page states the whole `total`
    and echoes `maxDepth` exactly where the request gave one; `next` is the same list of 26.09d with `nextCursor` and,
    where given, `maxDepth`; both are null on the last page."""
    query = [] if max_depth is None else [('maxDepth', str(max_depth))]
    url: str | None = path(code, route, version) + ('' if max_depth is None else f'?maxDepth={max_depth}')
    sizes: list[int] = []
    seen: Depths = []

    while url is not None and len(sizes) < len(expected):
        response = tree.get(url)
        assert response.status_code == 200, response.text
        assert_conforms(response, route)
        body = response.json()
        assert body['total'] == len(expected)
        assert body['state']['version'] == '26.09d'
        assert body.get('maxDepth') == max_depth
        assert ('maxDepth' in body) is (max_depth is not None)
        sizes.append(len(body[route]))
        seen += [(item['code'], item['depth']) for item in body[route]]
        url = body['next']
        if url is None:
            assert body['nextCursor'] is None
        else:
            split = urlsplit(url)
            assert (split.scheme, split.netloc, split.path) == ('', '', path(code, route))
            assert sorted(parse_qsl(split.query)) == [('cursor', body['nextCursor']), *query]

    assert seen == expected
    full, rest = divmod(len(expected), 100)
    assert sizes == [100] * full + ([rest] if rest else [])


@pytest.mark.parametrize(
    ('code', 'route'),
    [(TOP, 'parents'), (FEW, 'children'), (TOP, 'ancestors'), (BELOW, 'descendants')],
    ids=['a root', 'a leaf', "a root's ancestors", "a leaf's descendants"],
)
def test_a_roots_upward_and_a_leafs_downward_lists_are_empty(tree: TestClient, code: str, route: str) -> None:
    """Given a root's parents or ancestors, or a leaf's children or descendants, then 200 with `[]`, `total` 0, and
    `next` and `nextCursor` null."""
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


def test_a_current_read_of_descendants_names_the_pinned_url_with_its_max_depth_and_cursor(tree: TestClient) -> None:
    """Given `current`, when the second page of C7's descendants within depth 2 is read, then `Content-Location` is the
    pinned URL of the same read, `maxDepth` and cursor included."""
    url = path(TOP, 'descendants', 'current') + '?maxDepth=2'
    cursor = cursor_of(tree, url)

    response = tree.get(f'{url}&cursor={cursor}')

    assert response.status_code == 200, response.text
    location = urlsplit(response.headers['content-location'])
    assert location.path == path(TOP, 'descendants')
    assert sorted(parse_qsl(location.query)) == [('cursor', cursor), ('maxDepth', '2')]


@pytest.mark.parametrize(
    'listed',
    [path(TOP, 'children'), path(MANY, 'ancestors'), path(TOP, 'descendants') + '?maxDepth=2'],
    ids=['children', 'ancestors', 'descendants within a depth'],
)
def test_a_head_of_a_next_page_answers_the_gets_headers(tree: TestClient, listed: str) -> None:
    """Given the second page of a list, when it is requested by HEAD, then 200 with the GET's `ETag`."""
    url = with_query(listed, f'cursor={cursor_of(tree, listed)}')

    response = tree.head(url)

    assert response.status_code == 200
    assert response.headers['etag'] == tree.get(url).headers['etag']


FOREIGN_CURSORS: Final = {
    "the other list's (children's, on parents)": (path(TOP, 'children'), path(TOP, 'parents')),
    "the other list's (parents', on children)": (path(MANY, 'parents'), path(MANY, 'children')),
    "another concept's": (path(TOP, 'children'), path(HUNDRED, 'children')),
    "another release's": (path(TOP, 'children', SYNTHETIC_VERSION), path(TOP, 'children')),
    "the ancestors', on descendants": (path(MANY, 'ancestors'), path(MANY, 'descendants')),
    "the descendants', on ancestors": (path(TOP, 'descendants'), path(TOP, 'ancestors')),
    "the children's, on descendants": (path(TOP, 'children'), path(TOP, 'descendants')),
    "the descendants', on children": (path(TOP, 'descendants'), path(TOP, 'children')),
    "the parents', on ancestors": (path(MANY, 'parents'), path(MANY, 'ancestors')),
    "another concept's ancestors": (path(MANY, 'ancestors'), path(FEW, 'ancestors')),
    "another concept's descendants": (path(TOP, 'descendants'), path(HUNDRED, 'descendants')),
    "another release's ancestors": (path(MANY, 'ancestors', SYNTHETIC_VERSION), path(MANY, 'ancestors')),
    "another release's descendants": (path(TOP, 'descendants', SYNTHETIC_VERSION), path(TOP, 'descendants')),
    'one of another maxDepth': (path(TOP, 'descendants') + '?maxDepth=2', path(TOP, 'descendants') + '?maxDepth=1'),
    'one of no maxDepth, under one': (path(TOP, 'descendants'), path(TOP, 'descendants') + '?maxDepth=2'),
    'one of a maxDepth, without one': (path(TOP, 'descendants') + '?maxDepth=2', path(TOP, 'descendants')),
}
"""Where each cursor was issued, and where it is sent."""


@pytest.mark.parametrize(('issued', 'sent'), FOREIGN_CURSORS.values(), ids=FOREIGN_CURSORS.keys())
def test_a_cursor_issued_for_another_list_concept_or_release_is_an_invalid_request(
    tree: TestClient, issued: str, sent: str
) -> None:
    """Given a cursor that continues one list, when it is sent to another list, concept, release or `maxDepth`, then 400
    `invalid-request` whose detail names the cursor; where it was issued it is still answered."""
    cursor = cursor_of(tree, issued)

    body = assert_problem(tree.get(with_query(sent, f'cursor={cursor}')), '/problems/invalid-request')

    assert 'cursor' in body['detail']
    assert tree.get(with_query(issued, f'cursor={cursor}')).status_code == 200


def test_a_current_walk_cannot_continue_on_a_release_made_current_since(tree: TestClient, database: Database) -> None:
    """Given the cursor of a `current` read of 26.09d, when another release is made current and the cursor is sent to
    `current`, then 400 `invalid-request`; on 26.09d, which `next` names, the walk goes on."""
    first = answered(tree, path(TOP, 'children', 'current'))
    database.run(lambda connection: store.activate(connection, 'ncit', SYNTHETIC_VERSION))

    refused = tree.get(path(TOP, 'children', 'current') + f'?cursor={first["nextCursor"]}')

    _ = assert_problem(refused, '/problems/invalid-request')
    assert answered(tree, first['next'])['state']['version'] == '26.09d'


def test_the_detail_says_why_the_cursor_was_refused(tree: TestClient) -> None:
    """Given a cursor that does not decode, one of another list, one of another concept, one of another release and
    one of another `maxDepth`, when each is refused, then the five details differ from one another: each says why."""
    deep = cursor_of(tree, path(TOP, 'descendants') + '?maxDepth=2')
    children = cursor_of(tree, path(TOP, 'children'))
    second = cursor_of(tree, path(TOP, 'children', SYNTHETIC_VERSION))
    sent = [
        path(TOP, 'children') + '?cursor=AAAA',
        path(TOP, 'parents') + f'?cursor={children}',
        path(HUNDRED, 'children') + f'?cursor={children}',
        path(TOP, 'children') + f'?cursor={second}',
        path(TOP, 'descendants') + f'?maxDepth=1&cursor={deep}',
    ]

    details = [assert_problem(tree.get(url), '/problems/invalid-request')['detail'] for url in sent]

    assert len(set(details)) == 5, details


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
}


@pytest.mark.parametrize('route', ROUTES)
@pytest.mark.parametrize('cursor', BAD_CURSORS.values(), ids=BAD_CURSORS.keys())
def test_a_cursor_that_does_not_decode_or_breaks_the_contracts_form_is_an_invalid_request(
    client: TestClient, cursor: str, route: str
) -> None:
    """Given a cursor that does not decode to what the service issues, or that breaks the contract's pattern or
    length, then 400 `invalid-request` whose detail names the cursor, never a server error."""
    body = assert_problem(client.get(f'{path("C4835", route)}?cursor={cursor}'), '/problems/invalid-request')

    assert 'cursor' in body['detail']


@pytest.mark.parametrize(('code', 'route'), [(TOP, 'children'), (MANY, 'ancestors'), (TOP, 'descendants')])
@pytest.mark.parametrize('query', ['limit=10', 'view=summary', 'cursor={c}&cursor={c}', 'cursor={c}&color=blue'])
def test_a_query_parameter_the_route_does_not_take_is_an_invalid_request(
    tree: TestClient, code: str, route: str, query: str
) -> None:
    """Given a query parameter the route does not take, or a good cursor given twice, then 400 `invalid-request`; the
    good cursor alone is answered."""
    cursor = cursor_of(tree, path(code, route))

    refused = tree.get(f'{path(code, route)}?{query.format(c=cursor)}')

    _ = assert_problem(refused, '/problems/invalid-request')
    assert tree.get(f'{path(code, route)}?cursor={cursor}').status_code == 200


@pytest.mark.parametrize('route', ['parents', 'children', 'ancestors'])
def test_max_depth_on_a_list_other_than_descendants_is_an_invalid_request(tree: TestClient, route: str) -> None:
    """Given `maxDepth` on parents, children or ancestors, then 400 `invalid-request`; without it, 200."""
    _ = assert_problem(tree.get(path(MANY, route) + '?maxDepth=1'), '/problems/invalid-request')
    assert tree.get(path(MANY, route)).status_code == 200


BAD_DEPTHS: Final = {
    'zero': 'maxDepth=0',
    'negative': 'maxDepth=-1',
    'a fraction': 'maxDepth=1.5',
    'a word': 'maxDepth=all',
    'empty': 'maxDepth=',
    'twice': 'maxDepth=1&maxDepth=2',
    'another parameter beside it': 'maxDepth=1&limit=10',
    'another spelling': 'maxdepth=1',
}


@pytest.mark.parametrize('query', BAD_DEPTHS.values(), ids=BAD_DEPTHS.keys())
def test_a_max_depth_that_is_no_integer_of_at_least_one_is_an_invalid_request(tree: TestClient, query: str) -> None:
    """Given a `maxDepth` that is not one integer of at least 1, or a parameter beside it, then 400 `invalid-request`;
    `maxDepth=1` is answered."""
    _ = assert_problem(tree.get(f'{path(APEX, "descendants")}?{query}'), '/problems/invalid-request')
    assert answered(tree, path(APEX, 'descendants') + '?maxDepth=1')['total'] == 2
