# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of B6, the data elements of the current caDSR export that use an NCIt concept (#205):
`GET /registry/data-elements?concept=&terminology=&role=&retired=&cursor=`, through the service over small exports of
this module's own and the synthetic releases of test_service_permissible_values.py. The rules all registry routes share
are in test_service_registry_rules.py.

Expected values are literals written by hand; none is computed by the service's code.
"""

from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from urllib.parse import quote

import pytest

from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import cursor_holding
from tests.service_support import cursor_of
from tests.service_support import parts_of
from tests.service_support import rows_read
from tests.service_support import walk
from tests.store_support import FIXTURE_VERSION
from tests.store_support import SYNTHETIC_VERSION
from tests.test_build_cadsr import bare_row
from tests.test_build_cadsr import coded
from tests.test_build_cadsr import elements
from tests.test_build_cadsr import part
from tests.test_build_cadsr import pv
from tests.test_service_permissible_values import MERGED_INTO
from tests.test_service_permissible_values import activate
from tests.test_service_permissible_values import load_releases
from tests.test_service_registry import load_export
from tests.test_service_registry import running_service

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from fastapi.testclient import TestClient

    from tests.service_support import Reader
    from tests.store_support import Database

NCIT: Final = 'NCI Thesaurus'
STATE: Final = {'registry': 'cadsr', 'version': '2026-07-02'}
ARCHIVED: Final = 'RETIRED ARCHIVED'
USED: Final = 'C900001'
"""Active in the current release, retired in the synthetic one."""
PAGED: Final = 'C900007'
MERGED: Final = 'C900002'
ABSENT: Final = 'C900009'
UNUSED: Final = 'C900005'
ONLY_OTHER: Final = 'C900006'
"""Named by one data element, under another label."""
NONE: Final = {'object class': 0, 'property': 0, 'representation': 0, 'value meaning': 0}


def details(codes: tuple[str, ...], origin: str = NCIT) -> str:
    held = ''.join(
        '<ConceptDetails_ITEM>\n'
        + elements({'PREFERRED_NAME': code, 'ORIGIN': origin, 'EVS_SOURCE': 'NCI_CONCEPT_CODE'})
        + '</ConceptDetails_ITEM>\n'
        for code in codes
    )
    return f'<ConceptDetails>\n{held}</ConceptDetails>\n' if codes else ''


def element(  # noqa: PLR0913 (one argument for each thing a row may state)
    public_id: str,
    version: str = '1',
    *,
    name: str | None = 'element',
    workflow: str | None = None,
    registration: str | None = None,
    object_class: tuple[str, ...] = (),
    property_: tuple[str, ...] = (),
    representation: tuple[str, ...] = (),
    meanings: tuple[str, ...] = (),
    origin: str = NCIT,
    meant_origin: str | None = None,
) -> str:
    """A data element whose parts are its own (their ids begin with its id) and hold the codes given."""
    stated = {'LONGNAME': name, 'WORKFLOWSTATUS': workflow, 'REGISTRATIONSTATUS': registration}
    fields = elements({tag: text for tag, text in stated.items() if text is not None})
    held = part('ObjectClass', f'{public_id}1', 'oc', details(object_class, origin), version) + part(
        'Property', f'{public_id}2', 'property', details(property_, origin), version
    )
    values = ''.join(
        pv(
            f'value {place}',
            f'{public_id}{place + 5}',
            version,
            **coded(code, origin if meant_origin is None else meant_origin, '0'),
        )
        for place, code in enumerate(meanings)
    )
    domain = (f'<PermissibleValues>\n{values}</PermissibleValues>\n' if values else '') + part(
        'Representation', f'{public_id}3', 'representation', details(representation, origin), version
    )
    return bare_row(
        fields
        + part('DATAELEMENTCONCEPT', f'{public_id}4', 'concept', held, version)
        + part('VALUEDOMAIN', f'{public_id}5', 'domain', domain, version),
        public_id=public_id,
        version=version,
    )


# Written out of order; ids order as numbers (99 < 100 < 1000), versions as decimals (2 < 2.5 < 10).
ROWS: Final = (
    element('1000', name='thousand', property_=(USED,), workflow=ARCHIVED),
    element('100', '10', representation=(USED,)),
    element('100', '2', name=None, meanings=(USED, USED)),
    element(
        '100',
        '2.5',
        meanings=(USED,),
        object_class=(USED, PAGED),
        workflow='RELEASED',
        registration='Standard',
    ),
    element('99', property_=(USED,), name='first', workflow=ARCHIVED, registration='Retired'),
    element('101', object_class=(USED,), origin='NCI Metathesaurus'),
    element('102', object_class=(PAGED,)),
    element('103', property_=(MERGED,), meanings=(MERGED,), meant_origin=''),
    element('104', property_=(ABSENT,)),
    element('105', meanings=(USED,), origin=''),
    element('106', object_class=(USED,), property_=(USED,), origin='UMLS_CUI', workflow=ARCHIVED),
    element('107', property_=(f'{USED}::5', ONLY_OTHER), origin='UMLS_CUI'),
    element('108', property_=(f'{USED}::5',)),
    *(
        element(str(2000 + number), property_=(PAGED,), workflow=ARCHIVED if number % 5 == 0 else None)
        for number in range(250)
    ),
)
FIRST: Final = {
    'id': '99',
    'version': '1',
    'longName': 'first',
    'workflowStatus': ARCHIVED,
    'registrationStatus': 'Retired',
    'roles': ['property'],
}
SECOND: Final = {'id': '100', 'version': '2', 'roles': ['value meaning']}
THIRD: Final = {
    'id': '100',
    'version': '2.5',
    'longName': 'element',
    'workflowStatus': 'RELEASED',
    'registrationStatus': 'Standard',
    'roles': ['object class', 'value meaning'],
}
FOURTH: Final = {'id': '100', 'version': '10', 'longName': 'element', 'roles': ['representation']}
FIFTH: Final = {'id': '1000', 'version': '1', 'longName': 'thousand', 'workflowStatus': ARCHIVED, 'roles': ['property']}
EVERY: Final = [FIRST, SECOND, THIRD, FOURTH, FIFTH]


def uses(code: str, query: str = '') -> str:
    return f'/registry/data-elements?concept={code}' + (f'&{query}' if query else '')


@pytest.fixture
def client(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over this module's export, current, and the two releases, 26.09d current."""
    del reader
    load_releases(database, tmp_path)
    load_export(database, tmp_path / 'export', *ROWS)
    with running_service() as running:
        yield running


def test_every_data_element_that_uses_the_code_is_listed_in_order_with_its_roles(client: TestClient) -> None:
    body = answered(client, uses(USED))

    assert body['dataElements'] == EVERY
    assert (body['total'], body['retiredArchived']) == (5, 2)
    assert body['byRole'] == {'object class': 1, 'property': 2, 'representation': 1, 'value meaning': 2}
    assert (body['next'], body['nextCursor']) == (None, None)
    assert body['state'] == STATE
    assert body['license']['stated'] is False
    assert body['checkedAgainst']['version'] == FIXTURE_VERSION
    assert body['concept'] == {'code': USED, 'check': {'stage': 'active', 'name': 'Alpha'}}
    assert 'role' not in body


@pytest.mark.parametrize(
    ('path', 'total', 'otherwise'),
    [
        (uses(USED), 5, 3),
        (uses(USED, 'role=representation'), 1, 3),
        (uses(USED, 'retired=exclude'), 3, 3),
        (uses(ONLY_OTHER), 0, 1),
        (uses(MERGED), 1, 0),
        (uses(UNUSED), 0, 0),
    ],
    ids=['all', 'a role', 'without the retired', 'only under another label', 'counted and also not', 'unused'],
)
def test_the_data_elements_that_name_the_code_only_in_lines_that_do_not_count_are_numbered(
    client: TestClient, path: str, total: int, otherwise: int
) -> None:
    """Given data elements that name a code without a label or with another one, then the answer numbers them,
    whatever `role` and `retired` ask; one that also names it as NCIt's is listed and not numbered, and a compound code
    is not the code."""
    body = answered(client, path)

    assert (body['total'], body['otherwiseLabelled']) == (total, otherwise)


def test_a_concept_labelled_ctcae_is_used_like_one_labelled_nci_thesaurus(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    del reader
    load_releases(database, tmp_path)
    rows = (element('101', object_class=(USED,), origin='CTCAE'), element('102', meanings=(USED,), origin='CTCAE'))
    load_export(database, tmp_path / 'export', *rows)

    with running_service() as running:
        body = answered(running, uses(USED))

    assert [(each['id'], each['roles']) for each in body['dataElements']] == [
        ('101', ['object class']),
        ('102', ['value meaning']),
    ]
    assert (body['total'], body['otherwiseLabelled']) == (2, 0)


@pytest.mark.parametrize(
    ('role', 'entries', 'archived'),
    [
        ('object class', [THIRD], 0),
        ('property', [FIRST, FIFTH], 2),
        ('representation', [FOURTH], 0),
        ('value meaning', [SECOND, THIRD], 0),
    ],
)
def test_a_role_narrows_the_list_and_not_the_counts_by_role(
    client: TestClient, role: str, entries: list[dict[str, Any]], archived: int
) -> None:
    body = answered(client, uses(USED, f'role={quote(role)}'))

    assert body['dataElements'] == entries
    assert (body['role'], body['total'], body['retiredArchived']) == (role, len(entries), archived)
    assert body['byRole'] == {'object class': 1, 'property': 2, 'representation': 1, 'value meaning': 2}


def test_the_retired_and_archived_are_left_out_only_where_asked(client: TestClient) -> None:
    body = answered(client, uses(USED, 'retired=exclude'))

    assert body['dataElements'] == [SECOND, THIRD, FOURTH]
    assert (body['total'], body['retiredArchived']) == (3, 0)
    assert body['byRole'] == {'object class': 1, 'property': 0, 'representation': 1, 'value meaning': 2}


@pytest.mark.parametrize(
    ('query', 'numbers', 'archived'),
    [
        ('', range(250), 50),
        ('role=property&retired=exclude', [number for number in range(250) if number % 5], 0),
    ],
    ids=['all', 'narrowed'],
)
def test_the_list_comes_in_pages_of_100_that_keep_the_filters(
    client: TestClient, query: str, numbers: list[int], archived: int
) -> None:
    others = [] if query else ['100', '102']  # the elements below 2000 that use the code in some role
    expected = [*others, *(str(2000 + number) for number in numbers)]

    first = answered(client, uses(PAGED, query))
    found = walk(client, uses(PAGED, query), 'dataElements', len(expected))

    assert len(first['dataElements']) == 100
    assert first['retiredArchived'] == archived
    assert [each['id'] for each in found] == expected


def test_a_walk_stays_on_the_release_it_began_with(client: TestClient, database: Database) -> None:
    first = answered(client, uses(PAGED))
    activate(database, SYNTHETIC_VERSION)

    following = answered(client, first['next'])

    assert following['checkedAgainst']['version'] == FIXTURE_VERSION


@pytest.mark.parametrize(
    'other',
    [
        uses(USED),
        uses(PAGED, 'role=property'),
        uses(PAGED, 'retired=exclude'),
        uses(PAGED, f'terminology=ncit@{SYNTHETIC_VERSION}'),
    ],
    ids=['concept', 'role', 'retired', 'release'],
)
def test_a_cursor_continues_only_the_list_it_was_issued_for(client: TestClient, other: str) -> None:
    cursor = cursor_of(client, uses(PAGED))

    _ = assert_problem(client.get(f'{other}&cursor={cursor}'), '/problems/invalid-request')


@pytest.mark.parametrize(
    ('place', 'held'),
    [(1, '2026-01-01'), (6, '999999@1'), (6, '2249@1'), (6, 7)],
    ids=['another export', 'a row that is not listed', 'the last row', 'not a text'],
)
def test_a_forged_cursor_is_refused(client: TestClient, place: int, held: object) -> None:
    parts = parts_of(cursor_of(client, uses(PAGED)))
    parts[place] = held

    _ = assert_problem(client.get(uses(PAGED, f'cursor={cursor_holding(parts)}')), '/problems/invalid-request')


def test_a_release_named_is_the_one_checked_and_the_current_one_is_said_to_be_chosen(client: TestClient) -> None:
    named = client.get(uses(USED, f'terminology=ncit@{SYNTHETIC_VERSION}'))
    chosen = client.get(uses(USED, 'retired=exclude'))

    assert named.json()['checkedAgainst']['version'] == SYNTHETIC_VERSION
    assert named.json()['concept']['check']['stage'] == 'retired'
    assert 'content-location' not in named.headers
    assert chosen.headers['content-location'] == uses(USED, f'terminology=ncit@{FIXTURE_VERSION}&retired=exclude')


def test_a_retired_code_says_what_it_was_merged_into(client: TestClient) -> None:
    body = answered(client, uses(MERGED))

    assert body['concept']['check'] == {'stage': 'retired', 'name': 'Merged', 'replacements': MERGED_INTO}
    assert [each['id'] for each in body['dataElements']] == ['103']


def test_a_code_the_release_lacks_is_listed_all_the_same_and_said_to_be_absent(client: TestClient) -> None:
    body = answered(client, uses(ABSENT))

    assert body['concept'] == {'code': ABSENT, 'check': {'stage': 'absent'}}
    assert [each['id'] for each in body['dataElements']] == ['104']


def test_a_code_no_data_element_uses_has_an_empty_list(client: TestClient) -> None:
    body = answered(client, uses(UNUSED))

    assert (body['total'], body['retiredArchived'], body['byRole'], body['dataElements']) == (0, 0, NONE, [])


def test_with_no_release_current_the_list_is_served_unchecked(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    del reader
    load_export(database, tmp_path / 'export', *ROWS)

    with running_service() as running:
        response = running.get(uses(USED))

    body = response.json()
    assert body['dataElements'] == EVERY
    assert body['concept'] == {'code': USED}
    assert body['notChecked']
    assert 'content-location' not in response.headers


@pytest.mark.parametrize(
    'path',
    [
        '/registry/data-elements',
        *(uses(code) for code in ('', 'c900001', 'C0', '900001', 'C45255::24', 'C123456789012', 'neoplasm')),
        *(uses(USED, f'role={role}') for role in ('', 'objectClass', 'property,value%20meaning')),
        uses(USED, 'retired=include'),
    ],
)
def test_what_is_no_code_role_or_switch_is_refused(client: TestClient, path: str) -> None:
    _ = assert_problem(client.get(path), '/problems/invalid-request')


@pytest.mark.parametrize('name', ['workflowStatus', 'registrationStatus', 'primary'])
def test_a_filter_of_the_catalogue_that_is_not_built_is_refused_by_name(client: TestClient, name: str) -> None:
    body = assert_problem(client.get(uses(USED, f'{name}=x')), '/problems/invalid-request')

    assert f'{name} is not built' in body['detail']


def test_the_rows_read_for_a_page_do_not_grow_with_the_data_elements_that_use_the_code(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given two codes, used by N and by 4N data elements, when a first and a second page of each are asked, then as
    many rows come from the database for the one as for the other: D26's "a small request causes huge work"."""
    del reader
    load_releases(database, tmp_path)
    few, many = 210, 840
    used = [(5000, few, USED), (6000, many, PAGED)]
    rows = [element(str(start + number), property_=(code,)) for start, count, code in used for number in range(count)]
    load_export(database, tmp_path / 'export', *rows)
    counts: dict[str, list[list[int]]] = {}
    with running_service() as client, monkeypatch.context() as patch:
        _ = answered(client, uses(USED))  # what the first request alone reads
        handed = rows_read(patch)
        for _, count, code in used:
            handed.clear()
            first = answered(client, uses(code))
            pages = [handed.copy()]
            handed.clear()
            second = answered(client, first['next'])
            counts[code] = [*pages, handed.copy()]
            assert (first['total'], len(first['dataElements']), len(second['dataElements'])) == (count, 100, 100)

    assert counts[USED] == counts[PAGED]
    assert max(counts[PAGED][0]) == 101
