# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (the answers are JSON)
"""Behaviour of `GET|HEAD /terminology/{t}@{v}/concepts/{code}/relationships` (A5, #38), through the service: the
answer's shape, `kind` and `direction`, the walk over its pages and the cursor.

The rules this route shares with the others (tag, 304, lifetime, HEAD, trace context, CORS, 405, 404, 501, 503) are
in test_service_http.py and test_service_problems.py.
"""

import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast
from urllib.parse import parse_qsl
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
import pytest

from oncospec import store
from oncospec.service import create_app
from scripts.reference_queries import Reference
from tests.relationships_support import ABSENT
from tests.relationships_support import CROSSED_ASSOCIATION
from tests.relationships_support import CROSSED_ROLE
from tests.relationships_support import CROWD
from tests.relationships_support import CROWD_ROWS
from tests.relationships_support import DEEP
from tests.relationships_support import DEEP_ROWS
from tests.relationships_support import GONE
from tests.relationships_support import HUB
from tests.relationships_support import HUB_ROWS
from tests.relationships_support import NEAR
from tests.relationships_support import Row
from tests.relationships_support import load_relationships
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

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from oncospec.queries import Direction
    from oncospec.store import State
    from tests.service_support import Reader
    from tests.store_support import Database

DIRECTIONS: Final[tuple[Direction | None, ...]] = (None, 'outgoing', 'incoming')
KEYS: Final = {'state', 'license', 'code', 'relationships', 'total', 'next', 'nextCursor'}


def path(code: str, query: str = '', version: str = '26.09d') -> str:
    return f'{concept_path(code, version)}/relationships' + (f'?{query}' if query else '')


def item(client: TestClient, summaries: dict[str, dict[str, Any]], row: Row) -> dict[str, Any]:
    """The item A5 holds for `row`: its direction and kind, A2's summary of the other concept with `active` (`code`
    alone where the state has no such concept), and for a role its place."""
    if row.other not in summaries:
        summaries[row.other] = item_of(client, row.other, {})
    held = {
        'direction': row.direction,
        'kind': {'code': row.kind, 'type': row.type},
        'concept': summaries[row.other],
    }
    return held | (row.place or {})


@pytest.fixture
def synthetic(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the synthetic relationships (26.09d, current), with the two rows of the other table, and the
    same classes loaded as a second version that is not current."""
    del reader
    _ = load_relationships(database, tmp_path, second=True, crossed=True)
    with TestClient(create_app(), follow_redirects=False) as running:
        yield running


def assert_every_list_is_the_references(client: TestClient, reference: Reference) -> None:
    """Every concept's list, whole and in each direction, followed to the end, is the reference's."""
    everything = 10_000
    summaries: dict[str, dict[str, Any]] = {}
    items = 0
    for code in sorted(reference.concepts):
        for direction in DIRECTIONS:
            url = path(code, '' if direction is None else f'direction={direction}')
            expected = reference.relationships(code, direction=direction, limit=everything)
            assert expected.after is None
            found = walk(client, url, 'relationships', expected.total)
            assert found == [
                item(client, summaries, Row(entry.direction, entry.type, entry.kind, entry.other, entry.place))
                for entry in expected.relationships
            ], url
            items += len(found)
    assert items > 0


def test_every_fixture_concepts_relationships_are_the_references_answered_as_the_contract_states(
    client: TestClient, loaded: State, tmp_path: Path
) -> None:
    """Given every concept of the fixture, when its relationships are read, then 200 as the contract states, with A2's
    `state` and `license` of that concept and its `code`, no `kind` or `direction`; and followed to the end, whole and
    in each direction, the items are those `scripts/reference_queries.py` reads from the state's files, each with A2's
    summary of the other concept and `active`."""
    del loaded
    reference = Reference(tmp_path / 'state')

    for code in sorted(reference.concepts):
        response = client.get(path(code))
        assert response.status_code == 200, code
        assert_conforms(response, 'relationships')
        body = response.json()
        concept = answered(client, concept_path(code))
        assert set(body) == KEYS, code
        assert (body['state'], body['license'], body['code']) == (concept['state'], concept['license'], code)

    assert_every_list_is_the_references(client, reference)


def test_every_synthetic_concepts_relationships_followed_to_the_end_are_the_references(
    synthetic: TestClient, tmp_path: Path
) -> None:
    """Given every concept of the synthetic state, when its relationships are read, whole and in each direction, and
    `next` followed to the end, then the items are the reference's, in its order, and every page states its `total`."""
    assert_every_list_is_the_references(synthetic, Reference(tmp_path / 'relationships'))


def test_a_walk_whose_pages_end_between_roles_that_differ_only_in_nesting_serves_each_once_in_order(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given C90, whose first page ends on a role inside an `equivalentClass` intersection and whose second ends on one
    under a `unionOf`, the next row differing from it only in its `nesting`, when `next` is followed to the end, then
    every row is served exactly once, in A5's order, as the reference reads them."""
    del reader
    _ = load_relationships(database, tmp_path, deep=True)
    for end, top, operator in ((100, 'equivalentClass', 'intersectionOf'), (200, 'subClassOf', 'unionOf')):
        last, following = (row.place or {} for row in DEEP_ROWS[end - 1 : end + 1])
        assert (last['in'], last['expression']) == (following['in'], following['expression'])
        assert last['nesting'] != following['nesting']
        assert (last['in'], [step['operator'] for step in cast('list[dict[str, Any]]', last['nesting'])]) == (
            top,
            [operator],
        )
    reference = Reference(tmp_path / 'relationships').relationships(DEEP, limit=len(DEEP_ROWS))

    with TestClient(create_app(), follow_redirects=False) as client:
        found = walk(client, path(DEEP), 'relationships', len(DEEP_ROWS))
        summaries: dict[str, dict[str, Any]] = {}
        assert found == [item(client, summaries, row) for row in DEEP_ROWS]

    assert [(entry['concept']['code'], entry['nesting']) for entry in found] == [
        (row.other, (row.place or {})['nesting']) for row in reference.relationships
    ]


def test_a_role_carries_its_place_an_association_none_and_each_names_the_other_concept(synthetic: TestClient) -> None:
    """Given C40, when its relationships are read, then A5's order, each item with its direction, its kind's code and
    type and the other concept as A2 summarizes it with `active`; a role also with `in`, `expression` and `nesting` as
    the state holds them, an association with none of them; typed by the table the row is in."""
    body = answered(synthetic, path(HUB))
    roles = [row for row in HUB_ROWS if row.direction == 'outgoing' and row.type == 'role']
    links = [row for row in HUB_ROWS if row.direction == 'outgoing' and row.type == 'association']
    incoming = [row for row in HUB_ROWS if row.direction == 'incoming']
    expected = [*roles, CROSSED_ROLE, *links, CROSSED_ASSOCIATION, *incoming]
    summaries: dict[str, dict[str, Any]] = {}

    assert body['relationships'] == [item(synthetic, summaries, row) for row in expected]
    assert (body['total'], body['next'], body['nextCursor']) == (len(expected), None, None)


def test_the_other_concept_says_whether_it_is_active_and_only_its_code_where_there_is_none(
    synthetic: TestClient,
) -> None:
    """Given C40's association with a retired, deprecated concept and with a code that is no concept, then the first
    says `active` false and the second holds `code` alone; a concept that is not deprecated says true."""
    found = {
        entry['concept']['code']: entry['concept']
        for entry in answered(synthetic, path(HUB, 'kind=A2&direction=outgoing'))['relationships']
    }

    assert found[GONE]['active'] is False
    assert found[NEAR] == {
        'code': NEAR,
        'name': f'Synthetic {NEAR}',
        'semanticTypes': ['Zeta Type', 'Alpha Type', 'Zeta Type'],
        'active': True,
    }
    assert found[ABSENT] == {'code': ABSENT}


@pytest.mark.parametrize('kind', ['R777', 'A777'])
def test_a_kind_of_either_letter_finds_the_rows_of_the_table_that_holds_it(synthetic: TestClient, kind: str) -> None:
    """Given an association `R777` and a role `A777`, when each `kind` is asked for, then its one row, typed by its
    table."""
    body = answered(synthetic, path(HUB, f'kind={kind}'))
    row = CROSSED_ROLE if kind == 'A777' else CROSSED_ASSOCIATION

    assert body['relationships'] == [item(synthetic, {}, row)]
    assert (body['total'], body['kind']) == (1, kind)


@pytest.mark.parametrize('query', ['kind=R3', 'kind=A10', 'kind=R101', 'kind=R2&direction=incoming'], ids=str)
def test_a_declared_kind_no_row_uses_is_an_empty_list(synthetic: TestClient, query: str) -> None:
    """Given a `kind` the release declares that no row of the concept's list uses, then 200 with `[]`, `total` 0,
    `next` and `nextCursor` null, and the request's `kind` and `direction` echoed."""
    response = synthetic.get(path(CROWD, query))

    assert response.status_code == 200, response.text
    assert_conforms(response, 'relationships')
    body = response.json()
    assert (body['relationships'], body['total'], body['next'], body['nextCursor']) == ([], 0, None, None)
    assert {name: body[name] for name in ('kind', 'direction') if name in body} == dict(parse_qsl(query))


@pytest.mark.parametrize('code', [CROWD, 'C999999999'], ids=['a concept', 'no concept'])
@pytest.mark.parametrize('kind', ['R1', 'R999', 'A47', 'A999', 'R123456789'])
def test_a_kind_the_release_does_not_declare_is_an_invalid_request_before_the_concept_is_looked_for(
    synthetic: TestClient, kind: str, code: str
) -> None:
    """Given a `kind` of the right form that the release does not declare, when the relationships of a concept, or of
    a code the state holds no concept of, are asked for it, then 400 `invalid-request` whose detail names `kind` and
    the code asked as the kind, with the `state` it was resolved in."""
    body = assert_problem(synthetic.get(path(code, f'kind={kind}')), '/problems/invalid-request')

    assert 'kind' in body['detail']
    assert kind in body['detail']
    assert body['state'] == answered(synthetic, path(CROWD))['state']


def test_a_declared_kind_of_a_code_that_is_no_concept_is_still_an_unknown_concept(synthetic: TestClient) -> None:
    """Given a declared `kind` and a code the state holds no concept of, then 404 `unknown-concept`: the refusal of
    undeclared kinds does not stand in for the concept's."""
    _ = assert_problem(synthetic.get(path('C999999999', 'kind=A2')), '/problems/unknown-concept')


def test_a_kind_longer_than_a_kind_code_is_refused_unechoed(synthetic: TestClient) -> None:
    """Given a `kind` of the right form one character past the contract's bound (ten, the builder's bound on a code),
    then 400 `invalid-request` naming `kind`, never stored, and the value is not echoed."""
    kind = 'A' + '1' * 10

    body = assert_problem(synthetic.get(path(CROWD, f'kind={kind}')), '/problems/invalid-request')

    assert 'kind' in body['detail']
    assert kind not in body['detail']


WALKS: Final[dict[str, tuple[str, Callable[[tuple[str, str, str, str]], bool]]]] = {
    'all 340': ('', lambda _: True),
    'outgoing, 120': ('direction=outgoing', lambda row: row[0] == 'outgoing'),
    'incoming, 220': ('direction=incoming', lambda row: row[0] == 'incoming'),
    'one kind, 180': ('kind=A2', lambda row: row[2] == 'A2'),
    'one kind and direction, 120': ('kind=A2&direction=incoming', lambda row: (row[0], row[2]) == ('incoming', 'A2')),
}
"""A query of C50 with more than one page, and which of its rows it keeps."""


@pytest.mark.parametrize(('query', 'keeps'), WALKS.values(), ids=WALKS.keys())
@pytest.mark.parametrize('version', ['26.09d', 'current'])
def test_following_next_walks_the_whole_list_keeping_kind_and_direction(
    synthetic: TestClient, query: str, keeps: Callable[[tuple[str, str, str, str]], bool], version: str
) -> None:
    """Given a list longer than one page, pinned or as `current`, when `next` is followed to the end, then pages of 100
    but the last, together every row once in order; each page states the whole `total` and echoes `kind` and
    `direction` exactly where the request gave them; `next` is the same list of 26.09d with them and `nextCursor`;
    both are null on the last page."""
    expected = [row for row in CROWD_ROWS if keeps(row)]
    filters = dict(parse_qsl(query))
    url: str | None = path(CROWD, query, version)
    sizes: list[int] = []
    seen: list[tuple[str, str, str, str]] = []

    while url is not None and len(sizes) < 5:
        response = synthetic.get(url)
        assert response.status_code == 200, response.text
        assert_conforms(response, 'relationships')
        body = response.json()
        assert body['total'] == len(expected)
        assert body['state']['version'] == '26.09d'
        assert {name: body[name] for name in ('kind', 'direction') if name in body} == filters
        sizes.append(len(body['relationships']))
        seen += [
            (entry['direction'], entry['kind']['type'], entry['kind']['code'], entry['concept']['code'])
            for entry in body['relationships']
        ]
        url = body['next']
        if url is None:
            assert body['nextCursor'] is None
        else:
            split = urlsplit(url)
            assert (split.scheme, split.netloc, split.path) == ('', '', path(CROWD))
            assert sorted(parse_qsl(split.query)) == sorted({**filters, 'cursor': body['nextCursor']}.items())

    assert seen == expected
    full, rest = divmod(len(expected), 100)
    assert sizes == [100] * full + ([rest] if rest else [])


def test_a_list_of_exactly_one_page_has_no_next(synthetic: TestClient) -> None:
    """Given C50 with exactly 100 rows of R10, when they are read, then all 100, and `next` and `nextCursor` null."""
    body = answered(synthetic, path(CROWD, 'kind=R10'))

    assert len(body['relationships']) == 100
    assert (body['total'], body['next'], body['nextCursor']) == (100, None, None)


def test_a_current_read_names_the_pinned_url_with_its_filters_and_cursor(synthetic: TestClient) -> None:
    """Given `current`, when the second page of a list under `kind` and `direction` is read, then `Content-Location` is
    the pinned URL of the same read, both filters and the cursor included."""
    query = 'kind=A2&direction=incoming'
    cursor = cursor_of(synthetic, path(CROWD, query, 'current'))

    response = synthetic.get(path(CROWD, f'{query}&cursor={cursor}', 'current'))

    assert response.status_code == 200, response.text
    location = urlsplit(response.headers['content-location'])
    assert location.path == path(CROWD)
    assert sorted(parse_qsl(location.query)) == [('cursor', cursor), ('direction', 'incoming'), ('kind', 'A2')]


def test_a_head_of_a_next_page_answers_the_gets_headers(synthetic: TestClient) -> None:
    """Given the second page of a filtered list, when it is requested by HEAD, then 200 with the GET's `ETag`."""
    listed = path(CROWD, 'direction=incoming')
    url = with_query(listed, f'cursor={cursor_of(synthetic, listed)}')

    response = synthetic.head(url)

    assert response.status_code == 200
    assert response.headers['etag'] == synthetic.get(url).headers['etag']


CHILDREN: Final = f'{concept_path(CROWD)}/children'
FOREIGN_CURSORS: Final = {
    "the children list's": (CHILDREN, path(CROWD)),
    "the relationships', on children": (path(CROWD), CHILDREN),
    "another concept's": (path(CROWD), path(HUB)),
    "another release's": (path(CROWD, version=SYNTHETIC_VERSION), path(CROWD)),
    'one of no direction, under one': (path(CROWD), path(CROWD, 'direction=outgoing')),
    'one of a direction, without one': (path(CROWD, 'direction=outgoing'), path(CROWD)),
    'one of the other direction': (path(CROWD, 'direction=outgoing'), path(CROWD, 'direction=incoming')),
    'one of no kind, under one': (path(CROWD), path(CROWD, 'kind=A2')),
    'one of a kind, without one': (path(CROWD, 'kind=A2'), path(CROWD)),
    'one of another kind': (path(CROWD, 'kind=A2'), path(CROWD, 'kind=R10')),
    'one of a kind, with a direction added': (path(CROWD, 'kind=A2'), path(CROWD, 'kind=A2&direction=incoming')),
    'one of a kind and direction, without the direction': (
        path(CROWD, 'kind=A2&direction=incoming'),
        path(CROWD, 'kind=A2'),
    ),
    'one of a direction, under a kind alone': (path(CROWD, 'direction=incoming'), path(CROWD, 'kind=A2')),
}
"""Where each cursor was issued, and where it is sent."""


@pytest.mark.parametrize(('issued', 'sent'), FOREIGN_CURSORS.values(), ids=FOREIGN_CURSORS.keys())
def test_a_cursor_issued_for_another_list_concept_release_or_filter_is_an_invalid_request(
    synthetic: TestClient, issued: str, sent: str
) -> None:
    """Given a cursor that continues one list, when it is sent to another list, concept, release, `kind` or
    `direction`, then 400 `invalid-request` whose detail names the cursor; where it was issued it is still answered."""
    cursor = cursor_of(synthetic, issued)

    body = assert_problem(synthetic.get(with_query(sent, f'cursor={cursor}')), '/problems/invalid-request')

    assert 'cursor' in body['detail']
    assert synthetic.get(with_query(issued, f'cursor={cursor}')).status_code == 200


@pytest.mark.parametrize(
    ('issued', 'sent', 'said'),
    [
        (
            'kind=A2&direction=incoming',
            'kind=A2',
            'the cursor continues a walk of kind A2, incoming, not one of kind A2, both directions',
        ),
        (
            '',
            'direction=outgoing',
            'the cursor continues a walk of every kind, both directions, not one of every kind, outgoing',
        ),
    ],
    ids=['a kind and direction, sent without the direction', 'no filter, sent with a direction'],
)
def test_a_cursor_sent_with_other_filters_says_in_words_which_walk_it_continues(
    synthetic: TestClient, issued: str, sent: str, said: str
) -> None:
    """Given a cursor issued with or without `kind` and `direction`, when it is sent with other filters, then the
    detail says in words which walk the cursor continues and which was asked, never a Python value."""
    cursor = cursor_of(synthetic, path(CROWD, issued))

    refused = synthetic.get(with_query(path(CROWD, sent), f'cursor={cursor}'))

    assert assert_problem(refused, '/problems/invalid-request')['detail'] == said


def test_a_current_walk_cannot_continue_on_a_release_made_current_since(
    synthetic: TestClient, database: Database
) -> None:
    """Given the cursor of a `current` read of 26.09d, when another release is made current and the cursor is sent to
    `current`, then 400 `invalid-request`; on 26.09d, which `next` names, the walk goes on."""
    first = answered(synthetic, path(CROWD, version='current'))
    database.run(lambda connection: store.activate(connection, 'ncit', SYNTHETIC_VERSION))

    refused = synthetic.get(path(CROWD, f'cursor={first["nextCursor"]}', 'current'))

    _ = assert_problem(refused, '/problems/invalid-request')
    assert answered(synthetic, first['next'])['state']['version'] == '26.09d'


def test_the_detail_says_why_the_cursor_was_refused(synthetic: TestClient) -> None:
    """Given a cursor that does not decode, one of another list, one of another concept, one of another release and one
    of another `direction`, when each is refused, then the five details differ from one another: each says why, those
    of another list or concept naming the concept asked, and each problem names the state read (X1)."""
    cursor = cursor_of(synthetic, path(CROWD))
    children = cursor_of(synthetic, CHILDREN)
    second = cursor_of(synthetic, path(CROWD, version=SYNTHETIC_VERSION))
    sent = [
        path(CROWD, 'cursor=AAAA'),
        path(CROWD, f'cursor={children}'),
        path(HUB, f'cursor={cursor}'),
        path(CROWD, f'cursor={second}'),
        path(CROWD, f'direction=incoming&cursor={cursor}'),
    ]

    state = answered(synthetic, path(CROWD))['state']

    bodies = [assert_problem(synthetic.get(url), '/problems/invalid-request') for url in sent]

    details = [body['detail'] for body in bodies]
    assert len(set(details)) == 5, details
    assert CROWD in details[1].split(), details[1]
    assert HUB in details[2].split(), details[2]
    assert [body.get('state') for body in bodies] == [state] * 5


@pytest.mark.parametrize('cursor', BAD_CURSORS.values(), ids=BAD_CURSORS.keys())
def test_a_cursor_that_does_not_decode_or_breaks_the_contracts_form_is_an_invalid_request(
    client: TestClient, cursor: str
) -> None:
    """Given a cursor that does not decode to what the service issues, or that breaks the contract's pattern or length,
    then 400 `invalid-request` whose detail names the cursor, never a server error."""
    body = assert_problem(client.get(path('C4835', f'cursor={cursor}')), '/problems/invalid-request')

    assert 'cursor' in body['detail']


FORGERIES: Final[dict[str, object]] = {'a number': 12345, 'true': True, 'a lone surrogate': '\ud800'}


@pytest.mark.parametrize('value', FORGERIES.values(), ids=FORGERIES.keys())
def test_an_issued_cursor_with_any_one_part_replaced_is_an_invalid_request(
    synthetic: TestClient, value: object
) -> None:
    """Given an issued cursor under `kind` and `direction`, when any one of its parts is replaced by something the
    service never writes there, or one part is dropped or added, then 400 `invalid-request` whose detail names the
    cursor, never a server error; rewritten unchanged it is answered. It does not reach inside a part."""
    listed = path(CROWD, 'kind=A2&direction=incoming')
    parts = parts_of(cursor_of(synthetic, listed))
    assert (
        synthetic.get(
            listed, params={'cursor': cursor_holding(parts)} | dict(parse_qsl(urlsplit(listed).query))
        ).status_code
        == 200
    )
    forged = [[*parts[:at], value, *parts[at + 1 :]] for at in range(len(parts))]
    forged += [parts[:-1], [*parts, value]]

    for changed in forged:
        refused = synthetic.get(with_query(listed, f'cursor={cursor_holding(changed)}'))

        assert 'cursor' in assert_problem(refused, '/problems/invalid-request')['detail'], changed


PLACE: Final = {'in': 'subClassOf', 'expression': 0, 'nesting': []}
"""A role's place, as a key holds it in JSON text."""


def role_key(**changed: object) -> list[object]:
    """A role's key (direction, type, kind, other, place) of the form the service issues, with the `changed` place
    fields: its place written as the service writes it, so that only the changed field is not of that form."""
    return ['outgoing', 'role', 'R2', 'C41', json.dumps(PLACE | changed, sort_keys=True, separators=(',', ':'))]


BAD_KEYS: Final[dict[str, object]] = {
    "a kind past PostgreSQL's integer": ['outgoing', 'role', 'R2147483648', 'C41', role_key()[-1]],
    "an expression past PostgreSQL's integer": role_key(expression=2**31),
    'a direction the service does not write': ['sideways', 'role', 'R2', 'C41', role_key()[-1]],
    'a type the service does not write': ['outgoing', 'roles', 'R2', 'C41', role_key()[-1]],
    'a kind of another form': ['outgoing', 'role', 'X1', 'C41', role_key()[-1]],
    'a code of another form': ['outgoing', 'role', 'R2', 'C0', role_key()[-1]],
    'an empty place for a role': ['outgoing', 'role', 'R2', 'C41', ''],
    'a place without its fields': ['outgoing', 'role', 'R2', 'C41', '{}'],
    'a place that is no JSON': ['outgoing', 'role', 'R2', 'C41', 'not json'],
    'a place that is a list': ['outgoing', 'role', 'R2', 'C41', '[]'],
    'a place in neither subClassOf nor equivalentClass': role_key(**{'in': 'disjointWith'}),
    'an expression that is true': role_key(expression=True),
    'a nesting of another operator': role_key(nesting=[{'operator': 'complementOf', 'member': 0}]),
    'a nesting member below zero': role_key(nesting=[{'operator': 'intersectionOf', 'member': -1}]),
    'a nesting member that is true': role_key(nesting=[{'operator': 'intersectionOf', 'member': True}]),
    'a nesting step that is no object': role_key(nesting=[1]),
    'a place with its nesting alone': ['outgoing', 'role', 'R2', 'C41', '{"nesting":[]}'],
    "an association with a role's place": ['outgoing', 'association', 'A2', 'C41', role_key()[-1]],
}
"""A key replaced inside: one part, or one field of a role's place, that the service never writes so."""

BAD_FILTERS: Final[dict[str, object]] = {
    'a kind of another form': ['X1', None],
    'a direction the service does not write': [None, 'sideways'],
    'a lone surrogate as the kind': ['\ud800', None],
}
"""The filters part replaced inside: (kind, direction) of a form the service never writes."""


@pytest.mark.parametrize(
    ('at', 'value'),
    [*((5, key) for key in BAD_KEYS.values()), *((4, filters) for filters in BAD_FILTERS.values())],
    ids=[*(f'key: {name}' for name in BAD_KEYS), *(f'filters: {name}' for name in BAD_FILTERS)],
)
def test_a_cursor_with_a_key_or_filters_forged_inside_is_not_one_this_service_issued(
    synthetic: TestClient, at: int, value: object
) -> None:
    """Given an issued cursor whose key or filters are replaced by a value of a form the service never writes there,
    then 400 `invalid-request` saying the cursor is not one this service issued, naming the state read, never a server
    error and never an echo of the forged text."""
    state = answered(synthetic, path(CROWD))['state']
    parts = parts_of(cursor_of(synthetic, path(CROWD)))
    parts[at] = value

    refused = synthetic.get(path(CROWD, f'cursor={cursor_holding(parts)}'))

    body = assert_problem(refused, '/problems/invalid-request')
    assert (body['detail'], body.get('state')) == ('the cursor is not one this service issued', state)


@pytest.mark.parametrize('rewrite', OUTSIDE_THE_CONTRACTS_FORM.values(), ids=OUTSIDE_THE_CONTRACTS_FORM.keys())
def test_an_issued_cursor_rewritten_outside_the_contracts_form_is_refused_as_an_invalid_parameter(
    synthetic: TestClient, rewrite: Callable[[str], str]
) -> None:
    """Given an issued cursor rewritten so that it says the same but breaks the contract's pattern or length, when it
    is sent, then 400 `invalid-request` naming the query parameter; as issued it is answered."""
    listed = path(CROWD)
    cursor = cursor_of(synthetic, listed)
    changed = rewrite(cursor)
    assert changed != cursor

    body = assert_problem(synthetic.get(listed, params={'cursor': changed}), '/problems/invalid-request')

    assert body['detail'].startswith('query cursor: '), body['detail']
    assert synthetic.get(listed, params={'cursor': cursor}).status_code == 200


BAD_VALUES: Final = {
    'kind': ['X1', 'R0', 'r1', 'a8', 'R01', 'R', '2', '', 'R2,R3', 'R2%20'],
    'direction': ['both', 'Outgoing', 'out', '', 'outgoing,incoming'],
}


@pytest.mark.parametrize(
    ('name', 'value'),
    [(name, value) for name, values in BAD_VALUES.items() for value in values],
    ids=[f'{name}={value}' for name, values in BAD_VALUES.items() for value in values],
)
def test_a_kind_or_direction_of_the_wrong_form_is_an_invalid_request_naming_it(
    client: TestClient, name: str, value: str
) -> None:
    """Given a `kind` that is no R- or A-code, or a `direction` that is neither of the two, then 400 `invalid-request`
    whose detail names the parameter; the concept's list without it is answered."""
    body = assert_problem(client.get(path('C4835', f'{name}={value}')), '/problems/invalid-request')

    assert name in body['detail']
    assert client.get(path('C4835')).status_code == 200


@pytest.mark.parametrize(
    'query',
    [
        'limit=10',
        'maxDepth=1',
        'view=summary',
        'Kind=A2',
        'kind=A2&kind=A2',
        'kind=A2&kind=R10',
        'direction=incoming&direction=incoming',
        'direction=incoming&color=blue',
        'cursor={c}&cursor={c}',
        'cursor={c}&color=blue',
    ],
)
def test_a_query_parameter_the_route_does_not_take_is_an_invalid_request(synthetic: TestClient, query: str) -> None:
    """Given a query parameter the route does not take, or one it takes given twice, then 400 `invalid-request`; the
    good cursor alone is answered."""
    cursor = cursor_of(synthetic, path(CROWD))

    refused = synthetic.get(path(CROWD, query.format(c=cursor)))

    _ = assert_problem(refused, '/problems/invalid-request')
    assert synthetic.get(path(CROWD, f'cursor={cursor}')).status_code == 200
