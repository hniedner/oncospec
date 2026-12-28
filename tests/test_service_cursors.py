# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (the answers are JSON)
"""Which cursors the five paged lists of A4 and A5 take (#85): only the canonical text of a cursor whose key is a row
of the list read, under its own filters and depth, with a row after it; what the check of the key may cost (D26); and
that the longest cursor the contract allows fits its own length.
"""

import base64
import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import NamedTuple

from fastapi.testclient import TestClient
import pytest

from oncospec import queries
from oncospec.service import create_app
from oncospec.service.hierarchy import NOT_ISSUED
from oncospec.service.hierarchy import cursor_text
from tests.hierarchy_support import CHILDREN
from tests.hierarchy_support import MANY
from tests.hierarchy_support import MANY_ANCESTORS
from tests.hierarchy_support import MANY_PARENTS
from tests.hierarchy_support import TOP
from tests.hierarchy_support import TOP_DESCENDANTS
from tests.hierarchy_support import build_hierarchy_state
from tests.hierarchy_support import load_long
from tests.hierarchy_support import long_code
from tests.hierarchy_support import long_hub
from tests.hierarchy_support import long_sink
from tests.relationships_support import CROWD
from tests.relationships_support import CROWD_ROWS
from tests.relationships_support import MEMBERS
from tests.relationships_support import build_relationships_state
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import concept_path
from tests.service_support import contract
from tests.service_support import cursor_holding
from tests.service_support import cursor_of
from tests.service_support import encoded
from tests.service_support import parts_of
from tests.service_support import rows_read
from tests.service_support import with_query
from tests.store_support import FIXTURE_VERSION
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import load_current

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from tests.service_support import Reader
    from tests.store_support import Database

PAGE: Final = 100
LISTS: Final = ('parents', 'children', 'ancestors', 'descendants', 'relationships')


class Listing(NamedTuple):
    """One of the five lists, on a concept whose list is longer than a page."""

    code: str
    version: str
    filters: object
    """The fifth part of its cursors when nothing is filtered: no `maxDepth`, or no `kind` and no `direction`."""
    codes: list[str]
    """The other concept of every row, in the list's order."""
    real: object
    """The key of the fifth row (A4) or the 65th (A5): a row of the list, though no page ends on it."""
    after_real: int
    last: object
    """The key of the list's last row."""


OF: Final = {
    'parents': Listing(MANY, FIXTURE_VERSION, None, MANY_PARENTS, MANY_PARENTS[4], 5, MANY_PARENTS[-1]),
    'children': Listing(TOP, FIXTURE_VERSION, None, CHILDREN, CHILDREN[4], 5, CHILDREN[-1]),
    'ancestors': Listing(
        MANY,
        FIXTURE_VERSION,
        None,
        [code for code, _ in MANY_ANCESTORS],
        [1, MANY_ANCESTORS[4][0]],
        5,
        [MANY_ANCESTORS[-1][1], MANY_ANCESTORS[-1][0]],
    ),
    'descendants': Listing(
        TOP,
        FIXTURE_VERSION,
        None,
        [code for code, _ in TOP_DESCENDANTS],
        [1, TOP_DESCENDANTS[4][0]],
        5,
        [TOP_DESCENDANTS[-1][1], TOP_DESCENDANTS[-1][0]],
    ),
    'relationships': Listing(
        CROWD,
        SYNTHETIC_VERSION,
        [None, None],
        [row[3] for row in CROWD_ROWS],
        ['outgoing', 'association', 'A2', MEMBERS[4], ''],
        65,
        ['incoming', 'association', 'A2', MEMBERS[-1], ''],
    ),
}


def path(name: str, query: str = '') -> str:
    listing = OF[name]
    return f'{concept_path(listing.code, listing.version)}/{name}' + (f'?{query}' if query else '')


def parts(name: str, key: object, filters: object = ...) -> list[object]:
    """The parts of a cursor of the list `name` that holds `key`."""
    listing = OF[name]
    fifth = listing.filters if filters is ... else filters
    return [name, 'ncit', listing.version, listing.code, fifth, key]


def refused(client: TestClient, url: str, cursor: str) -> dict[str, Any]:
    body = assert_problem(client.get(with_query(url, f'cursor={cursor}')), '/problems/invalid-request')
    assert 'cursor' in body['detail']
    return body


@pytest.fixture
def lists(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the synthetic hierarchy (26.09d, current) and the synthetic relationships
    (`SYNTHETIC_VERSION`)."""
    del reader
    _ = load_current(
        database,
        build_hierarchy_state(tmp_path / 'hierarchy'),
        build_relationships_state(tmp_path / 'relationships', version=SYNTHETIC_VERSION),
    )
    with TestClient(create_app(), follow_redirects=False) as running:
        yield running


@pytest.mark.parametrize('name', LISTS)
def test_a_cursor_holding_any_row_of_the_list_is_followed_from_that_row(lists: TestClient, name: str) -> None:
    """Given a cursor that holds the key of a row no page ends on, when it is sent, then the page is the rows after that
    one. For relationships its filters are [null, null], sent without `kind` and `direction`."""
    listing = OF[name]

    body = answered(lists, path(name, f'cursor={cursor_holding(parts(name, listing.real))}'))

    found = [item['concept']['code'] if name == 'relationships' else item['code'] for item in body[name]]
    assert found == listing.codes[listing.after_real : listing.after_real + PAGE]


def _compact(cursor: str) -> str:
    return base64.urlsafe_b64decode(cursor + '=' * (-len(cursor) % 4)).decode()


def _spare_bits(cursor: str) -> str:
    """The same bytes, with a bit the last character does not use set."""
    alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_'
    assert len(cursor) % 4 in {2, 3}, 'this cursor has no unused bit: choose a key of another length'
    changed = cursor[:-1] + alphabet[alphabet.index(cursor[-1]) ^ 1]
    assert _compact(changed) == _compact(cursor)
    return changed


REWRITTEN: Final[dict[str, Callable[[str], str]]] = {
    'a byte order mark before the JSON': lambda cursor: encoded('\ufeff' + _compact(cursor)),
    'a space before the JSON': lambda cursor: encoded(' ' + _compact(cursor)),
    'spaces between the parts': lambda cursor: encoded(json.dumps(json.loads(_compact(cursor)))),
    'a newline after the JSON': lambda cursor: encoded(_compact(cursor) + '\n'),
    'a letter written as an escape': lambda cursor: encoded(_compact(cursor).replace('"ncit"', '"\\u006ecit"')),
}
"""Each says what the cursor says, in other text within the contract's pattern and length."""


@pytest.mark.parametrize('rewrite', REWRITTEN.values(), ids=REWRITTEN.keys())
@pytest.mark.parametrize('name', LISTS)
def test_an_issued_cursor_written_any_other_way_is_refused(
    lists: TestClient, name: str, rewrite: Callable[[str], str]
) -> None:
    """Given the cursor a list issued, when it is sent rewritten so that it decodes to the same parts, then 400
    `invalid-request`; as issued it is followed."""
    cursor = cursor_of(lists, path(name))
    changed = rewrite(cursor)
    assert changed != cursor
    assert json.loads(_compact(changed).lstrip('\ufeff')) == parts_of(cursor)

    _ = refused(lists, path(name), changed)

    assert answered(lists, path(name, f'cursor={cursor}'))[name]


@pytest.mark.parametrize('name', LISTS)
def test_a_cursor_whose_last_character_sets_an_unused_bit_is_refused(lists: TestClient, name: str) -> None:
    """Given a valid cursor, when its last base64 character is changed in bits that encode nothing, then 400
    `invalid-request`; unchanged it is followed."""
    listing = OF[name]
    # A key of a row whose cursor's length leaves unused bits.
    candidates = [cursor_holding(parts(name, listing.real))]
    candidates.append(cursor_of(lists, path(name)))
    cursor = next(found for found in candidates if len(found) % 4)

    _ = refused(lists, path(name), _spare_bits(cursor))

    assert answered(lists, path(name, f'cursor={cursor}'))[name]


class NeverServed(NamedTuple):
    name: str
    key: object
    query: str = ''
    filters: object = ...


def _place(expression: int) -> str:
    return json.dumps({'expression': expression, 'in': 'subClassOf', 'nesting': []}, sort_keys=True)


NEVER_SERVED: Final = {
    'parents, between two real codes': NeverServed('parents', 'C50'),
    'parents, a code that is no parent of it': NeverServed('parents', TOP),
    'parents, past the last': NeverServed('parents', 'C99999'),
    'children, between two real codes': NeverServed('children', 'C500'),
    'children, a code that is no child of it': NeverServed('children', 'C9'),
    'children, past the last': NeverServed('children', 'C99999'),
    'ancestors, between two real codes': NeverServed('ancestors', [1, 'C50']),
    'ancestors, a real code at another depth': NeverServed('ancestors', [2, 'C100']),
    'ancestors, past the last': NeverServed('ancestors', [9, 'C7']),
    'descendants, between two real codes': NeverServed('descendants', [1, 'C50']),
    'descendants, a real code at another depth': NeverServed('descendants', [2, 'C20']),
    'descendants, past the last': NeverServed('descendants', [3, 'C6']),
    'descendants, a row deeper than the maxDepth asked': NeverServed('descendants', [2, MANY], 'maxDepth=1', 1),
    'relationships, between two real codes': NeverServed('relationships', ['outgoing', 'association', 'A2', 'C50', '']),
    'relationships, a row as another type': NeverServed('relationships', ['outgoing', 'role', 'R2', 'C50', _place(0)]),
    'relationships, past the last': NeverServed('relationships', ['incoming', 'association', 'A9', 'C99999', '']),
    'relationships, a row outside the kind asked': NeverServed(
        'relationships', ['outgoing', 'association', 'A2', MEMBERS[4], ''], 'kind=R10', ['R10', None]
    ),
    'relationships, a row outside the direction asked': NeverServed(
        'relationships', ['outgoing', 'association', 'A2', MEMBERS[4], ''], 'direction=incoming', [None, 'incoming']
    ),
}


@pytest.mark.parametrize('case', NEVER_SERVED.values(), ids=NEVER_SERVED.keys())
def test_a_cursor_whose_key_is_no_row_of_the_list_asked_is_refused(lists: TestClient, case: NeverServed) -> None:
    """Given a canonical cursor of the list, its concept, release and filters, whose key is no row of that list under
    those filters and depth, when it is sent, then 400 `invalid-request` saying the cursor is not one this service
    issued, naming the state read; the same request without it is answered."""
    url = path(case.name, case.query)

    body = refused(lists, url, cursor_holding(parts(case.name, case.key, case.filters)))

    listed = answered(lists, url)
    assert listed[case.name]
    assert (body['detail'], body.get('state')) == (NOT_ISSUED, listed['state'])


@pytest.mark.parametrize('rewrite', ['another expression', 'spaced otherwise', 'its fields in another order'])
def test_a_relationships_cursor_whose_roles_place_is_no_rows_is_refused(lists: TestClient, rewrite: str) -> None:
    """Given the cursor of a page that ends on a role, when its place is replaced by one no row has, or written as other
    JSON text (spaced otherwise, its fields in another order), then 400 `invalid-request`; as issued it is followed."""
    second = cursor_of(lists, path('relationships', f'cursor={cursor_of(lists, path("relationships"))}'))
    held = parts_of(second)
    way, kind_type, kind, other, place = held[5]  # pyright: ignore[reportGeneralTypeIssues]
    assert kind_type == 'role'
    changed = json.loads(place)
    if rewrite == 'another expression':
        text = json.dumps(changed | {'expression': changed['expression'] + 1000}, sort_keys=True)
    elif rewrite == 'spaced otherwise':
        text = json.dumps(changed, sort_keys=True, separators=(',  ', ':  '))
    else:
        text = json.dumps(dict(reversed(changed.items())), separators=(',', ':'))
    assert text != place

    _ = refused(lists, path('relationships'), cursor_holding([*held[:5], [way, kind_type, kind, other, text]]))

    assert answered(lists, path('relationships', f'cursor={second}'))['relationships']


@pytest.mark.parametrize('name', LISTS)
def test_a_cursor_with_no_row_after_it_is_refused(lists: TestClient, name: str) -> None:
    """Given a cursor that holds the key of the list's last row, which the service never issues, when it is sent, then
    400 `invalid-request` saying the cursor is not one this service issued, naming the state read, not an empty
    page."""
    body = refused(lists, path(name), cursor_holding(parts(name, OF[name].last)))

    assert (body['detail'], body.get('state')) == (NOT_ISSUED, answered(lists, path(name))['state'])


# --- the cost of checking a key (D26) ---

SLACK: Final = 10
"""Rows a page's read may hand back besides the page itself: the state, its date, the row past the page, the key."""
N: Final = 150
SIZES: Final = (N, 4 * N)


def _sized_list(name: str, index: int) -> tuple[str, object, object, str]:
    """The concept of the sized list `name`, the key of its fifth row, a key before its first row that is none of its
    rows, and the code of its sixth row."""
    into = name in {'parents', 'ancestors'}
    code = long_sink(index) if into else long_hub(index)
    rows = SIZES[index] if into else 0
    fifth, sixth = long_code(index, rows + 4), long_code(index, rows + 5)
    if name in {'parents', 'children'}:
        return code, fifth, 'C7', sixth
    if name in {'ancestors', 'descendants'}:
        return code, [1, fifth], [1, 'C7'], sixth
    return code, ['incoming', 'association', 'A2', fifth, ''], ['incoming', 'association', 'A2', 'C7', ''], sixth


@pytest.mark.parametrize('index', [0, 1], ids=['N rows', '4N rows'])
@pytest.mark.parametrize('name', LISTS)
def test_checking_a_cursors_key_reads_no_more_than_the_page_however_long_the_list(  # noqa: PLR0913, PLR0917
    database: Database,
    reader: Reader,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    index: int,
) -> None:
    """Given a list of N or 4N rows, when a page is read by a cursor that holds a row of it, and when a cursor whose key
    is no row is refused, then each request's queries hand the service at most a page and a few rows more (D26: rows
    counted, never time; PostgreSQL's own work is not counted)."""
    del reader
    _ = load_long(database, tmp_path, SIZES)
    code, real, never, sixth = _sized_list(name, index)
    listed = f'{concept_path(code)}/{name}'
    filters = [None, None] if name == 'relationships' else None
    held = [name, 'ncit', FIXTURE_VERSION, code, filters]

    with TestClient(create_app(), follow_redirects=False) as client:
        handed = rows_read(monkeypatch)
        page = answered(client, f'{listed}?cursor={cursor_holding([*held, real])}')[name]
        followed = sum(handed)
        handed.clear()
        _ = refused(client, listed, cursor_holding([*held, never]))
        unserved = sum(handed)

    assert (len(page), page[0]['concept']['code'] if name == 'relationships' else page[0]['code']) == (PAGE, sixth)
    assert 0 < followed <= PAGE + SLACK, f'{followed} rows read for a page of {PAGE}'
    assert 0 < unserved <= PAGE + SLACK, f'{unserved} rows read to refuse a key'


# --- the longest cursor ---


def _bound(parameter: str) -> int:
    schema = contract()['components']['parameters'][parameter]['schema']
    assert 'maxLength' in schema, f'the contract states no maxLength for {parameter}'
    return schema['maxLength']


def test_the_longest_cursor_the_contracts_bounds_allow_fits_the_contracts_cursor() -> None:
    """Given the longest terminology, version and code the contract allows, the longest `maxDepth` the service takes (20
    digits) and the largest depth a key holds, then that descendants cursor is no longer than the contract's cursor."""
    terminology = 'n' * _bound('terminology')
    version = '9' * _bound('version')
    code = 'C' + '9' * (_bound('code') - 1)
    key = [queries.DEEPEST, code]

    longest = cursor_text(['descendants', terminology, version, code, int('9' * 20), key])

    assert len(longest) <= _bound('cursor'), len(longest)


def _walked(client: TestClient, name: str) -> list[tuple[int, str]]:
    """Every row of the list `name`, page by page, as (depth, code)."""
    rows: list[tuple[int, str]] = []
    url: str | None = path(name)
    while url is not None:
        body = answered(client, url)
        rows += [(item['depth'], item['code']) for item in body[name]]
        url = None if body['nextCursor'] is None else path(name, f'cursor={body["nextCursor"]}')
    return rows


@pytest.mark.parametrize('name', ['ancestors', 'descendants'])
def test_a_cursor_holding_a_real_code_at_a_depth_the_list_holds_it_not_is_refused(lists: TestClient, name: str) -> None:
    """Given a code of the list, forged into a cursor at a depth next to its own, where rows follow that key, then 400
    `invalid-request`: the key is a row only at the depth the list holds it, else the walk would skip or repeat rows."""
    rows = _walked(lists, name)

    def follows(key: tuple[int, str], row: tuple[int, str]) -> bool:
        return (row[0], int(row[1][1:])) > (key[0], int(key[1][1:]))

    forged = next(
        (other, code)
        for depth, code in rows
        for other in (depth - 1, depth + 1)
        if other >= 1 and any(follows((other, code), later) for later in rows)
    )

    _ = refused(lists, path(name), cursor_holding(parts(name, list(forged))))


NAMED: Final = {
    'parents': (f'{concept_path(MANY)}/parents', f'parents of {MANY}'),
    'children': (f'{concept_path(TOP)}/children', f'children of {TOP}'),
    'ancestors': (f'{concept_path(MANY)}/ancestors', f'ancestors of {MANY}'),
    'descendants': (f'{concept_path(TOP)}/descendants', f'descendants of {TOP}'),
    'paths': (f'{concept_path(MANY)}/paths', f'paths of {MANY}'),
    'relationships': (path('relationships'), f'relationships of {CROWD}'),
    'top-concepts': (f'/terminology/ncit@{FIXTURE_VERSION}/top-concepts', 'top-concepts'),
}
"""Each list whose cursor has six parts, and how a detail names it."""


@pytest.mark.parametrize('sent', NAMED)
def test_a_cursor_sent_to_another_list_says_which_list_it_continues(lists: TestClient, sent: str) -> None:
    """Given a cursor as the service issues it for each of the other lists, when it is sent to this one, then 400
    `invalid-request` whose detail names both lists; never that the service did not issue it."""
    # Neither state has a second page of top concepts, so that cursor is written here, in the form of an issued one.
    cursors = {
        issued: cursor_holding(['top-concepts', 'ncit', FIXTURE_VERSION, None, None, TOP])
        if issued == 'top-concepts'
        else cursor_of(lists, url)
        for issued, (url, _) in NAMED.items()
        if issued != sent
    }
    url, asked = NAMED[sent]

    said = {issued: refused(lists, url, cursor)['detail'] for issued, cursor in cursors.items()}

    assert said == {issued: f'the cursor continues the {NAMED[issued][1]}, not the {asked}' for issued in cursors}
