# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (the answers are JSON and schemathesis's loader is untyped)
"""Behaviour of `GET|HEAD /terminology/{t}@{v}/concepts/{code}/parents` and `/children` (A4, #35), `/ancestors` and
`/descendants` (#36), and `/paths` (#37), through the service: the answer's shape, the walk over its pages, the cursor
and the query.

The rules these routes share with the others (tag, 304, lifetime, HEAD, trace context, CORS, 405, 404, 501, 503) are
in test_service_http.py and test_service_problems.py.
"""

import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast
from urllib.parse import parse_qsl
from urllib.parse import urlsplit

import asyncpg
from fastapi.testclient import TestClient
import pytest

from oncospec import store
from oncospec.hierarchy import ReachedPage
from oncospec.hierarchy import Related
from oncospec.hierarchy import RelatedPage
from oncospec.service import create_app
from scripts.reference_queries import Reference
from tests.hierarchy_support import ABSENT
from tests.hierarchy_support import APEX
from tests.hierarchy_support import APEX_DESCENDANTS
from tests.hierarchy_support import BELOW
from tests.hierarchy_support import BELOW_ANCESTORS
from tests.hierarchy_support import BOTH
from tests.hierarchy_support import CHILDREN
from tests.hierarchy_support import EVEN
from tests.hierarchy_support import EVEN_PATHS
from tests.hierarchy_support import EVEN_STEPS
from tests.hierarchy_support import FEW
from tests.hierarchy_support import FEW_ANCESTORS
from tests.hierarchy_support import FEW_PATHS
from tests.hierarchy_support import HUNDRED
from tests.hierarchy_support import HUNDRED_CHILDREN
from tests.hierarchy_support import HUNDRED_DESCENDANTS
from tests.hierarchy_support import MANY
from tests.hierarchy_support import MANY_ANCESTORS
from tests.hierarchy_support import MANY_PARENTS
from tests.hierarchy_support import MANY_PATHS
from tests.hierarchy_support import MANY_STEPS
from tests.hierarchy_support import MIDDLE
from tests.hierarchy_support import SHORTCUT
from tests.hierarchy_support import STEP
from tests.hierarchy_support import TOP
from tests.hierarchy_support import TOP_DESCENDANTS
from tests.hierarchy_support import build_hierarchy_state
from tests.hierarchy_support import load_hierarchy
from tests.hierarchy_support import subclass_of
from tests.ncit_support import build_document
from tests.ncit_support import document as release
from tests.ncit_support import klass
from tests.ncit_support import parent
from tests.service_support import BAD_CURSORS
from tests.service_support import OUTSIDE_THE_CONTRACTS_FORM
from tests.service_support import answered
from tests.service_support import assert_conforms
from tests.service_support import assert_problem
from tests.service_support import concept_path
from tests.service_support import cursor_holding
from tests.service_support import cursor_of
from tests.service_support import item_of
from tests.service_support import parts_of
from tests.service_support import walk
from tests.service_support import with_query
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import load_current

if TYPE_CHECKING:
    from collections.abc import Awaitable
    from collections.abc import Callable
    from collections.abc import Iterator
    from collections.abc import Mapping
    from pathlib import Path

    from oncospec.store import State
    from tests.hierarchy_support import Depths
    from tests.service_support import Reader
    from tests.store_support import Database

NEAR: Final = ('parents', 'children')
REACHED: Final = ('ancestors', 'descendants')
ROUTES: Final = (*NEAR, *REACHED)


def path(code: str, route: str, version: str = '26.09d') -> str:
    return f'{concept_path(code, version)}/{route}'


@pytest.fixture
def tree(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the synthetic hierarchy (26.09d, current), with the same hierarchy loaded as a second version
    that is not current."""
    del reader
    _ = load_hierarchy(database, tmp_path, second=True)
    with TestClient(create_app(), follow_redirects=False) as running:
        yield running


def _near_extra(reference: Reference, entry: Related) -> dict[str, object]:
    """What a parents or children item holds beside its summary: its edges and, for a concept, its `childCount`."""
    edges: dict[str, object] = {'edges': list(entry.edges)}
    return edges if entry.document is None else edges | {'childCount': reference.children(entry.code, limit=1).total}


@pytest.mark.parametrize('route', ROUTES)
def test_every_fixture_concepts_list_is_the_references_answered_as_the_contract_states_with_a2s_summaries(
    client: TestClient, loaded: State, tmp_path: Path, route: str
) -> None:
    """Given every concept of the fixture (no list of which is longer than a page), when one of its lists is read, then
    200 as the contract states, with A2's `state` and `license` of that concept and its `code`; the items are those
    `scripts/reference_queries.py` reads from the state's files, in its order and with its edges or depths, each with
    A2's summary of that concept and `stage` (its `code` alone beside them where the reference has no document), and,
    on parents and children, `childCount` the reference's number of that concept's children where it has a document;
    `total` is the reference's, and there is no next page."""
    del loaded
    reference = Reference(tmp_path / 'state')
    queried = {
        'parents': reference.parents,
        'children': reference.children,
        'ancestors': reference.ancestors,
        'descendants': reference.descendants,
    }
    items = 0

    for code in sorted(reference.concepts):
        limit = len(reference.concepts) + 100
        expected: list[tuple[str, dict[str, object], object]]
        if route in NEAR:
            page = queried[route](code, limit=limit)
            assert isinstance(page, RelatedPage)
            expected = [(entry.code, _near_extra(reference, entry), entry.document) for entry in page.related]
        else:
            page = queried[route](code, limit=limit)
            assert isinstance(page, ReachedPage)
            expected = [(entry.code, {'depth': entry.depth}, entry.document) for entry in page.reached]
        response = client.get(path(code, route))
        assert response.status_code == 200, code
        assert_conforms(response, route)
        body = response.json()
        concept = answered(client, concept_path(code))
        assert set(body) == {'state', 'license', 'code', route, 'total', 'next', 'nextCursor'}
        assert (body['state'], body['license'], body['code']) == (concept['state'], concept['license'], code)
        assert (body['total'], body['next'], body['nextCursor']) == (page.total, None, None), code
        assert [item['code'] for item in body[route]] == [related for related, _, _ in expected], code
        for item, (related, extra, document) in zip(body[route], expected, strict=True):
            summary = {'code': related} | extra if document is None else item_of(client, related, extra)
            assert item == summary, code
        items += len(body[route])

    assert len(reference.concepts) == 31
    assert items > 0


def test_following_next_gives_every_concept_the_references_ancestors_and_descendants(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given every concept of the synthetic state (the fixture's among them), when its ancestors and its descendants
    (whole and to depth 1) are read and `next` is followed to the end, then the items are those
    `scripts/reference_queries.py` reads from the state's files, in its order and at its depths, each with A2's summary
    and `stage` (`code` and `depth` alone where the state has no such concept), and every page states the reference's
    `total`."""
    del reader
    _ = load_hierarchy(database, tmp_path)
    reference = Reference(tmp_path / 'hierarchy')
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
    parents are read, then exactly those two, by code number, and only C3263 says its stage."""
    body = answered(client, path('C3810', 'parents'))

    assert body['parents'] == [
        {
            'code': 'C3263',
            'name': 'Neoplasm by Site',
            'status': ['Header_Concept'],
            'semanticTypes': ['Neoplastic Process'],
            'stage': 'active',
            'edges': ['defining'],
            'childCount': 1,
        },
        {'code': 'C27574', 'edges': ['defining']},
    ]
    assert body['total'] == 2


STAGE_OF_ITEM: Final[dict[str, tuple[str, str, str, str | None]]] = {
    'deprecated child': (TOP, 'children', 'C20', 'retired'),
    'deprecated descendant': (TOP, 'descendants', 'C20', 'retired'),
    'deprecated parent': (MANY, 'parents', 'C20', 'retired'),
    'deprecated ancestor': (MANY, 'ancestors', 'C20', 'retired'),
    'deprecated without a status, descendant': (APEX, 'descendants', STEP, 'retired'),
    'deprecated without a status, ancestor': (BELOW, 'ancestors', STEP, 'retired'),
    'retired by status but not deprecated, child': (TOP, 'children', 'C22', 'retired'),
    'retired by status but not deprecated, descendant': (TOP, 'descendants', 'C22', 'retired'),
    'no concept, parent': (FEW, 'parents', ABSENT, None),
    'no concept, ancestor': (FEW, 'ancestors', ABSENT, None),
}
"""A list, one item of its first page, and that item's `stage` (None: the item has none)."""


@pytest.mark.parametrize(('code', 'route', 'item', 'stage'), STAGE_OF_ITEM.values(), ids=STAGE_OF_ITEM.keys())
def test_the_stage_is_retired_on_a_deprecated_or_retired_concept_and_absent_where_there_is_no_concept(
    tree: TestClient, code: str, route: str, item: str, stage: str | None
) -> None:
    """Given an item of a list, then `stage` is `retired` where the release marks the concept `owl:deprecated` or gives
    it the status `Retired_Concept`, and absent, with `deprecated`, where the state has no such concept."""
    [found] = [entry for entry in answered(tree, path(code, route))[route] if entry['code'] == item]

    assert found.get('stage') == stage
    if stage is None:
        assert not {'stage', 'deprecated'} & set(found)


def test_retired_deprecated_unnamed_and_twice_linked_children_are_shown_as_a2_shows_them(tree: TestClient) -> None:
    """Given C7's children with a retired and deprecated one (C20), one with two statuses (C22), one without a
    preferred name (C23) and one linked by both kinds (C188), then each item is A2's summary of it plus its edges,
    `childCount` and `stage`, and
    C188 comes once."""
    children = answered(tree, path(TOP, 'children'))['children']
    by_code = {item['code']: item for item in children}

    for code, count in (('C20', 1), ('C22', 0), ('C23', 0)):
        assert by_code[code] == item_of(tree, code, {'edges': ['stated'], 'childCount': count})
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
    "the deepest PostgreSQL's integer holds": (TOP, 'descendants', 2**31 - 1, TOP_DESCENDANTS),
    "one past PostgreSQL's integer": (TOP, 'descendants', 2**31, TOP_DESCENDANTS),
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


@pytest.mark.parametrize(
    ('issued', 'sent', 'said'),
    [
        ('?maxDepth=2', '', 'the cursor continues a walk within maxDepth 2, not one without maxDepth'),
        ('', '?maxDepth=2', 'the cursor continues a walk without maxDepth, not one within maxDepth 2'),
    ],
    ids=['issued within a maxDepth, sent without one', 'issued without a maxDepth, sent with one'],
)
def test_a_cursor_sent_with_another_max_depth_says_in_words_which_walk_it_continues(
    tree: TestClient, issued: str, sent: str, said: str
) -> None:
    """Given a descendants cursor issued with or without `maxDepth`, when it is sent the other way, then the detail
    says in words which walk the cursor continues and which was asked."""
    cursor = cursor_of(tree, path(TOP, 'descendants') + issued)

    refused = tree.get(with_query(path(TOP, 'descendants') + sent, f'cursor={cursor}'))

    assert assert_problem(refused, '/problems/invalid-request')['detail'] == said


def test_a_current_walk_cannot_continue_on_a_release_made_current_since(tree: TestClient, database: Database) -> None:
    """Given the cursor of a `current` read of 26.09d, when another release is made current and the cursor is sent to
    `current`, then 400 `invalid-request`; on 26.09d, which `next` names, the walk goes on."""
    first = answered(tree, path(TOP, 'children', 'current'))
    database.run(lambda connection: store.activate(connection, 'ncit', SYNTHETIC_VERSION))

    refused = tree.get(path(TOP, 'children', 'current') + f'?cursor={first["nextCursor"]}')

    _ = assert_problem(refused, '/problems/invalid-request')
    assert answered(tree, first['next'])['state']['version'] == '26.09d'


def test_a_refused_cursor_says_why_and_names_the_state_it_was_sent_to(tree: TestClient) -> None:
    """Given a cursor that does not decode, one of another list, one of another concept, one of another release and
    one of another `maxDepth`, when each is refused, then the five details differ from one another (each says why),
    and each problem names the state that was resolved, with its release's date."""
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

    bodies = [assert_problem(tree.get(url), '/problems/invalid-request') for url in sent]

    assert len({body['detail'] for body in bodies}) == 5, bodies
    state = {'terminology': 'ncit', 'version': '26.09d', 'date': 'September 28, 2026'}
    assert [body.get('state') for body in bodies] == [state] * 5


@pytest.mark.parametrize('route', ROUTES)
@pytest.mark.parametrize('cursor', BAD_CURSORS.values(), ids=BAD_CURSORS.keys())
def test_a_cursor_that_does_not_decode_or_breaks_the_contracts_form_is_an_invalid_request(
    client: TestClient, cursor: str, route: str
) -> None:
    """Given a cursor that does not decode to what the service issues, or that breaks the contract's pattern or
    length, then 400 `invalid-request` whose detail names the cursor, never a server error."""
    body = assert_problem(client.get(f'{path("C4835", route)}?cursor={cursor}'), '/problems/invalid-request')

    assert 'cursor' in body['detail']


ISSUED: Final = {'parents': MANY, 'children': TOP, 'ancestors': MANY, 'descendants': TOP}
"""For each list, a concept of the synthetic state whose list is longer than a page."""


def key_for(route: str, code: str = 'C2') -> object:
    """A key of the form the list's cursors hold."""
    return code if route in NEAR else [1, code]


SURROGATE: Final = '\ud800'
FORGED_PARTS: Final[dict[str, tuple[int, object]]] = {
    'a lone surrogate as the list': (0, SURROGATE),
    'a lone surrogate as the terminology': (1, SURROGATE),
    'a lone surrogate as the version': (2, SURROGATE),
    'a lone surrogate as the concept': (3, SURROGATE),
    'a lone surrogate as the maxDepth': (4, SURROGATE),
    'a maxDepth that is text': (4, '2'),
    'a maxDepth that is true': (4, True),
    'a maxDepth where the list was asked without one': (4, 5),
}
"""A part replaced, and what by. A lone surrogate cannot be written as UTF-8, so a detail that echoed it could not be
sent."""


@pytest.mark.parametrize('route', ROUTES)
@pytest.mark.parametrize(('index', 'value'), FORGED_PARTS.values(), ids=FORGED_PARTS.keys())
def test_a_cursor_with_a_part_that_has_not_its_form_is_an_invalid_request(
    client: TestClient, route: str, index: int, value: object
) -> None:
    """Given a cursor in the service's six parts, all of them this list's but one, which has not that part's form, then
    400 `invalid-request` whose detail names the cursor, never a server error."""
    parts: list[object] = [route, 'ncit', '26.09d', 'C4835', None, key_for(route)]
    parts[index] = value

    refused = client.get(path('C4835', route), params={'cursor': cursor_holding(parts)})

    assert 'cursor' in assert_problem(refused, '/problems/invalid-request')['detail']


@pytest.mark.parametrize('route', ROUTES)
def test_a_cursor_whose_list_is_a_lists_name_and_more_is_not_one_this_service_issued(
    client: TestClient, route: str
) -> None:
    """Given a cursor in the service's six parts, its list this list's name followed by other text, then 400
    `invalid-request` saying the cursor is not one this service issued: the name begins the part, but is not all of
    it."""
    parts: list[object] = [f'{route} and more', 'ncit', '26.09d', 'C4835', None, key_for(route)]

    refused = client.get(path('C4835', route), params={'cursor': cursor_holding(parts)})

    assert assert_problem(refused, '/problems/invalid-request')['detail'] == 'the cursor is not one this service issued'


@pytest.mark.parametrize('route', ROUTES)
def test_a_cursor_of_six_parts_that_are_no_strings_is_an_invalid_request(client: TestClient, route: str) -> None:
    """Given six numbers, then 400 `invalid-request` whose detail names the cursor."""
    refused = client.get(path('C4835', route), params={'cursor': cursor_holding([1, 2, 3, 4, 5, 6])})

    assert 'cursor' in assert_problem(refused, '/problems/invalid-request')['detail']


@pytest.mark.parametrize('route', ROUTES)
@pytest.mark.parametrize('rewrite', OUTSIDE_THE_CONTRACTS_FORM.values(), ids=OUTSIDE_THE_CONTRACTS_FORM.keys())
def test_an_issued_cursor_rewritten_outside_the_contracts_form_is_refused_as_an_invalid_parameter(
    tree: TestClient, rewrite: Callable[[str], str], route: str
) -> None:
    """Given an issued cursor rewritten so that it says the same but breaks the contract's pattern or length, when it
    is sent, then 400 `invalid-request` naming the query parameter; as issued it is answered."""
    listed = path(ISSUED[route], route)
    cursor = cursor_of(tree, listed)
    changed = rewrite(cursor)
    assert changed != cursor

    body = assert_problem(tree.get(listed, params={'cursor': changed}), '/problems/invalid-request')

    assert body['detail'].startswith('query cursor: '), body['detail']
    assert tree.get(listed, params={'cursor': cursor}).status_code == 200


BAD_KEYS: Final[dict[str, tuple[str, object]]] = {
    **{f'{route}: text for a code': (route, key_for(route, 'x')) for route in ROUTES},
    **{f'{route}: an empty code': (route, key_for(route, '')) for route in ROUTES},
    **{f'{route}: a depth and a code': (route, [1, 'C2']) for route in NEAR},
    **{f'{route}: a code without a depth': (route, 'C2') for route in REACHED},
    **{f'{route}: depth 0': (route, [0, 'C2']) for route in REACHED},
    **{f'{route}: a number': (route, 5) for route in REACHED},
    **{f'{route}: a depth, a code and more': (route, [1, 'C2', 3]) for route in REACHED},
    **{f'{route}: a depth that is text': (route, ['1', 'C2']) for route in REACHED},
    **{f"{route}: a depth past PostgreSQL's integer": (route, [2**31, 'C2']) for route in REACHED},
}
"""A list and what stands where its last key served belongs."""


@pytest.mark.parametrize(('route', 'key'), BAD_KEYS.values(), ids=BAD_KEYS.keys())
def test_a_cursor_of_the_right_list_whose_last_key_has_not_its_form_is_an_invalid_request(
    tree: TestClient, route: str, key: object
) -> None:
    """Given an issued cursor with its list, release, concept and `maxDepth` kept and its last key served replaced by
    something of another form, when it is sent, then 400 `invalid-request` naming the cursor; rewritten with the key it
    held, it is answered."""
    listed = path(ISSUED[route], route)
    parts = parts_of(cursor_of(tree, listed))
    assert tree.get(listed, params={'cursor': cursor_holding(parts)}).status_code == 200

    refused = tree.get(listed, params={'cursor': cursor_holding([*parts[:5], key])})

    assert 'cursor' in assert_problem(refused, '/problems/invalid-request')['detail']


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


def test_a_cursor_given_twice_to_parents_is_an_invalid_request(tree: TestClient) -> None:
    """Given a cursor parents answers, when it is given twice, then 400 `invalid-request`."""
    cursor = answered(tree, path(MANY, 'parents'))['nextCursor']  # MANY's 101 parents make two pages
    assert tree.get(path(MANY, 'parents'), params={'cursor': cursor}).status_code == 200

    refused = tree.get(f'{path(MANY, "parents")}?cursor={cursor}&cursor={cursor}')

    _ = assert_problem(refused, '/problems/invalid-request')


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
    'digits split by an underscore': 'maxDepth=1_0',
    'a space before': 'maxDepth=%201',
    'a space after': 'maxDepth=1%20',
    'a plus sign': 'maxDepth=%2B1',
    'a leading zero': 'maxDepth=01',
    'a decimal point': 'maxDepth=1.0',
    'more than twenty digits': 'maxDepth=1' + '0' * 20,
    'more digits than an integer holds': 'maxDepth=' + '9' * 5000,
}


@pytest.mark.parametrize('query', BAD_DEPTHS.values(), ids=BAD_DEPTHS.keys())
def test_a_max_depth_that_is_no_integer_of_at_least_one_is_an_invalid_request(tree: TestClient, query: str) -> None:
    """Given a `maxDepth` that is not one integer of at least 1, or a parameter beside it, then 400 `invalid-request`;
    `maxDepth=1` is answered."""
    _ = assert_problem(tree.get(f'{path(APEX, "descendants")}?{query}'), '/problems/invalid-request')
    assert answered(tree, path(APEX, 'descendants') + '?maxDepth=1')['total'] == 2


# --- childCount on parents and children (#113) ---

NONE: Final = 'no childCount'
CHILD_COUNTS: Final[dict[str, tuple[str, str, Mapping[str, int | str]]]] = {
    "C7's children": (
        TOP,
        'children',
        # C20 is a parent of C6; C30 of C8; C100 of C6, and of C8 by both kinds; C101 to C199 of C6.
        dict.fromkeys(CHILDREN, 0)
        | {'C20': 1, 'C30': 1}
        | dict.fromkeys(HUNDRED_CHILDREN, 1)
        | {'C100': 2, 'C1000': 1},
    ),
    # C7 has 205 children, one of them retired (C20) and one linked by both kinds (C188).
    "C100's parents": ('C100', 'parents', {TOP: 205, HUNDRED: 100}),
    "C8's parents, one of them no concept though it has a child": (
        FEW,
        'parents',
        {'C30': 1, 'C100': 2, ABSENT: NONE, 'C1000': 1},
    ),
    "C2000's parents": (SHORTCUT, 'parents', {APEX: 2, MIDDLE: 1}),
    "C3's children, one of them deprecated": (APEX, 'children', {SHORTCUT: 1, STEP: 1}),
}
"""A list, and each of its items' `childCount` worked out from `hierarchy_support`'s description."""


@pytest.mark.parametrize(('code', 'route', 'expected'), CHILD_COUNTS.values(), ids=CHILD_COUNTS.keys())
def test_each_parent_and_child_states_how_many_children_its_own_list_has(
    tree: TestClient, code: str, route: str, expected: Mapping[str, int | str]
) -> None:
    """Given a parents or children list, when every page is read, then each item's `childCount` is the number of that
    concept's children (0 for a leaf, a child of both kinds once, retired ones counted), the `total` of its own children
    list, and an item whose code the release holds no concept of has no `childCount`."""
    listed = path(code, route)
    found = walk(tree, listed, route, len(expected))

    assert {item['code']: item.get('childCount', NONE) for item in found} == expected
    last = found[-1]
    assert answered(tree, path(last['code'], 'children'))['total'] == last['childCount']


UNRELATED: Final = (4_000, 16_000)
"""Concepts, each with a parent edge, that no list read here names: the release at N and 4N."""
SCANNED_AT_MOST: Final = 1_000
"""Rows of the store one page of ten items with three or four children may read: far under the smaller release."""


def _wide(unrelated: int) -> str:
    """C900001 with ten children, each with three; C900002 with ten parents, each with three more children; and
    `unrelated` concepts beside them."""
    classes = [klass('C900001'), klass('C900002', *(parent(f'C{930_000 + index}') for index in range(10)))]
    for index in range(10):
        child, above = f'C{910_000 + index}', f'C{930_000 + index}'
        classes += [klass(child, parent('C900001')), klass(above)]
        classes += [klass(f'C{920_000 + 10 * index + at}', parent(child)) for at in range(3)]
        classes += [klass(f'C{940_000 + 10 * index + at}', parent(above)) for at in range(3)]
    classes += [klass(f'C{1_000_000 + index}', parent(f'C{2_000_000 + index}')) for index in range(unrelated)]
    return ''.join(classes)


def queries_sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, tuple[object, ...]]]:
    """From now on, each query any asyncpg connection sends, with its arguments."""
    sent: list[tuple[str, tuple[object, ...]]] = []
    execute = cast('Callable[..., Awaitable[object]]', getattr(asyncpg.Connection, '_execute'))  # noqa: B009

    async def recorded(connection: object, query: str, args: tuple[object, ...], *rest: object, **kw: object) -> object:
        sent.append((query, tuple(args)))
        return await execute(connection, query, args, *rest, **kw)

    monkeypatch.setattr(asyncpg.Connection, '_execute', recorded)
    return sent


def _scanned(node: dict[str, Any]) -> int:
    """The table rows a plan read: those each scan of a relation returned or threw away, over its loops."""
    own = 0
    if 'Relation Name' in node:
        passed = node['Actual Rows'] + node.get('Rows Removed by Filter', 0)
        own = round((passed + node.get('Rows Removed by Index Recheck', 0)) * node['Actual Loops'])
    return own + sum(_scanned(child) for child in node.get('Plans', []))


def rows_scanned(database: Database, sent: list[tuple[str, tuple[object, ...]]]) -> int:
    """The table rows PostgreSQL reads to answer the queries of `sent`, each run again under `explain analyze`."""

    async def explain(connection: asyncpg.Connection) -> int:
        total = 0
        for query, args in sent:
            plan = await connection.fetchval(f'explain (analyze, format json) {query}', *args)
            total += _scanned(json.loads(plan)[0]['Plan'])
        return total

    return database.run(explain)


@pytest.mark.parametrize('unrelated', UNRELATED, ids=['N', '4N'])
@pytest.mark.parametrize(('code', 'route', 'count'), [('C900001', 'children', 3), ('C900002', 'parents', 4)])
def test_counting_the_children_of_a_pages_items_reads_their_children_not_the_release(  # noqa: PLR0913, PLR0917
    database: Database,
    reader: Reader,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    unrelated: int,
    code: str,
    route: str,
    count: int,
) -> None:
    """Given a release of N or 4N concepts beside a list of ten items with a few children each, when the list is read,
    then it takes the queries an ancestors list takes (none per item), PostgreSQL reads rows for the items' children and
    not for the release (D26: rows, never time), and each item states its `childCount`."""
    del reader
    _ = load_current(database, build_document(tmp_path, release(_wide(unrelated))))

    with TestClient(create_app(), follow_redirects=False) as client:
        sent = queries_sent(monkeypatch)
        _ = answered(client, path(code, 'ancestors'))
        other = len(sent)
        sent.clear()
        items = answered(client, path(code, route))[route]
        page = list(sent)

    assert len(page) == other, f'{len(page)} queries for a page of {route}, {other} for one of ancestors'
    scanned = rows_scanned(database, page)
    assert 0 < scanned <= SCANNED_AT_MOST, f'{scanned} rows read beside {unrelated} unrelated concepts'
    assert [item.get('childCount') for item in items] == [count] * 10


# --- paths (#37) ---


def paths_of(code: str, version: str = '26.09d') -> str:
    return path(code, 'paths', version)


def assert_path_page(client: TestClient, body: dict[str, Any], expected: list[tuple[str, ...]]) -> None:
    """The page holds `expected`, and every concept on them once, by code number, each as A4's item with its
    `childCount`, the total of its own children list, where the state holds the concept."""
    assert body['paths'] == [{'codes': list(codes)} for codes in expected]
    on = sorted({code for codes in expected for code in codes}, key=lambda code: int(code[1:]))
    assert [item['code'] for item in body['concepts']] == on
    held = {item['code'] for item in body['concepts'] if 'stage' in item}
    counts = {code: {'childCount': answered(client, path(code, 'children'))['total']} for code in held}
    assert body['concepts'] == [item_of(client, code, counts.get(code, {})) for code in on]


@pytest.mark.parametrize(
    ('code', 'expected'),
    [
        (TOP, [(TOP,)]),
        (FEW, FEW_PATHS),
        (SHORTCUT, [(SHORTCUT, APEX), (SHORTCUT, 'C300', STEP, APEX)]),
    ],
    ids=['a root', 'a parent that is no concept', 'two routes of different lengths'],
)
def test_a_page_of_paths_lists_the_code_lists_and_each_concept_on_them_once(
    tree: TestClient, code: str, expected: list[tuple[str, ...]]
) -> None:
    """Given a concept, when its paths are read, then 200 as the contract states, with the concept's `state`,
    `license` and `code`, the paths in order, every concept they hold once in `concepts` by code number as A2's
    summary with `stage` and `childCount` (`code` alone where the state has no such concept), `total`, and no next
    page."""
    response = tree.get(paths_of(code))

    assert response.status_code == 200, response.text
    assert_conforms(response, 'paths')
    body = response.json()
    concept = answered(tree, concept_path(code))
    assert set(body) == {'state', 'license', 'code', 'paths', 'concepts', 'total', 'next', 'nextCursor'}
    assert (body['state'], body['license'], body['code']) == (concept['state'], concept['license'], code)
    assert (body['total'], body['next'], body['nextCursor']) == (len(expected), None, None)
    assert_path_page(tree, body, expected)


def test_the_stage_on_a_concept_of_a_path_is_retired_where_deprecated_and_absent_where_there_is_no_concept(
    tree: TestClient,
) -> None:
    """Given paths through a deprecated concept (C20 on `MANY`'s, `STEP` on `SHORTCUT`'s) and through a parent that is
    no concept (`FEW`'s), then the stage is `retired` on the deprecated ones, `active` on the others, and
    the code without a concept has its `code` alone."""
    many = {item['code']: item for item in answered(tree, paths_of(MANY))['concepts']}
    shortcut = {item['code']: item for item in answered(tree, paths_of(SHORTCUT))['concepts']}
    few = {item['code']: item for item in answered(tree, paths_of(FEW))['concepts']}

    assert (many['C20']['stage'], many[MANY]['stage'], many['C100']['stage']) == ('retired', 'active', 'active')
    assert (shortcut[STEP]['stage'], shortcut[APEX]['stage']) == ('retired', 'active')
    assert few[ABSENT] == {'code': ABSENT}


@pytest.mark.parametrize(
    ('code', 'expected'), [(MANY, MANY_PATHS), (EVEN, EVEN_PATHS)], ids=['201 paths', 'exactly two full pages']
)
@pytest.mark.parametrize('version', ['26.09d', 'current'])
def test_following_next_walks_every_path_once_in_order_on_the_release_first_read(  # noqa: PLR0913, PLR0917 - the case
    database: Database,
    reader: Reader,
    tmp_path: Path,
    code: str,
    expected: list[tuple[str, ...]],
    version: str,
) -> None:
    """Given more than 100 paths, when they are read, pinned or as `current`, and `next` is followed to the end, then
    pages of 100 but the last, every path once in order, each page with its own concepts and the whole `total`, `next`
    the paths of 26.09d with `nextCursor` as its one query parameter, both null on the last page."""
    del reader
    _ = load_hierarchy(database, tmp_path, even=True)
    seen: list[tuple[str, ...]] = []
    sizes: list[int] = []

    with TestClient(create_app(), follow_redirects=False) as client:
        url: str | None = paths_of(code, version)
        while url is not None and len(sizes) < 3:
            response = client.get(url)
            assert response.status_code == 200, response.text
            assert_conforms(response, 'paths')
            body = response.json()
            assert (body['total'], body['state']['version']) == (len(expected), '26.09d')
            page = expected[len(seen) : len(seen) + 100]
            assert_path_page(client, body, page)
            sizes.append(len(body['paths']))
            seen += [tuple(entry['codes']) for entry in body['paths']]
            url = body['next']
            if url is None:
                assert body['nextCursor'] is None
            else:
                split = urlsplit(url)
                assert (split.scheme, split.netloc, split.path) == ('', '', paths_of(code))
                assert parse_qsl(split.query) == [('cursor', body['nextCursor'])]

    assert url is None
    assert seen == expected
    assert sizes == [100] * (len(expected) // 100) + ([len(expected) % 100] if len(expected) % 100 else [])


def test_a_current_read_of_paths_names_the_pinned_url_and_head_answers_the_gets_headers(tree: TestClient) -> None:
    """Given `current`, when the second page of `MANY`'s paths is read, then `Content-Location` is the pinned URL of
    the same read, the cursor included; a pinned read has none; HEAD answers 200 with the GET's `ETag`."""
    cursor = cursor_of(tree, paths_of(MANY, 'current'))
    query = f'?cursor={cursor}'

    second = tree.get(paths_of(MANY, 'current') + query)
    head = tree.head(paths_of(MANY) + query)

    assert second.status_code == 200, second.text
    assert second.headers['content-location'] == paths_of(MANY) + query
    assert 'content-location' not in tree.get(paths_of(MANY)).headers
    assert head.status_code == 200
    assert head.headers['etag'] == tree.get(paths_of(MANY) + query).headers['etag']


NOT_ISSUED: Final = 'the cursor is not one this service issued'


@pytest.mark.parametrize(
    'offset',
    [0, 50, 101, 200, 300, -100, 100.0, 2**31, 2147483700, 10**30, True, '100', None],
    ids=[
        'zero',
        'not a multiple of 100',
        'one past a multiple',
        'equal to the total',
        'a multiple of 100 past the total',
        'negative',
        'a fraction',
        "past PostgreSQL's integer",
        "a multiple of 100 past PostgreSQL's integer",
        'a multiple of 100 past every integer column',
        'true',
        'text',
        'null',
    ],
)
def test_a_cursor_whose_offset_the_service_cannot_have_issued_is_an_invalid_request(
    database: Database, reader: Reader, tmp_path: Path, offset: object
) -> None:
    """Given `EVEN`'s 200 paths and its issued cursor with the offset (its last part) replaced, when it is sent, then
    400 `invalid-request` "the cursor is not one this service issued", naming the state it was sent to with its
    release's date: only a positive multiple of 100 below the total is one; as issued it is answered."""
    del reader
    _ = load_hierarchy(database, tmp_path, even=True)

    with TestClient(create_app(), follow_redirects=False) as client:
        parts = parts_of(cursor_of(client, paths_of(EVEN)))
        assert parts[-1] == 100
        assert client.get(paths_of(EVEN), params={'cursor': cursor_holding(parts)}).status_code == 200

        refused = client.get(paths_of(EVEN), params={'cursor': cursor_holding([*parts[:-1], offset])})

    body = assert_problem(refused, '/problems/invalid-request')
    assert body['detail'] == NOT_ISSUED
    assert body['state'] == {'terminology': 'ncit', 'version': '26.09d', 'date': 'September 28, 2026'}


@pytest.mark.parametrize('cursor', BAD_CURSORS.values(), ids=BAD_CURSORS.keys())
def test_a_paths_cursor_that_does_not_decode_or_breaks_the_contracts_form_is_an_invalid_request(
    client: TestClient, cursor: str
) -> None:
    """Given a cursor that does not decode to what the service issues, or that breaks the contract's pattern or
    length, then 400 `invalid-request` whose detail names the cursor."""
    body = assert_problem(client.get(f'{paths_of("C4835")}?cursor={cursor}'), '/problems/invalid-request')

    assert 'cursor' in body['detail']


@pytest.mark.parametrize(
    ('issued', 'sent'),
    [
        (path(MANY, 'parents'), paths_of(MANY)),
        (path(MANY, 'ancestors'), paths_of(MANY)),
        (path(TOP, 'children'), paths_of(MANY)),
        (paths_of(MANY), path(MANY, 'parents')),
        (paths_of(MANY), path(MANY, 'ancestors')),
    ],
    ids=['parents on paths', 'ancestors on paths', 'children on paths', 'paths on parents', 'paths on ancestors'],
)
def test_a_cursor_of_another_list_is_an_invalid_request(tree: TestClient, issued: str, sent: str) -> None:
    """Given a cursor that continues one list, when it is sent to or from paths, then 400 `invalid-request` whose
    detail names the cursor; where it was issued it is answered."""
    cursor = cursor_of(tree, issued)

    body = assert_problem(tree.get(sent, params={'cursor': cursor}), '/problems/invalid-request')

    assert 'cursor' in body['detail']
    assert tree.get(issued, params={'cursor': cursor}).status_code == 200


@pytest.mark.parametrize(
    ('issued', 'sent', 'named'),
    [
        (paths_of(MANY), paths_of(FEW), (MANY, FEW)),
        (paths_of(MANY, SYNTHETIC_VERSION), paths_of(MANY), (SYNTHETIC_VERSION, '26.09d')),
    ],
    ids=["another concept's", "another release's"],
)
def test_a_paths_cursor_of_another_concept_or_release_says_which_it_continues(
    tree: TestClient, issued: str, sent: str, named: tuple[str, str]
) -> None:
    """Given `MANY`'s paths cursor, when it is sent to another concept or release, then 400 `invalid-request` whose
    detail says why, naming both; where it was issued it is answered."""
    cursor = cursor_of(tree, issued)

    body = assert_problem(tree.get(sent, params={'cursor': cursor}), '/problems/invalid-request')

    assert body['detail'] != NOT_ISSUED
    assert 'cursor' in body['detail']
    assert all(part in body['detail'] for part in named), body['detail']
    assert tree.get(issued, params={'cursor': cursor}).status_code == 200


@pytest.mark.parametrize('query', ['maxDepth=2', 'limit=10', 'offset=100', 'cursor={c}&cursor={c}'])
def test_a_query_parameter_paths_does_not_take_is_an_invalid_request(tree: TestClient, query: str) -> None:
    """Given a query parameter but one `cursor`, then 400 `invalid-request`; the good cursor alone is answered."""
    cursor = cursor_of(tree, paths_of(MANY))

    refused = tree.get(f'{paths_of(MANY)}?{query.format(c=cursor)}')

    _ = assert_problem(refused, '/problems/invalid-request')
    assert tree.get(f'{paths_of(MANY)}?cursor={cursor}').status_code == 200


@pytest.mark.parametrize('depth', ['2147483647', '2147483648', '9' * 20])
def test_a_max_depth_past_every_depth_is_every_depth(tree: TestClient, depth: str) -> None:
    """Given a `maxDepth` deeper than any hierarchy, up to and past what a 32-bit integer holds, then the walk is the
    one without it, and the answer echoes `maxDepth` as asked."""
    body = answered(tree, path(APEX, 'descendants') + f'?maxDepth={depth}')

    assert body['descendants'] == answered(tree, path(APEX, 'descendants'))['descendants']
    assert body['maxDepth'] == int(depth)


def test_the_deepest_max_depth_accepted_continues_by_its_next_link(tree: TestClient) -> None:
    """Given the longest `maxDepth` the service accepts (20 digits) on a list of more than one page, then its `next`
    is followed to the rest: the service never issues a cursor it refuses."""
    depth = '9' * 20
    first = answered(tree, path(HUNDRED, 'descendants') + f'?maxDepth={depth}')

    rest = answered(tree, first['next'])

    assert [item['code'] for item in first['descendants'] + rest['descendants']] == [c for c, _ in HUNDRED_DESCENDANTS]


# --- the order of paths (#204): first one path through each direct parent ---

UNDER_EVEN: Final = 'C950000'
"""Added to the state with `EVEN`: below `EVEN`, whose 200 paths are more than a page, and below two children of `TOP`,
C1000 and C10000, whose code numbers are higher."""
UNDER_MANY: Final = 'C950001'
"""Below `MANY` alone: one parent and 201 paths."""


@pytest.fixture
def crowded(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the synthetic hierarchy with `EVEN`, `UNDER_EVEN` and `UNDER_MANY`."""
    del reader
    added = subclass_of(UNDER_EVEN, EVEN, 'C1000', 'C10000') + subclass_of(UNDER_MANY, MANY)
    _ = load_current(database, build_hierarchy_state(tmp_path / 'crowded', even=True, extra=added))
    with TestClient(create_app(), follow_redirects=False) as running:
        yield running


def walked_paths(client: TestClient, code: str, total: int) -> list[tuple[str, ...]]:
    """The codes of each path of every page of the concept's paths, `next` followed to the end."""
    return [tuple(found['codes']) for found in walk(client, path(code, 'paths'), 'paths', total)]


def test_the_first_paths_go_through_each_direct_parent_once_and_the_others_follow_in_the_old_order(
    tree: TestClient,
) -> None:
    """Given FEW with four direct parents over both kinds of edge (C100 by both, C500 no concept of the state), C100
    with two paths, when its paths are read, then first one through each parent in the order of their code numbers, of
    C100 the one that came first step by step, then the one left over: the same five paths, none twice."""
    parents = answered(tree, path(FEW, 'parents'))['total']

    found = walked_paths(tree, FEW, len(FEW_PATHS))

    assert found == FEW_PATHS
    assert len({steps[1] for steps in found[:parents]}) == parents == 4


def test_a_page_boundary_among_the_paths_through_each_parent_gives_every_path_once(tree: TestClient) -> None:
    """Given MANY with 101 direct parents and 201 paths, when every page is read, then first one path through each of
    the 101 parents, across the boundary of the first page, then the second path of C100 to C199."""
    found = walked_paths(tree, MANY, len(MANY_PATHS))

    assert found == MANY_PATHS
    assert len({steps[1] for steps in found[:101]}) == 101


def test_every_parent_has_a_path_on_the_first_page_also_where_the_first_parent_alone_has_more_than_a_page(
    crowded: TestClient,
) -> None:
    """Given a concept whose parent of the lowest code number has 200 paths and that has two further parents, when its
    paths are read, then the first page begins with one path through each of the three, and the walk over all pages
    gives each of the 202 paths once, the others step by step by code number."""
    old = [(UNDER_EVEN, *steps) for steps in EVEN_STEPS] + [
        (UNDER_EVEN, 'C1000', TOP),
        (UNDER_EVEN, 'C10000', TOP),
    ]
    firsts = [old[0], old[-2], old[-1]]

    page = answered(crowded, path(UNDER_EVEN, 'paths'))
    found = walked_paths(crowded, UNDER_EVEN, len(old))

    assert [tuple(one['codes']) for one in page['paths']][:3] == firsts
    assert found == firsts + old[1:-2]


@pytest.mark.parametrize(
    ('code', 'expected'),
    [(UNDER_MANY, [(UNDER_MANY, *steps) for steps in MANY_STEPS]), (TOP, [(TOP,)])],
    ids=['one parent', 'no parent'],
)
def test_the_paths_of_a_concept_with_one_parent_or_none_keep_their_order(
    crowded: TestClient, code: str, expected: list[tuple[str, ...]]
) -> None:
    """Given a concept with a single parent and 201 paths, or a top concept, when its paths are read page by page, then
    they are the paths step by step by code number, a hundred to a page."""
    first = answered(crowded, path(code, 'paths'))

    assert [tuple(one['codes']) for one in first['paths']] == expected[:100]
    assert walked_paths(crowded, code, len(expected)) == expected
