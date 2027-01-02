# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (the answers are JSON and schemathesis's loader is untyped)
"""Behaviour of `GET|HEAD /terminology/{t}@{v}/top-concepts` (A17, #113), through the service: which concepts are
listed, the pages, the cursor, the query and what a page costs.

The rules this route shares with the others (tag, 304, lifetime, HEAD, trace context, CORS, 405, 404, 501, 503) are
in test_service_http.py and test_service_problems.py; two loaded states are in test_service_two_states.py.

The releases are synthetic and hold only what is written here; every expected value is worked out from that.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from urllib.parse import parse_qsl
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
import pytest
import schemathesis

from oncospec import hierarchy
from oncospec import store
from oncospec.service import create_app
from tests.hierarchy_support import CHILDREN
from tests.hierarchy_support import HUNDRED_CHILDREN
from tests.ncit_support import DEPRECATED
from tests.ncit_support import STATUS_LIST
from tests.ncit_support import build_document
from tests.ncit_support import declaration
from tests.ncit_support import defining
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import parent
from tests.service_support import BAD_CURSORS
from tests.service_support import CONTRACT
from tests.service_support import OUTSIDE_THE_CONTRACTS_FORM
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import concept_path
from tests.service_support import cursor_holding
from tests.service_support import cursor_of
from tests.service_support import encoded
from tests.service_support import parts_of
from tests.service_support import rows_read
from tests.service_support import sql
from tests.service_support import with_query
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import load_current

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from httpx2 import Response

    from oncospec.queries import Connection
    from oncospec.store import State
    from tests.service_support import Reader
    from tests.store_support import Database

PAGE: Final = 100
STATE: Final = {'terminology': 'ncit', 'version': '26.09d', 'date': 'September 28, 2026'}


def top(version: str = '26.09d') -> str:
    return f'/terminology/ncit@{version}/top-concepts'


def children_of(code: str, version: str = '26.09d') -> str:
    return f'{concept_path(code, version)}/children'


def assert_conforms(response: Response) -> None:
    """The response is one the contract allows for the route: its status, headers and body schema."""
    described = schemathesis.openapi.from_path(CONTRACT)
    _ = described['/terminology/{t}@{v}/top-concepts']['GET'].validate_response(response)


def named(name: str) -> str:
    return f'<P108>{name}</P108>'


DECLARED: Final = ''.join(
    declaration('owl:AnnotationProperty', code, label)
    for code, label in (('P108', 'Preferred_Name'), ('P310', 'Concept_Status'))
)


def _build(directory: Path, body: str, version: str = '26.09d') -> Path:
    directory.mkdir()
    return build_document(directory, document(STATUS_LIST + DECLARED + body, version=version))


# C9, C10 and C100 order differently as numbers and as text. C10 has three children: C30 by definition only, C32 by both
# kinds, C33 by `subClassOf`. C100 has one, which is retired. C31's only parent, C999, is no concept of the release.
SMALL: Final = ''.join(
    (
        klass('C100'),
        klass('C10', named('Ten')),
        klass('C9', named('Nine')),
        klass('C20', named('Twenty'), '<P310>Retired_Concept</P310>', DEPRECATED),
        klass('C30', defining('C10')),
        klass('C31', parent('C999')),
        klass('C32', parent('C10'), defining('C10')),
        klass('C33', parent('C10')),
        klass('C40', parent('C100'), '<P310>Retired_Concept</P310>', DEPRECATED),
    )
)


def test_the_top_concepts_are_those_without_a_parent_edge_of_either_kind_by_code_number(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a release, when its top concepts are read, then 200 as the contract states, with A2's `state` and
    `license`, and by code number exactly the concepts without a parent edge: not one whose only edge is defining, nor
    one whose only parent is no concept (nor that code); each A2's summary with `stage` (`retired` on the retired and
    deprecated one) and the number of its children (0 for a leaf, a child of both kinds once, a retired one counted)."""
    del reader
    _ = load_current(database, _build(tmp_path / 'small', SMALL))

    with TestClient(create_app(), follow_redirects=False) as client:
        response = client.get(top())
        assert response.status_code == 200, response.text
        concept = answered(client, concept_path('C9'))

    assert_conforms(response)
    assert response.json() == {
        'state': concept['state'],
        'license': concept['license'],
        'topConcepts': [
            {'code': 'C9', 'name': 'Nine', 'stage': 'active', 'childCount': 0},
            {'code': 'C10', 'name': 'Ten', 'stage': 'active', 'childCount': 3},
            {
                'code': 'C20',
                'name': 'Twenty',
                'status': ['Retired_Concept'],
                'deprecated': True,
                'stage': 'retired',
                'childCount': 0,
            },
            {'code': 'C100', 'stage': 'active', 'childCount': 1},
        ],
        'total': 4,
        'next': None,
        'nextCursor': None,
    }


ROOTS: Final = CHILDREN
"""205 codes of two to five digits, by code number: here the top concepts."""
ON_THE_SECOND_PAGE: Final = ROOTS[150]
CHILD: Final = 'C50000'
CHILD_COUNTS: Final = {ROOTS[0]: 101, ON_THE_SECOND_PAGE: 2}
"""The top concepts with children; every other one is a leaf."""


def _paged(roots: list[str], counts: dict[str, int]) -> str:
    """Each of `roots` without a parent, with `counts` children (coded from C50000 on), none a root."""
    classes = [klass(code) for code in roots]
    following = 50000
    for of, count in counts.items():
        classes += [klass(f'C{following + index}', parent(of)) for index in range(count)]
        following += count
    return ''.join(classes)


@pytest.fixture
def tree(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over 205 top concepts (26.09d, current), loaded as a second version too, which is not current."""
    del reader
    body = _paged(ROOTS, CHILD_COUNTS)
    first = _build(tmp_path / 'first', body)
    second = _build(tmp_path / 'second', body, SYNTHETIC_VERSION)
    _ = load_current(database, first, second)
    with TestClient(create_app(), follow_redirects=False) as running:
        yield running


@pytest.mark.parametrize('version', ['26.09d', 'current'])
def test_following_next_walks_every_top_concept_once_on_the_release_first_read(tree: TestClient, version: str) -> None:
    """Given 205 top concepts, when they are read, pinned or as `current`, and `next` is followed to the end, then pages
    of 100, 100 and 5, every one once by code number with its own number of children, each page stating `total` 205,
    `next` the top concepts of 26.09d with `nextCursor` as its one query parameter, both null on the last page."""
    url: str | None = top(version)
    sizes: list[int] = []
    seen: list[dict[str, Any]] = []

    while url is not None and len(sizes) < 3:
        response = tree.get(url)
        assert response.status_code == 200, response.text
        assert_conforms(response)
        body = response.json()
        assert (body['total'], body['state']['version']) == (205, '26.09d')
        sizes.append(len(body['topConcepts']))
        seen += body['topConcepts']
        url = body['next']
        if url is None:
            assert body['nextCursor'] is None
        else:
            split = urlsplit(url)
            assert (split.scheme, split.netloc, split.path) == ('', '', top())
            assert parse_qsl(split.query) == [('cursor', body['nextCursor'])]

    assert url is None
    assert sizes == [100, 100, 5]
    assert seen == [{'code': code, 'stage': 'active', 'childCount': CHILD_COUNTS.get(code, 0)} for code in ROOTS]


def test_exactly_a_page_of_top_concepts_has_no_next(database: Database, reader: Reader, tmp_path: Path) -> None:
    """Given exactly 100 top concepts, when they are read, then all 100, `total` 100, and `next` and `nextCursor`
    null."""
    del reader
    _ = load_current(database, _build(tmp_path / 'hundred', _paged(HUNDRED_CHILDREN, {})))

    with TestClient(create_app(), follow_redirects=False) as client:
        body = answered(client, top())

    assert [item['code'] for item in body['topConcepts']] == HUNDRED_CHILDREN
    assert (body['total'], body['next'], body['nextCursor']) == (100, None, None)


def test_one_top_concept_more_than_a_page_is_reached_by_next(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given 101 top concepts, when they are read and `next` is followed, then the second page holds the last one alone
    and names no further page."""
    del reader
    roots = [*HUNDRED_CHILDREN, 'C200']
    _ = load_current(database, _build(tmp_path / 'more', _paged(roots, {})))

    with TestClient(create_app(), follow_redirects=False) as client:
        second = answered(client, answered(client, top())['next'])

    assert [item['code'] for item in second['topConcepts']] == ['C200']
    assert (second['total'], second['next']) == (101, None)


def test_a_database_loaded_afresh_under_a_running_service_is_read_afresh(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a service that has served a release's top concepts, when the store is emptied and another release
    is loaded, whose schema gets the same name, then the other release's top concepts, not those kept from the first."""
    del reader
    old = load_current(database, _build(tmp_path / 'old', klass('C9')))

    with TestClient(create_app(), follow_redirects=False) as client:
        assert [item['code'] for item in answered(client, top())['topConcepts']] == ['C9']
        empty = f'drop schema {old.schema} cascade; truncate oncospec.states, oncospec.current restart identity'
        _ = database.run(lambda connection: connection.execute(empty))
        afresh = _build(tmp_path / 'new', klass('C10'), SYNTHETIC_VERSION)
        _ = database.run(lambda connection: store.load(connection, afresh))
        new = database.run(lambda connection: store.resolve(connection, 'ncit', SYNTHETIC_VERSION, kind='terminology'))
        body = answered(client, top(SYNTHETIC_VERSION))

    assert new is not None
    assert new.schema == old.schema, 'the case this test is about did not come up'
    assert [item['code'] for item in body['topConcepts']] == ['C10']


# --- the cursor ---

FOREIGN_CURSORS: Final = {
    "the children list's, on top concepts": (children_of(ROOTS[0]), top()),
    "the top concepts', on a children list": (top(), children_of(ROOTS[0])),
    "another release's": (top(SYNTHETIC_VERSION), top()),
}
"""Where each cursor was issued, and where it is sent."""


@pytest.mark.parametrize(('issued', 'sent'), FOREIGN_CURSORS.values(), ids=FOREIGN_CURSORS.keys())
def test_a_cursor_of_another_list_or_release_is_an_invalid_request(tree: TestClient, issued: str, sent: str) -> None:
    """Given a cursor that continues one list, when it is sent to another list or release, then 400 `invalid-request`
    whose detail names the cursor, the problem naming the state that was resolved; where it was issued it is
    answered."""
    cursor = cursor_of(tree, issued)

    body = assert_problem(tree.get(with_query(sent, f'cursor={cursor}')), '/problems/invalid-request')

    assert 'cursor' in body['detail']
    assert body['state'] == STATE
    assert tree.get(with_query(issued, f'cursor={cursor}')).status_code == 200


def _rekeyed(client: TestClient, key: str) -> str:
    """The issued cursor with its last part, the last code served, replaced by `key`."""
    parts = parts_of(cursor_of(client, top()))
    assert parts[-1] == ROOTS[PAGE - 1], 'the cursor does not end with the last code served'
    return cursor_holding([*parts[:-1], key])


def test_a_cursor_holding_any_top_concept_with_one_after_it_is_followed(tree: TestClient) -> None:
    """Given an issued cursor rewritten to hold the fifth top concept, when it is sent, then the page from the sixth:
    what refuses the rewritten cursors below is their key, not the rewriting."""
    body = answered(tree, f'{top()}?cursor={_rekeyed(tree, ROOTS[4])}')

    assert [item['code'] for item in body['topConcepts']] == ROOTS[5:105]


NOT_A_KEY: Final = {
    'a concept with a parent': CHILD,
    'a code between two top concepts that is no concept': 'C31',
    'a code past the last': 'C99999',
    'the last top concept, which has none after it': ROOTS[-1],
}


@pytest.mark.parametrize('key', NOT_A_KEY.values(), ids=NOT_A_KEY.keys())
def test_a_cursor_whose_key_is_no_top_concept_with_one_after_it_is_an_invalid_request(
    tree: TestClient, key: str
) -> None:
    """Given an issued cursor whose key is replaced by one the service never issues, when it is sent, then 400
    `invalid-request` whose detail names the cursor, not an empty or a shifted page, the problem naming the state that
    was resolved."""
    refused = tree.get(top(), params={'cursor': _rekeyed(tree, key)})

    body = assert_problem(refused, '/problems/invalid-request')
    assert 'cursor' in body['detail']
    assert body['state'] == STATE


@pytest.mark.parametrize('cursor', BAD_CURSORS.values(), ids=BAD_CURSORS.keys())
def test_a_cursor_that_does_not_decode_or_breaks_the_contracts_form_is_an_invalid_request(
    tree: TestClient, cursor: str
) -> None:
    """Given a cursor that does not decode to what the service issues, or that breaks the contract's pattern or length,
    then 400 `invalid-request` whose detail names the cursor, never a server error."""
    body = assert_problem(tree.get(f'{top()}?cursor={cursor}'), '/problems/invalid-request')

    assert 'cursor' in body['detail']


ALTERED: Final[dict[str, Callable[[str], str]]] = {
    **OUTSIDE_THE_CONTRACTS_FORM,
    'the same parts as other JSON text': lambda cursor: encoded(json.dumps(parts_of(cursor))),
}


@pytest.mark.parametrize('rewrite', ALTERED.values(), ids=ALTERED.keys())
def test_an_issued_cursor_written_otherwise_is_an_invalid_request(
    tree: TestClient, rewrite: Callable[[str], str]
) -> None:
    """Given an issued cursor rewritten so that it says the same in other text, when it is sent, then 400
    `invalid-request` naming the cursor; as issued it is answered."""
    cursor = cursor_of(tree, top())
    changed = rewrite(cursor)
    assert changed != cursor

    body = assert_problem(tree.get(top(), params={'cursor': changed}), '/problems/invalid-request')

    assert 'cursor' in body['detail']
    assert tree.get(top(), params={'cursor': cursor}).status_code == 200


def test_an_issued_cursor_with_any_part_replaced_is_an_invalid_request(tree: TestClient) -> None:
    """Given an issued cursor, when each of its parts in turn is replaced by a lone surrogate, which no answer can echo,
    then 400 `invalid-request`, never a server error."""
    parts = parts_of(cursor_of(tree, top()))

    for index in range(len(parts)):
        changed = cursor_holding([*parts[:index], '\ud800', *parts[index + 1 :]])
        _ = assert_problem(tree.get(top(), params={'cursor': changed}), '/problems/invalid-request')


@pytest.mark.parametrize(
    'query', ['limit=10', 'view=summary', 'maxDepth=1', 'cursor={c}&cursor={c}', 'cursor={c}&color=blue']
)
def test_a_query_parameter_the_route_does_not_take_is_an_invalid_request(tree: TestClient, query: str) -> None:
    """Given a query parameter but one `cursor`, or the cursor twice, then 400 `invalid-request`; the good cursor alone
    is answered."""
    cursor = cursor_of(tree, top())

    refused = tree.get(f'{top()}?{query.format(c=cursor)}')

    _ = assert_problem(refused, '/problems/invalid-request')
    assert tree.get(f'{top()}?cursor={cursor}').status_code == 200


# --- the cost (D26) ---

SLACK: Final = 10
"""Rows a page's read may hand back besides the page itself: the state, its date, the key."""
SIZES: Final = (150, 600)
LOOK: Final = 2
"""The queries of one look for the loaded content's digest, by which the kept list is known."""


@pytest.mark.parametrize('size', SIZES, ids=['N', '4N'])
def test_the_top_concepts_are_searched_for_once_and_every_later_read_costs_a_page(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, size: int
) -> None:
    """Given N or 4N top concepts, the first with as many children and each other of the first page with two, when the
    list is read twice, then its second page, then with a cursor of no top concept, then only the first read makes the
    search that reads every edge: beside it, the first read looks for the content's digest before and after it. Each
    later read takes no more queries than a page of children and one look, and hands the service at most a page and a
    few rows, none per item or child (D26)."""
    del reader
    roots = [f'C{100_000 + index}' for index in range(size)]
    counts = {roots[0]: size} | dict.fromkeys(roots[1:PAGE], 2)
    _ = load_current(database, _build(tmp_path / 'sized', _paged(roots, counts)))

    with TestClient(create_app(), follow_redirects=False) as client:
        handed = rows_read(monkeypatch)
        _ = answered(client, children_of(roots[0]))
        a_list = len(handed)
        handed.clear()
        first = answered(client, top())
        searching = list(handed)
        handed.clear()
        assert answered(client, top()) == first
        again = list(handed)
        handed.clear()
        second = answered(client, first['next'])
        following = list(handed)
        handed.clear()
        no_top = cursor_holding([*parts_of(first['nextCursor'])[:-1], 'C50000'])
        assert client.get(top(), params={'cursor': no_top}).status_code == 400
        refused = list(handed)

    assert [item['childCount'] for item in first['topConcepts']] == [size] + [2] * (PAGE - 1)
    assert [item['code'] for item in second['topConcepts']] == roots[PAGE : 2 * PAGE]
    assert searching.count(size) == 1
    assert len(searching) == a_list + 1 + 2 * LOOK
    for later in (again, following, refused):
        assert len(later) <= a_list + LOOK
        assert sum(later) <= PAGE + SLACK


@pytest.mark.parametrize('order', [('26.09d', SYNTHETIC_VERSION), (SYNTHETIC_VERSION, '26.09d')], ids=' then '.join)
def test_one_service_keeps_the_top_concepts_of_two_releases_apart(
    database: Database, reader: Reader, tmp_path: Path, order: tuple[str, str]
) -> None:
    """Given two loaded releases, C10 a top concept in 26.09d and a child of C9 in the other, when one running service
    is asked for both, in either order and twice, and for `current` before and after the other one is activated, then
    each answer is the list of its own release (D26: two data sources, one cache)."""
    del reader
    first = _build(tmp_path / 'first', klass('C9') + klass('C10'))
    second = _build(tmp_path / 'second', klass('C9') + klass('C10', parent('C9')), SYNTHETIC_VERSION)
    _ = load_current(database, first, second)
    tops = {'26.09d': ['C9', 'C10'], SYNTHETIC_VERSION: ['C9']}

    def read(client: TestClient, version: str) -> tuple[str, list[str]]:
        body = answered(client, top(version))
        return body['state']['version'], [item['code'] for item in body['topConcepts']]

    with TestClient(create_app(), follow_redirects=False) as client:
        pinned = [read(client, version) for version in order * 2]
        before = read(client, 'current')
        database.run(lambda connection: store.activate(connection, 'ncit', SYNTHETIC_VERSION))
        after = read(client, 'current')

    assert pinned == [(version, tops[version]) for version in order * 2]
    assert before == ('26.09d', tops['26.09d'])
    assert after == (SYNTHETIC_VERSION, tops[SYNTHETIC_VERSION])


def test_requests_that_come_together_make_one_search(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a service that has not been asked yet and a search that takes a while, when eight reads of the list come at
    once, then all are answered alike and one search was made: eight at once exhausted PostgreSQL's shared memory on the
    whole release (#113)."""
    del reader
    _ = load_current(database, _build(tmp_path / 'together', _paged(ROOTS, {})))
    search = hierarchy.top_codes
    searches: list[str] = []

    async def slow(connection: Connection, state: State) -> tuple[str, ...]:
        searches.append(state.schema)
        await asyncio.sleep(0.3)  # the other seven arrive meanwhile
        return await search(connection, state)

    monkeypatch.setattr(hierarchy, 'top_codes', slow)
    with TestClient(create_app(), follow_redirects=False) as client, ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(client.get, [top()] * 8))

    assert {answer.status_code for answer in answers} == {200}
    assert len({answer.text for answer in answers}) == 1
    assert len(searches) == 1


_EMPTIED: Final = 'drop schema state_1 cascade; truncate oncospec.states, oncospec.current restart identity'
"""The store made anew: the next state loaded gets the same names and the same schema."""


def _listed(response: Response) -> list[str]:
    assert response.status_code == 200, response.text
    return [concept['code'] for concept in response.json()['topConcepts']]


def test_another_build_of_the_release_in_the_place_of_the_first_has_its_own_top_concepts(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a running service that has listed the top concepts, when the store is emptied and another build of the
    same release is loaded, whose schema gets the same name, then the list is that build's."""
    del reader
    _ = load_current(database, _build(tmp_path / 'first', klass('C1')))
    other = _build(tmp_path / 'second', klass('C2') + klass('C3'))

    with TestClient(create_app(), follow_redirects=False) as client:
        before = _listed(client.get(top()))
        sql(database, _EMPTIED)
        _ = load_current(database, other)
        after = _listed(client.get(top()))

    assert (before, after) == (['C1'], ['C2', 'C3'])


def test_a_release_replaced_while_its_top_concepts_are_found_is_not_answered_nor_kept_as_the_first(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a first request for the top concepts, when another build is loaded in the store's place before they are
    found, then the request is 503; and when the first build is loaded again, then the list is the first one's."""
    del reader
    first = _build(tmp_path / 'first', klass('C1'))
    other = _build(tmp_path / 'second', klass('C2') + klass('C3'))
    find = hierarchy.top_codes
    replaced = False

    def replace(build: Path) -> None:
        sql(database, _EMPTIED)
        _ = load_current(database, build)

    async def meanwhile(connection: Connection, state: State) -> tuple[str, ...]:
        nonlocal replaced
        if not replaced:
            replaced = True
            await asyncio.to_thread(replace, other)
        return await find(connection, state)

    _ = load_current(database, first)
    monkeypatch.setattr(hierarchy, 'top_codes', meanwhile)

    with TestClient(create_app(), follow_redirects=False) as client:
        during = client.get(top())
        replace(first)
        after = _listed(client.get(top()))

    _ = assert_problem(during, '/problems/store-unavailable')
    assert during.headers['retry-after'].isdigit()
    assert_conforms(during)
    assert after == ['C1']
