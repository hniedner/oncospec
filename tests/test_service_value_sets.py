# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (the answers are JSON and schemathesis's loader is untyped)
"""Behaviour of `GET|HEAD /terminology/{t}@{v}/value-sets/{id}` and `/members` (A9, #45), through the service: what a
value set is, the answer's shape, the walk over the members' pages, the cursor and the query.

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

from oncospec.service import create_app
from tests.service_support import BAD_CURSORS
from tests.service_support import CONTRACT
from tests.service_support import OUTSIDE_THE_CONTRACTS_FORM
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import concept_path
from tests.service_support import cursor_holding
from tests.service_support import cursor_of
from tests.service_support import item_of
from tests.service_support import parts_of
from tests.service_support import with_query
from tests.store_support import SYNTHETIC_VERSION
from tests.value_sets_support import ABSENT_MEMBER
from tests.value_sets_support import ABSENT_SET
from tests.value_sets_support import EMPTY
from tests.value_sets_support import FULL
from tests.value_sets_support import FULL_MEMBERS
from tests.value_sets_support import GONE
from tests.value_sets_support import MAIN
from tests.value_sets_support import MAIN_MEMBERS
from tests.value_sets_support import NESTED
from tests.value_sets_support import NESTED_MEMBERS
from tests.value_sets_support import PLAIN
from tests.value_sets_support import RETIRED
from tests.value_sets_support import UNFLAGGED
from tests.value_sets_support import UNFLAGGED_MEMBERS
from tests.value_sets_support import UNPUBLISHED
from tests.value_sets_support import load_value_sets

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from httpx2 import Response

    from tests.service_support import Reader
    from tests.store_support import Database


def value_set(code: str, version: str = '26.09d') -> str:
    return f'/terminology/ncit@{version}/value-sets/{code}'


def members_of(code: str, version: str = '26.09d') -> str:
    return f'{value_set(code, version)}/members'


ROUTES: Final = {'value set': value_set, 'members': members_of}


def assert_conforms_to(response: Response, path: str) -> None:
    """The response is one the contract allows for a GET of `path`, the contract's own path template."""
    contract = schemathesis.openapi.from_path(CONTRACT)
    _ = contract[path]['GET'].validate_response(response)


@pytest.fixture
def synthetic(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the synthetic value sets (26.09d, current), and the same classes loaded as a second version
    that is not current."""
    del reader
    _ = load_value_sets(database, tmp_path, second=True)
    with TestClient(create_app(), follow_redirects=False) as running:
        yield running


@pytest.mark.parametrize(
    ('code', 'count', 'publish', 'stage'),
    [
        (MAIN, 207, 'Yes', 'active'),
        (UNFLAGGED, 3, 'No', 'active'),
        (NESTED, 2, None, 'active'),
        (EMPTY, 0, 'Yes', 'active'),
        (RETIRED, 1, None, 'retired'),
    ],
    ids=['flagged Yes', 'flagged No, with members', 'no flag', 'flagged Yes, without members', 'deprecated'],
)
def test_a_value_set_is_answered_with_its_concept_its_number_of_members_and_its_publish_flag(
    synthetic: TestClient, code: str, count: int, publish: str | None, stage: str
) -> None:
    """Given an `A8` target or a concept flagged `Yes`, when it is read, then 200 as the contract states, exactly the
    state and licence of its concept, the concept as A2 summarizes it with `stage`, `members` the number of its direct
    members and `publish` as `P372` spells it, absent where it holds none."""
    response = synthetic.get(value_set(code))

    assert response.status_code == 200, response.text
    assert_conforms_to(response, '/terminology/{t}@{v}/value-sets/{id}')
    concept = answered(synthetic, concept_path(code))
    item = item_of(synthetic, code, {})
    assert item['stage'] == stage
    assert response.json() == {
        'state': concept['state'],
        'license': concept['license'],
        'concept': item,
        'members': count,
    } | ({} if publish is None else {'publish': publish})


NOT_VALUE_SETS: Final = {
    'flagged No, without members': UNPUBLISHED,
    'the target of another association only': PLAIN,
    'a member and no value set': 'C9',
    'an A8 target without a concept': ABSENT_SET,
    'a member code without a concept': ABSENT_MEMBER,
    'a code nothing names': 'C999999999',
}


@pytest.mark.parametrize('route', ROUTES.values(), ids=ROUTES.keys())
@pytest.mark.parametrize('code', NOT_VALUE_SETS.values(), ids=NOT_VALUE_SETS.keys())
def test_a_code_that_is_no_value_set_is_an_unknown_value_set_of_the_release(
    synthetic: TestClient, route: Callable[[str, str], str], code: str
) -> None:
    """Given a concept that is no value set, or a code without a concept, when it or its members are read, pinned or as
    `current`, then 404 `unknown-value-set` naming the state, its detail the code and the release."""
    for version in ('26.09d', 'current'):
        body = assert_problem(synthetic.get(route(code, version)), '/problems/unknown-value-set')

        assert body['state']['version'] == '26.09d'
        assert code in body['detail']
        assert 'ncit@26.09d' in body['detail']


@pytest.mark.parametrize('route', ROUTES.values(), ids=ROUTES.keys())
@pytest.mark.parametrize('code', ['X1', 'C0', 'C012', 'c800000', '800000'])
def test_a_malformed_id_is_an_invalid_request_naming_it(
    synthetic: TestClient, route: Callable[[str, str], str], code: str
) -> None:
    """Given an `id` that is no code, when the value set or its members are read, then 400 `invalid-request` whose
    detail names `id`."""
    body = assert_problem(synthetic.get(route(code, '26.09d')), '/problems/invalid-request')

    assert 'path id' in body['detail']


@pytest.mark.parametrize(
    ('code', 'expected'),
    [(MAIN, MAIN_MEMBERS), (UNFLAGGED, UNFLAGGED_MEMBERS), (NESTED, NESTED_MEMBERS)],
    ids=['207 members', 'holding a value set', 'the nested one'],
)
@pytest.mark.parametrize('version', ['26.09d', 'current'])
def test_following_next_walks_the_direct_members_once_in_code_number_order_on_the_release_first_read(
    synthetic: TestClient, code: str, expected: list[str], version: str
) -> None:
    """Given a value set, when its members are read, pinned or as `current`, and `next` is followed to the end, then
    pages of 100 but the last, every direct member once by code number as A4 lists a concept, each page with the state,
    licence, `id` and whole `total`, `next` the members of 26.09d with `nextCursor` as its one query parameter, both
    null on the last page."""
    concept = answered(synthetic, concept_path(code))
    url: str | None = members_of(code, version)
    sizes: list[int] = []
    seen: list[dict[str, Any]] = []

    while url is not None and len(sizes) < 3:
        response = synthetic.get(url)
        assert response.status_code == 200, response.text
        assert_conforms_to(response, '/terminology/{t}@{v}/value-sets/{id}/members')
        body = response.json()
        assert set(body) == {'state', 'license', 'id', 'members', 'total', 'next', 'nextCursor'}
        assert (body['state'], body['license']) == (concept['state'], concept['license'])
        assert (body['id'], body['total']) == (code, len(expected))
        sizes.append(len(body['members']))
        seen += body['members']
        url = body['next']
        if url is None:
            assert body['nextCursor'] is None
        else:
            split = urlsplit(url)
            assert (split.scheme, split.netloc, split.path) == ('', '', members_of(code))
            assert parse_qsl(split.query) == [('cursor', body['nextCursor'])]

    assert url is None
    assert seen == [item_of(synthetic, member, {}) for member in expected]
    full, rest = divmod(len(expected), 100)
    assert sizes == [100] * full + ([rest] if rest else [])


def test_a_deprecated_member_is_retired_and_a_member_without_a_concept_is_its_code_alone(
    synthetic: TestClient,
) -> None:
    """Given a member that is retired and deprecated and one the state holds no concept for, when the members are read,
    then the first says the stage `retired`, the second holds `code` alone and another member says `active`."""
    found = {entry['code']: entry for entry in answered(synthetic, members_of(MAIN))['members']}

    assert found[GONE]['stage'] == 'retired'
    assert found[ABSENT_MEMBER] == {'code': ABSENT_MEMBER}
    assert found['C9'] == {'code': 'C9', 'name': 'Synthetic C9', 'stage': 'active'}


@pytest.mark.parametrize(
    ('code', 'expected'), [(FULL, FULL_MEMBERS), (EMPTY, [])], ids=['exactly one page', 'flagged Yes, without members']
)
def test_a_list_that_fits_one_page_has_no_next(synthetic: TestClient, code: str, expected: list[str]) -> None:
    """Given a value set of exactly 100 members, or one flagged `Yes` without any, when its members are read, then all
    of them, `total` their number and `next` and `nextCursor` null."""
    body = answered(synthetic, members_of(code))

    assert [entry['code'] for entry in body['members']] == expected
    assert (body['total'], body['next'], body['nextCursor']) == (len(expected), None, None)


def test_a_current_read_names_the_pinned_url_and_head_answers_the_gets_headers(synthetic: TestClient) -> None:
    """Given `current`, when a value set and the second page of its members are read, then `Content-Location` is the
    pinned URL of the same read, the cursor included; a pinned read has none; HEAD of either answers 200 with the GET's
    `ETag`."""
    query = f'?cursor={cursor_of(synthetic, members_of(MAIN, "current"))}'

    for current, pinned in (
        (value_set(MAIN, 'current'), value_set(MAIN)),
        (members_of(MAIN, 'current') + query, members_of(MAIN) + query),
    ):
        response = synthetic.get(current)
        head = synthetic.head(pinned)

        assert response.status_code == 200, response.text
        assert response.headers['content-location'] == pinned
        read = synthetic.get(pinned)
        assert 'content-location' not in read.headers
        assert head.status_code == 200
        assert head.headers['etag'] == read.headers['etag']


CHILDREN: Final = f'{concept_path(MAIN)}/children'
RELATIONSHIPS: Final = f'{concept_path(MAIN)}/relationships'
FOREIGN_CURSORS: Final = {
    "another value set's": (members_of(MAIN), members_of(UNFLAGGED)),
    "another release's": (members_of(MAIN, SYNTHETIC_VERSION), members_of(MAIN)),
    "the children list's": (CHILDREN, members_of(MAIN)),
    "the relationships'": (RELATIONSHIPS, members_of(MAIN)),
    "the members', on children": (members_of(MAIN), CHILDREN),
    "the members', on relationships": (members_of(MAIN), RELATIONSHIPS),
}
"""Where each cursor was issued, and where it is sent."""


@pytest.mark.parametrize(('issued', 'sent'), FOREIGN_CURSORS.values(), ids=FOREIGN_CURSORS.keys())
def test_a_cursor_issued_for_another_value_set_list_or_release_is_an_invalid_request(
    synthetic: TestClient, issued: str, sent: str
) -> None:
    """Given a cursor that continues one list, when it is sent to another value set, list or release, then 400
    `invalid-request` whose detail names the cursor; where it was issued it is still answered."""
    cursor = cursor_of(synthetic, issued)

    body = assert_problem(synthetic.get(with_query(sent, f'cursor={cursor}')), '/problems/invalid-request')

    assert 'cursor' in body['detail']
    assert synthetic.get(with_query(issued, f'cursor={cursor}')).status_code == 200


@pytest.mark.parametrize(
    ('issued', 'sent', 'said'),
    [
        (CHILDREN, members_of(MAIN), f'the cursor continues the children of {MAIN}, not the members of {MAIN}'),
        (members_of(MAIN), CHILDREN, f'the cursor continues the members of {MAIN}, not the children of {MAIN}'),
        (
            RELATIONSHIPS,
            members_of(MAIN),
            f'the cursor continues the relationships of {MAIN}, not the members of {MAIN}',
        ),
        (
            members_of(MAIN),
            RELATIONSHIPS,
            f'the cursor continues the members of {MAIN}, not the relationships of {MAIN}',
        ),
    ],
    ids=['children on members', 'members on children', 'relationships on members', 'members on relationships'],
)
def test_a_cursor_sent_to_or_from_the_members_says_which_list_it_continues(
    synthetic: TestClient, issued: str, sent: str, said: str
) -> None:
    """Given a cursor the service issued for a list of the concept, when it is sent to the members of the same code's
    value set, or the other way round, then the detail names both lists; never that the service did not issue it."""
    refused = synthetic.get(with_query(sent, f'cursor={cursor_of(synthetic, issued)}'))

    assert assert_problem(refused, '/problems/invalid-request')['detail'] == said


def test_a_cursor_of_one_value_set_is_refused_on_another_that_holds_its_last_code_too(synthetic: TestClient) -> None:
    """Given a cursor of MAIN's members whose last code (C9) is a member of UNFLAGGED too, with one after it there,
    when it is sent to UNFLAGGED's members, then 400 `invalid-request` naming both value sets: a cursor continues only
    the value set it was issued for, not every one that shares its key."""
    parts = parts_of(cursor_of(synthetic, members_of(MAIN)))
    shared = cursor_holding([*parts[:-1], 'C9'])
    assert 'C9' in MAIN_MEMBERS
    assert 'C9' in UNFLAGGED_MEMBERS[:-1]

    body = assert_problem(synthetic.get(members_of(UNFLAGGED), params={'cursor': shared}), '/problems/invalid-request')

    assert body['detail'] == f'the cursor continues the members of {MAIN}, not the members of {UNFLAGGED}'


@pytest.mark.parametrize('cursor', BAD_CURSORS.values(), ids=BAD_CURSORS.keys())
def test_a_cursor_that_does_not_decode_or_breaks_the_contracts_form_is_an_invalid_request(
    synthetic: TestClient, cursor: str
) -> None:
    """Given a cursor that does not decode to what the service issues, or that breaks the contract's pattern or length,
    then 400 `invalid-request` whose detail names the cursor, never a server error."""
    body = assert_problem(synthetic.get(f'{members_of(MAIN)}?cursor={cursor}'), '/problems/invalid-request')

    assert 'cursor' in body['detail']


FORGERIES: Final[dict[str, object]] = {
    'a number': 12345,
    "a number past PostgreSQL's integer": 2**31,
    'true': True,
    'a lone surrogate': '\ud800',
    'a list': [1, 'C9'],
}


@pytest.mark.parametrize('value', FORGERIES.values(), ids=FORGERIES.keys())
def test_an_issued_cursor_with_any_one_part_replaced_is_an_invalid_request(
    synthetic: TestClient, value: object
) -> None:
    """Given an issued cursor, when any one of its parts is replaced by something the service never writes there, or
    one part is dropped or added, then 400 `invalid-request` whose detail names the cursor, never a server error;
    rewritten unchanged it is answered. It does not reach inside a part."""
    parts = parts_of(cursor_of(synthetic, members_of(MAIN)))
    assert synthetic.get(members_of(MAIN), params={'cursor': cursor_holding(parts)}).status_code == 200
    forged = [[*parts[:at], value, *parts[at + 1 :]] for at in range(len(parts))]
    forged += [parts[:-1], [*parts, value]]

    for changed in forged:
        refused = synthetic.get(members_of(MAIN), params={'cursor': cursor_holding(changed)})

        assert 'cursor' in assert_problem(refused, '/problems/invalid-request')['detail'], changed


@pytest.mark.parametrize(
    'key',
    ['C2147483648', f'C{10**30}', 'C0', 'C010', 'X1', ''],
    ids=[
        "a code past PostgreSQL's integer",
        'a code past every integer column',
        'C0',
        'a leading zero',
        'no code',
        'empty',
    ],
)
def test_a_cursor_with_a_key_the_service_cannot_have_issued_is_an_invalid_request(
    synthetic: TestClient, key: str
) -> None:
    """Given an issued cursor whose key (its last part, the last code served) is replaced by one the service never
    writes there, then 400 `invalid-request` whose detail names the cursor and which names the state that was resolved:
    never a server error, never an empty page."""
    parts = parts_of(cursor_of(synthetic, members_of(MAIN)))
    assert parts[-1] == MAIN_MEMBERS[99]

    refused = synthetic.get(members_of(MAIN), params={'cursor': cursor_holding([*parts[:-1], key])})

    body = assert_problem(refused, '/problems/invalid-request')
    assert 'cursor' in body['detail']
    assert body['state'] == answered(synthetic, members_of(MAIN))['state']


@pytest.mark.parametrize(
    'key',
    ['C11', MAIN_MEMBERS[-1], 'C2147483648', f'C{10**30}'],
    ids=['a code that is no member', 'the last member', "past PostgreSQL's integer", 'past every member'],
)
def test_a_cursor_whose_key_is_no_member_with_one_after_it_is_not_one_this_service_issued(
    synthetic: TestClient, key: str
) -> None:
    """Given an issued cursor whose key is replaced by a code of the issued form that is no member of the value set,
    or by its last member (no member follows it), then 400 `invalid-request` saying the cursor is not one this service
    issued, naming the state read."""
    state = answered(synthetic, members_of(MAIN))['state']
    parts = parts_of(cursor_of(synthetic, members_of(MAIN)))

    refused = synthetic.get(members_of(MAIN), params={'cursor': cursor_holding([*parts[:-1], key])})

    body = assert_problem(refused, '/problems/invalid-request')
    assert (body['detail'], body.get('state')) == ('the cursor is not one this service issued', state)


REFUSED_CURSORS: Final[dict[str, tuple[Callable[[TestClient], str], str]]] = {
    'of no form the service issues': (lambda _client: cursor_holding(['members']), members_of(MAIN)),
    "another value set's": (lambda client: cursor_of(client, members_of(MAIN)), members_of(UNFLAGGED)),
    "another release's": (lambda client: cursor_of(client, members_of(MAIN, SYNTHETIC_VERSION)), members_of(MAIN)),
}
"""A cursor each way the members refuse one before they read the list, and where it is sent."""


@pytest.mark.parametrize(('cursor', 'sent'), REFUSED_CURSORS.values(), ids=REFUSED_CURSORS.keys())
def test_a_refused_cursor_names_the_state_read(
    synthetic: TestClient, cursor: Callable[[TestClient], str], sent: str
) -> None:
    """Given a cursor this service did not issue, or one it issued for another value set or another release, when it
    is sent to the members, then the 400 `invalid-request` names the state read, as the answer without it does."""
    state = answered(synthetic, sent)['state']

    refused = synthetic.get(sent, params={'cursor': cursor(synthetic)})

    assert assert_problem(refused, '/problems/invalid-request').get('state') == state


@pytest.mark.parametrize('rewrite', OUTSIDE_THE_CONTRACTS_FORM.values(), ids=OUTSIDE_THE_CONTRACTS_FORM.keys())
def test_an_issued_cursor_rewritten_outside_the_contracts_form_is_refused_as_an_invalid_parameter(
    synthetic: TestClient, rewrite: Callable[[str], str]
) -> None:
    """Given an issued cursor rewritten so that it says the same but breaks the contract's pattern or length, when it
    is sent, then 400 `invalid-request` naming the query parameter; as issued it is answered."""
    listed = members_of(MAIN)
    cursor = cursor_of(synthetic, listed)
    changed = rewrite(cursor)
    assert changed != cursor

    body = assert_problem(synthetic.get(listed, params={'cursor': changed}), '/problems/invalid-request')

    assert body['detail'].startswith('query cursor: '), body['detail']
    assert synthetic.get(listed, params={'cursor': cursor}).status_code == 200


@pytest.mark.parametrize(
    'query',
    ['limit=10', 'kind=A8', 'maxDepth=1', 'view=summary', 'cursor={c}&cursor={c}', 'cursor={c}&color=blue'],
)
def test_a_query_parameter_the_members_do_not_take_is_an_invalid_request(synthetic: TestClient, query: str) -> None:
    """Given a query parameter the members route does not take, or `cursor` given twice, then 400 `invalid-request`;
    the good cursor alone is answered."""
    cursor = cursor_of(synthetic, members_of(MAIN))

    refused = synthetic.get(f'{members_of(MAIN)}?{query.format(c=cursor)}')

    _ = assert_problem(refused, '/problems/invalid-request')
    assert synthetic.get(f'{members_of(MAIN)}?cursor={cursor}').status_code == 200


@pytest.mark.parametrize('query', ['limit=10', 'cursor=W10', 'view=full', 'color=blue'])
def test_a_value_set_takes_no_query_parameter(synthetic: TestClient, query: str) -> None:
    """Given any query parameter on a value set, then 400 `invalid-request`; without it the value set is answered."""
    _ = assert_problem(synthetic.get(f'{value_set(MAIN)}?{query}'), '/problems/invalid-request')

    assert synthetic.get(value_set(MAIN)).status_code == 200
