# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of S4, the data elements of the current caDSR export that use an NCIt concept or one below it (#230):
`GET /semantic/usage?concept=` and `GET /semantic/usage/{id}@{v}?concept=`, through the service over small exports
and a small synthetic hierarchy of this module's own.

The hierarchy of 26.09d: `ASKED` is below `ABOVE` and has `LEFT` and `RIGHT` under it; `TWICE` is below both of them,
and `DEEP`, which has no name, below `TWICE`. `ELSEWHERE` stands apart. The second release has the same concepts and no
hierarchy. The codes order as numbers otherwise than as text.

Expected values are literals written by hand; none is computed by the service's code.
"""

import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from urllib.parse import parse_qs
from urllib.parse import quote
from urllib.parse import unquote
from urllib.parse import urlsplit

import pytest

from tests.ncit_support import STATUS_LIST
from tests.ncit_support import build_document
from tests.ncit_support import declaration
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import parent
from tests.service_support import BAD_CURSORS
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import cursor_holding
from tests.service_support import cursor_of
from tests.service_support import parts_of
from tests.service_support import rows_read
from tests.service_support import walk
from tests.service_support import with_query
from tests.store_support import FIXTURE_VERSION
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import load_current
from tests.test_build_cadsr import coded
from tests.test_build_cadsr import pv
from tests.test_service_concept_uses import element
from tests.test_service_permissible_values import activate
from tests.test_service_registry import license_for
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
DRAFT: Final = 'DRAFT NEW'
PAGE: Final = 100

ABOVE: Final = 'C4000'
ASKED: Final = 'C5000'
LEFT: Final = 'C60000'
RIGHT: Final = 'C7000'
TWICE: Final = 'C800'
DEEP: Final = 'C100000'
ELSEWHERE: Final = 'C3000'
ABSENT: Final = 'C999999'
NAMES: Final = {
    ABOVE: 'Above',
    ASKED: 'Broad',
    LEFT: 'Middle left',
    RIGHT: 'Middle right',
    TWICE: 'Twice reached',
    DEEP: None,
    ELSEWHERE: 'Elsewhere',
}
PARENTS: Final = {ASKED: (ABOVE,), LEFT: (ASKED,), RIGHT: (ASKED,), TWICE: (LEFT, RIGHT), DEEP: (TWICE,)}
RELEASE: Final = {
    'terminology': 'ncit',
    'version': FIXTURE_VERSION,
    'date': 'September 28, 2026',
    'license': {
        'spdx': 'CC-BY-4.0',
        'url': 'https://creativecommons.org/licenses/by/4.0/',
        'attribution': f'NCI Thesaurus {FIXTURE_VERSION} (September 28, 2026), National Cancer Institute',
        'statedBy': 'https://evs.nci.nih.gov/ftp1/NCI_Thesaurus/ThesaurusTermsofUse.htm',
    },
}


def build_release(directory: Path, version: str, parents: dict[str, tuple[str, ...]]) -> Path:
    directory.mkdir()
    declarations = declaration('owl:AnnotationProperty', 'P108', 'Preferred_Name') + STATUS_LIST
    concepts = ''.join(
        klass(code, f'<P108>{name}</P108>' if name else '', *map(parent, parents.get(code, ())))
        for code, name in NAMES.items()
    )
    return build_document(directory, document(declarations + concepts, version=version))


def load_releases(database: Database, directory: Path) -> None:
    """26.09d with the hierarchy, current, and `SYNTHETIC_VERSION` without one."""
    other = build_release(directory / 'flat', SYNTHETIC_VERSION, {})
    _ = load_current(database, build_release(directory / 'deep', FIXTURE_VERSION, PARENTS), other)


def holding(row: str, version: str, *values: tuple[str, str, str]) -> str:
    """The data element `row` of `element`, without meanings of its own, with these values in its value domain: each a
    stored value, its value meaning's id and that meaning's concept."""
    held = ''.join(pv(text, meaning, version, **coded(code, NCIT, '0')) for text, meaning, code in values)
    place = '<Representation>\n'
    assert place in row
    return row.replace(place, f'<PermissibleValues>\n{held}</PermissibleValues>\n{place}', 1)


# Written out of order: by concept, role, item and stored value.
MIXED: Final = holding(
    element(
        '500',
        name='mixed',
        workflow='RELEASED',
        registration='Standard',
        object_class=(TWICE, ASKED),
        property_=(RIGHT, ASKED),
        representation=(LEFT,),
    ),
    '1',
    ('bravo', '10000', TWICE),
    ('mike', '8500', DEEP),
    ('zulu', '8000', ASKED),
    ('echo', '9000', TWICE),
    ('alpha', '8000', ASKED),
)
ROWS: Final = (
    MIXED,
    element('100', '10', representation=(ASKED,), workflow=DRAFT),
    element('100', '2', name=None, object_class=(TWICE,)),
    element('100', '2.5', meanings=(DEEP,)),
    element('99', name='first', property_=(ASKED,), workflow=ARCHIVED, registration='Retired'),
    element('101', object_class=(ABOVE,), property_=(ELSEWHERE,)),
    element('102', property_=(LEFT,), origin='UMLS_CUI'),
    element('103', property_=(LEFT,), origin='CTCAE'),
    element('104', property_=(ABSENT,)),
)
EVERY: Final = ['99@1', '100@2', '100@2.5', '100@10', '103@1', '500@1']
EXACT: Final = ['99@1', '100@10', '500@1']


def use(code: str, role: str, item: str, version: str = '1', value: str | None = None) -> dict[str, Any]:
    named = {'code': code} if NAMES[code] is None else {'code': code, 'name': NAMES[code]}
    held = {
        'concept': named,
        'match': 'exact' if code == ASKED else 'narrower',
        'role': role,
        'item': {'id': item, 'version': version},
    }
    return held if value is None else held | {'value': value}


MIXED_USES: Final = [
    use(ASKED, 'object class', '5001'),
    use(ASKED, 'property', '5002'),
    use(ASKED, 'value meaning', '8000', value='alpha'),
    use(ASKED, 'value meaning', '8000', value='zulu'),
    use(TWICE, 'object class', '5001'),
    use(TWICE, 'value meaning', '9000', value='echo'),
    use(TWICE, 'value meaning', '10000', value='bravo'),
    use(RIGHT, 'property', '5002'),
    use(LEFT, 'representation', '5003'),
    use(DEEP, 'value meaning', '8500', value='mike'),
]
FIRST_ENTRY: Final = {
    'id': '99',
    'version': '1',
    'longName': 'first',
    'workflowStatus': ARCHIVED,
    'registrationStatus': 'Retired',
    'valueDomain': {'id': '995', 'version': '1'},
    'usesTotal': 1,
    'uses': [use(ASKED, 'property', '992')],
    'allUses': None,
}
MIXED_ELEMENT: Final = {
    'id': '500',
    'version': '1',
    'longName': 'mixed',
    'workflowStatus': 'RELEASED',
    'registrationStatus': 'Standard',
    'valueDomain': {'id': '5005', 'version': '1'},
}
MIXED_ENTRY: Final = MIXED_ELEMENT | {'usesTotal': 10, 'uses': MIXED_USES, 'allUses': None}

# 202 data elements that use `ASKED` or `LEFT`, three of them versions of one id across the first page's end.
NUMBERS: Final = (*range(98), *range(100, 200))


def paged_code(number: int) -> str:
    return LEFT if number % 4 == 3 else ASKED


def paged_workflow(number: int) -> str | None:
    return {0: ARCHIVED, 1: 'RELEASED', 2: 'RELEASED'}.get(number % 5)


PAGED_ROWS: Final = (
    element('10000', property_=(ASKED,)),
    *(element('2098', version, property_=(ASKED,)) for version in ('10', '2.5', '2')),
    *(
        element(
            str(2000 + number),
            property_=(paged_code(number),),
            workflow=paged_workflow(number),
            registration='Standard' if number % 2 == 0 else None,
        )
        for number in reversed(NUMBERS)
    ),
)
VERSIONS: Final = ['2098@2', '2098@2.5', '2098@10']


def paged_ids(*, descendants: bool, keep: tuple[str | None, ...] | None = None) -> list[str]:
    """The ids of `PAGED_ROWS` in the list's order; `keep` are the workflow statuses asked, None for without one."""

    def kept(number: int) -> bool:
        return (descendants or paged_code(number) == ASKED) and (keep is None or paged_workflow(number) in keep)

    unstated = keep is None or None in keep
    return [
        *(f'{2000 + number}@1' for number in range(98) if kept(number)),
        *(VERSIONS if unstated else []),
        *(f'{2000 + number}@1' for number in range(100, 200) if kept(number)),
        *(['10000@1'] if unstated else []),
    ]


# One data element with 250 uses, written out of order: 120 of `ASKED`, then 100 of `LEFT`, then 30 of `DEEP`, whose
# meanings' ids rise with the stored value. The meaning 80098 stands for the four values at the first page's end.
LONG_COUNT: Final = 250


def long_value(number: int) -> tuple[str, str, str]:
    code = ASKED if number < 120 else LEFT if number < 220 else DEEP
    meaning = 80098 if 98 <= number <= 101 else 80000 + number
    return f'v{number:03}', str(meaning), code


def long_use(number: int) -> dict[str, Any]:
    text, meaning, code = long_value(number)
    return use(code, 'value meaning', meaning, value=text)


LONG_USES: Final = [long_use(number) for number in range(LONG_COUNT)]
LONG_ROWS: Final = (
    holding(element('7000', name='long'), '1', *(long_value((n * 7) % LONG_COUNT) for n in range(LONG_COUNT))),
    holding(element('7001'), '1', *((f'w{n:03}', str(90000 + n), ASKED) for n in range(150))),
    holding(element('7002'), '1', *((f'x{n:02}', str(70000 + n), ASKED) for n in range(11))),
)


def usage(code: str = ASKED, query: str = '') -> str:
    return f'/semantic/usage?concept={code}' + (f'&{query}' if query else '')


def within(ref: str, code: str = ASKED, query: str = '') -> str:
    return f'/semantic/usage/{ref}?concept={code}' + (f'&{query}' if query else '')


BELOW: Final = 'includeDescendants=true'


def given(name: str, *values: str) -> str:
    return '&'.join(f'{name}={quote(value)}' for value in values)


def workflow(*values: str) -> str:
    return given('workflowStatus', *values)


def registration(*values: str) -> str:
    return given('registrationStatus', *values)


def refs(entries: list[dict[str, Any]]) -> list[str]:
    return [f'{each["id"]}@{each["version"]}' for each in entries]


def listed(client: TestClient, url: str) -> list[str]:
    body = answered(client, url)
    assert body['total'] == len(body['dataElements'])
    return refs(body['dataElements'])


def served(database: Database, directory: Path, *rows: str) -> Iterator[TestClient]:
    load_releases(database, directory)
    load_export(database, directory / 'export', *rows)
    with running_service() as running:
        yield running


@pytest.fixture
def client(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the small export."""
    del reader
    yield from served(database, tmp_path, *ROWS)


@pytest.fixture
def paged(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the export of 202 data elements."""
    del reader
    yield from served(database, tmp_path, *PAGED_ROWS)


@pytest.fixture
def long(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the export of data elements with many uses."""
    del reader
    yield from served(database, tmp_path, *LONG_ROWS)


# --- exact and narrower ---------------------------------------------------------------------------------------------


def test_each_row_gives_the_data_element_and_every_matched_code_with_its_role_item_and_value(
    client: TestClient,
) -> None:
    body = answered(client, usage(query=BELOW))

    assert refs(body['dataElements']) == EVERY
    assert body['total'] == 6
    assert body['dataElements'][0] == FIRST_ENTRY
    assert body['dataElements'][-1] == MIXED_ENTRY
    assert body['includeDescendants'] is True
    assert body['concept'] == {'code': ASKED, 'check': {'stage': 'active', 'name': 'Broad'}}
    assert not {'roles', 'workflowStatus', 'registrationStatus'} & set(body)
    assert (body['next'], body['nextCursor']) == (None, None)


@pytest.mark.parametrize('query', ['', 'includeDescendants=false'], ids=['left out', 'false'])
def test_uses_of_narrower_concepts_are_given_only_where_they_are_asked_for(client: TestClient, query: str) -> None:
    body = answered(client, usage(query=query))

    assert (refs(body['dataElements']), body['total'], body['includeDescendants']) == (EXACT, 3, False)
    assert body['dataElements'][-1] == MIXED_ELEMENT | {'usesTotal': 4, 'uses': MIXED_USES[:4], 'allUses': None}


def test_a_concept_below_the_one_asked_by_two_paths_counts_its_uses_once(client: TestClient) -> None:
    """`TWICE` is below `ASKED` through `LEFT` and through `RIGHT`."""
    body = answered(client, usage(query=BELOW))
    uses = answered(client, within('100@2', query=BELOW))

    assert (uses['total'], uses['uses']) == (1, [use(TWICE, 'object class', '1001', '2')])
    assert body['dataElements'][1]['usesTotal'] == 1
    assert body['dataElements'][-1]['usesTotal'] == 10


def test_a_narrow_concept_asked_for_is_exact_and_the_concepts_above_it_are_left_out(client: TestClient) -> None:
    body = answered(client, usage(TWICE, BELOW))

    assert refs(body['dataElements']) == ['100@2', '100@2.5', '500@1']
    assert [(each['concept']['code'], each['match']) for each in body['dataElements'][-1]['uses']] == [
        (TWICE, 'exact'),
        (TWICE, 'exact'),
        (TWICE, 'exact'),
        (DEEP, 'narrower'),
    ]


@pytest.mark.parametrize(
    'query',
    ['', workflow(ARCHIVED, 'RELEASED'), workflow('none'), registration('Standard')],
    ids=['all', 'two workflow statuses', 'no workflow status', 'a registration status'],
)
def test_without_narrower_concepts_the_data_elements_are_those_of_the_registry_list(
    paged: TestClient, query: str
) -> None:
    registry = f'/registry/data-elements?concept={ASKED}'
    registry = with_query(registry, query) if query else registry
    total = answered(paged, registry)['total']
    expected = refs(walk(paged, registry, 'dataElements', total))

    found = refs(walk(paged, usage(query=query), 'dataElements', total))

    assert found == expected
    assert total > (PAGE if 'Status' not in query else 30)


# --- the sources ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    'path', [usage(query=BELOW), within('500@1', query=BELOW)], ids=['the list', 'one data element']
)
def test_the_answer_names_the_registry_export_and_the_ncit_release_with_their_licences(
    client: TestClient, path: str
) -> None:
    response = client.get(path)
    body = answered(client, path)

    assert body['state'] == STATE
    assert body['license'] == license_for('2026-07-02')
    assert body['hierarchyOf'] == RELEASE
    location = urlsplit(response.headers['content-location'])
    assert unquote(location.path) == path.partition('?')[0]
    query = parse_qs(location.query)
    assert (query['concept'], query['terminology']) == ([ASKED], [f'ncit@{FIXTURE_VERSION}'])
    assert query['includeDescendants'] == ['true']


def test_the_release_named_says_what_is_narrower(client: TestClient) -> None:
    named = client.get(usage(query=f'{BELOW}&terminology=ncit@{SYNTHETIC_VERSION}'))
    current = client.get(usage(query=f'{BELOW}&terminology=ncit@current'))

    assert named.status_code == 200, named.text
    assert named.json()['hierarchyOf']['version'] == SYNTHETIC_VERSION
    assert refs(named.json()['dataElements']) == EXACT
    assert 'content-location' not in named.headers
    assert refs(current.json()['dataElements']) == EVERY
    assert f'ncit@{FIXTURE_VERSION}' in unquote(current.headers['content-location'])


# --- roles ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('roles', 'ids', 'uses'),
    [
        (('property',), ['99@1', '103@1', '500@1'], [1, 7]),
        (('object class',), ['100@2', '500@1'], [0, 4]),
        (('value meaning', 'representation'), ['100@2.5', '100@10', '500@1'], [2, 3, 5, 6, 8, 9]),
    ],
    ids=['property', 'object class', 'two roles'],
)
def test_the_roles_asked_keep_only_their_uses_and_the_data_elements_that_have_one(
    client: TestClient, roles: tuple[str, ...], ids: list[str], uses: list[int]
) -> None:
    query = f'{BELOW}&{given("roles", *roles)}'

    body = answered(client, usage(query=query))
    mixed = answered(client, within('500@1', query=query))

    assert (refs(body['dataElements']), body['total']) == (ids, len(ids))
    expected = [MIXED_USES[place] for place in uses]
    assert body['dataElements'][-1] == MIXED_ELEMENT | {'usesTotal': len(uses), 'uses': expected, 'allUses': None}
    assert (mixed['uses'], mixed['total']) == (expected, len(uses))
    assert sorted(body['roles']) == sorted(mixed['roles']) == sorted(roles)


@pytest.mark.parametrize('path', [usage(), within('500@1')], ids=['the list', 'one data element'])
@pytest.mark.parametrize(
    ('roles', 'named'),
    [
        (('objectClass',), 'objectClass'),
        (('value domain',), 'value domain'),
        (('Property',), 'Property'),
        (('property', 'qualifier'), 'qualifier'),
        (('property', 'property'), 'property'),
        (('',), 'roles'),
    ],
    ids=['camel case', 'no such role', 'another letter case', 'one good and one unknown', 'twice', 'empty'],
)
def test_a_role_that_does_not_exist_or_is_given_twice_is_refused_and_named(
    client: TestClient, path: str, roles: tuple[str, ...], named: str
) -> None:
    _ = answered(client, with_query(path, given('roles', 'property')))

    body = assert_problem(client.get(with_query(path, given('roles', *roles))), '/problems/invalid-request')

    assert named in body['detail']


# --- statuses -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('query', 'ids'),
    [
        (workflow('RELEASED'), ['500@1']),
        (workflow('none'), ['100@2', '100@2.5', '103@1']),
        (workflow(ARCHIVED, DRAFT), ['99@1', '100@10']),
        (registration('Retired', 'Standard'), ['99@1', '500@1']),
        (registration('none'), ['100@2', '100@2.5', '100@10', '103@1']),
        (f'{workflow("none")}&{registration("Standard")}', []),
    ],
    ids=['released', 'none', 'two workflow', 'two registration', 'no registration', 'together'],
)
def test_the_status_filters_keep_the_data_elements_with_one_of_the_values_asked(
    client: TestClient, query: str, ids: list[str]
) -> None:
    body = answered(client, usage(query=f'{BELOW}&{query}'))

    assert (refs(body['dataElements']), body['total']) == (ids, len(ids))
    said = parse_qs(query)
    assert {name: sorted(body[name]) for name in said} == {name: sorted(values) for name, values in said.items()}


@pytest.mark.parametrize(
    ('name', 'values'),
    [
        ('workflowStatus', ['NOT_A_STATUS']),
        ('workflowStatus', ['Standard']),
        ('workflowStatus', ['Released']),
        ('workflowStatus', ['NONE']),
        ('workflowStatus', ['']),
        ('workflowStatus', ['RELEASED', 'NOT_A_STATUS']),
        ('workflowStatus', ['RELEASED', 'RELEASED']),
        ('registrationStatus', ['RELEASED']),
        ('registrationStatus', ['standard']),
        ('registrationStatus', ['Standard', 'NOT_A_STATUS']),
        ('registrationStatus', ['Standard', 'Standard']),
    ],
)
def test_a_status_the_export_does_not_have_or_one_given_twice_is_refused_by_the_filters_name(
    client: TestClient, name: str, values: list[str]
) -> None:
    _ = answered(client, usage(query=given(name, 'none')))

    body = assert_problem(client.get(usage(query=given(name, *values))), '/problems/invalid-request')

    assert body['detail'].startswith(name)


@pytest.mark.parametrize(
    ('query', 'keep'),
    [
        (workflow(ARCHIVED, 'RELEASED'), (ARCHIVED, 'RELEASED')),
        (workflow('none', 'RELEASED'), (None, 'RELEASED')),
    ],
    ids=['two statuses', 'none and one'],
)
def test_the_status_filters_are_in_force_on_later_pages(
    paged: TestClient, query: str, keep: tuple[str | None, ...]
) -> None:
    ids = paged_ids(descendants=True, keep=keep)
    assert len(ids) > PAGE

    found = walk(paged, usage(query=f'{BELOW}&{query}'), 'dataElements', len(ids))

    assert refs(found) == ids


# --- long lists -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize('descendants', [False, True], ids=['exact', 'with narrower'])
def test_a_list_of_more_than_100_data_elements_is_walked_whole_by_id_and_then_version_as_numbers(
    paged: TestClient, descendants: bool
) -> None:
    query = BELOW if descendants else ''
    ids = paged_ids(descendants=descendants)
    assert len(ids) > PAGE

    first = answered(paged, usage(query=query))
    found = walk(paged, usage(query=query), 'dataElements', len(ids))

    assert (len(first['dataElements']), first['total']) == (PAGE, len(ids))
    assert refs(found) == ids


def test_an_entry_shows_the_first_10_uses_with_their_total_and_the_path_of_all_of_them(long: TestClient) -> None:
    body = answered(long, usage(query=BELOW))
    entries = {each['id']: each for each in body['dataElements']}

    assert list(entries) == ['7000', '7001', '7002']
    assert (entries['7000']['usesTotal'], entries['7000']['uses']) == (250, LONG_USES[:10])
    assert (entries['7002']['usesTotal'], len(entries['7002']['uses'])) == (11, 10)
    for public_id, count in (('7000', 250), ('7002', 11)):
        path: str = entries[public_id]['allUses']
        assert unquote(urlsplit(path).path) == f'/semantic/usage/{public_id}@1'
        whole = walk(long, path, 'uses', count)
        assert len(whole) == count
        assert whole[:10] == entries[public_id]['uses']


def test_the_second_address_gives_all_uses_of_one_data_element_in_pages_of_100_in_the_same_order(
    long: TestClient,
) -> None:
    first = answered(long, within('7000@1', query=BELOW))
    found = walk(long, within('7000@1', query=BELOW), 'uses', 250)

    assert (first['total'], len(first['uses'])) == (250, PAGE)
    assert found == LONG_USES
    assert first['dataElement'] == {
        'id': '7000',
        'version': '1',
        'longName': 'long',
        'valueDomain': {'id': '70005', 'version': '1'},
    }
    assert (first['concept']['code'], first['includeDescendants']) == (ASKED, True)


def test_a_value_meaning_that_stands_for_several_stored_values_gives_a_use_for_each(client: TestClient) -> None:
    body = answered(client, within('500@1', query=given('roles', 'value meaning')))

    assert body['total'] == 2
    assert body['uses'] == MIXED_USES[2:4]


def test_a_data_element_without_such_a_use_has_an_empty_list_of_uses(client: TestClient) -> None:
    body = answered(client, within('101@1', query=BELOW))

    assert (body['total'], body['uses'], body['next'], body['nextCursor']) == (0, [], None, None)
    assert body['dataElement']['id'] == '101'


# --- cursors --------------------------------------------------------------------------------------------------------


TWO: Final = f'workflowStatus=RELEASED&workflowStatus={quote(ARCHIVED)}&{BELOW}'


@pytest.mark.parametrize(
    ('issued', 'other'),
    [
        ('', usage(LEFT)),
        ('', usage(TWICE, BELOW)),
        ('', usage(query=BELOW)),
        (BELOW, usage()),
        ('', usage(query=given('roles', 'property'))),
        ('', usage(query=workflow('RELEASED'))),
        ('', usage(query=registration('Standard'))),
        (TWO, usage(query=BELOW)),
        (TWO, usage(query=f'{workflow("RELEASED")}&{BELOW}')),
        ('', usage(query=f'terminology=ncit@{SYNTHETIC_VERSION}')),
        ('', within('2000@1')),
    ],
    ids=[
        'concept',
        'another concept with narrower ones',
        'narrower added',
        'narrower dropped',
        'role',
        'workflow status',
        'registration status',
        'statuses dropped',
        'one status dropped',
        'release',
        'the other address',
    ],
)
def test_a_cursor_continues_only_the_concept_filters_and_release_it_was_issued_for(
    paged: TestClient, issued: str, other: str
) -> None:
    cursor = cursor_of(paged, usage(query=issued))
    _ = answered(paged, with_query(usage(query=issued), f'cursor={cursor}'))

    _ = assert_problem(paged.get(with_query(other, f'cursor={cursor}')), '/problems/invalid-request')


@pytest.mark.parametrize(
    'other',
    [
        within('7001@1'),
        within('7000@1', LEFT),
        within('7000@1', query=BELOW),
        within('7000@1', query=given('roles', 'value meaning')),
        within('7000@1', query=f'terminology=ncit@{SYNTHETIC_VERSION}'),
        usage(),
    ],
    ids=['data element', 'concept', 'narrower added', 'role', 'release', 'the other address'],
)
def test_a_cursor_of_one_data_elements_uses_continues_only_that_list(long: TestClient, other: str) -> None:
    cursor = cursor_of(long, within('7000@1'))
    _ = answered(long, within('7000@1', query=f'cursor={cursor}'))

    _ = assert_problem(long.get(with_query(other, f'cursor={cursor}')), '/problems/invalid-request')


def forged(cursor: str) -> dict[str, str]:
    """Cursors the service did not issue: none it can decode, and `cursor` with each part spoiled, one more or fewer."""
    parts = parts_of(cursor)
    never: dict[str, object] = {}
    spoiled: dict[str, list[object]]
    spoiled = {f'part {place}': [*parts[:place], never, *parts[place + 1 :]] for place in range(len(parts))}
    spoiled |= {'a part less': parts[:-1], 'a part more': [*parts, 'x']}
    return dict(BAD_CURSORS) | {name: cursor_holding(held) for name, held in spoiled.items()}


def test_a_forged_cursor_is_refused_by_the_list(paged: TestClient) -> None:
    first = answered(paged, usage())
    cursor = first['nextCursor']
    held = json.dumps(parts_of(cursor), separators=(',', ':'))
    reached = first['dataElements'][-1]['id']
    assert reached in held
    cursors = forged(cursor)
    for name, row in (('a row that is not listed', '999999'), ('the last row', '10000')):
        cursors[name] = cursor_holding(json.loads(held.replace(reached, row)))

    for name, each in cursors.items():
        response = paged.get(usage(query=f'cursor={each}'))

        assert response.status_code == 400, name
        _ = assert_problem(response, '/problems/invalid-request')


def test_a_forged_cursor_is_refused_by_the_list_of_one_data_element(long: TestClient) -> None:
    cursor = cursor_of(long, within('7000@1'))

    for name, each in forged(cursor).items():
        response = long.get(within('7000@1', query=f'cursor={each}'))

        assert response.status_code == 400, name
        _ = assert_problem(response, '/problems/invalid-request')


@pytest.mark.parametrize('address', [usage(), within('7000@1')], ids=['the list', 'one data element'])
def test_a_cursor_does_not_continue_in_a_later_export(
    database: Database, reader: Reader, tmp_path: Path, address: str
) -> None:
    del reader
    load_releases(database, tmp_path)
    load_export(database, tmp_path / 'export', *LONG_ROWS, *PAGED_ROWS)
    with running_service() as client:
        cursor = cursor_of(client, address)
        load_export(database, tmp_path / 'later', *LONG_ROWS, *PAGED_ROWS, day='2026-07-03')
        fresh = answered(client, address)
        refused = client.get(with_query(address, f'cursor={cursor}'))

    assert fresh['state'] == {'registry': 'cadsr', 'version': '2026-07-03'}
    _ = assert_problem(refused, '/problems/invalid-request')


def test_a_walk_of_the_list_stays_on_the_release_it_began_with(paged: TestClient, database: Database) -> None:
    ids = paged_ids(descendants=True)
    first = answered(paged, usage(query=BELOW))
    activate(database, SYNTHETIC_VERSION)

    following = answered(paged, first['next'])
    fresh = answered(paged, usage(query=BELOW))

    assert following['hierarchyOf']['version'] == FIXTURE_VERSION
    assert following['total'] == len(ids)
    assert refs(following['dataElements']) == ids[PAGE : 2 * PAGE]
    assert (fresh['hierarchyOf']['version'], fresh['total']) == (SYNTHETIC_VERSION, len(paged_ids(descendants=False)))


def test_a_walk_of_one_data_elements_uses_stays_on_the_release_it_began_with(
    long: TestClient, database: Database
) -> None:
    first = answered(long, within('7000@1', query=BELOW))
    activate(database, SYNTHETIC_VERSION)

    following = answered(long, first['next'])

    assert following['hierarchyOf']['version'] == FIXTURE_VERSION
    assert (following['total'], following['uses']) == (250, LONG_USES[PAGE : 2 * PAGE])


# --- problems -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    'path',
    [
        '/semantic/usage',
        '/semantic/usage/500@1',
        *(usage(code) for code in ('', 'c5000', 'C0', '5000', 'C5000::2', 'C123456789012')),
        *(usage(query=f'includeDescendants={value}') for value in ('', 'yes', 'TRUE', 'true&includeDescendants=true')),
        usage(query='role=property'),
        usage(query='primary=true'),
        usage(query='cursor='),
        within('500@1', query=workflow('RELEASED')),
        within('500@1', query=registration('Standard')),
        within('500@1', query='includeDescendants=yes'),
        within('007@1'),
        within('500@latest'),
    ],
)
def test_what_is_no_code_switch_id_or_parameter_is_an_invalid_request(client: TestClient, path: str) -> None:
    _ = answered(client, usage(query=BELOW))
    _ = answered(client, within('500@1', query=BELOW))

    _ = assert_problem(client.get(path), '/problems/invalid-request')


@pytest.mark.parametrize('address', [usage(ABSENT), within('104@1', ABSENT)], ids=['the list', 'one data element'])
def test_a_concept_the_release_lacks_is_unknown_also_where_a_data_element_uses_its_code(
    client: TestClient, address: str
) -> None:
    held = answered(client, f'/registry/data-elements?concept={ABSENT}')

    _ = assert_problem(client.get(address), '/problems/unknown-concept')

    assert refs(held['dataElements']) == ['104@1']


@pytest.mark.parametrize('ref', ['999999@1', '100@3', '100@2.0'], ids=['no such id', 'no such version', 'text'])
def test_a_data_element_the_export_lacks_is_an_unknown_registry_item(client: TestClient, ref: str) -> None:
    _ = assert_problem(client.get(within(ref)), '/problems/unknown-registry-item')


@pytest.mark.parametrize('address', [usage(), within('500@1')], ids=['the list', 'one data element'])
def test_a_release_that_is_not_loaded_is_an_unknown_state(client: TestClient, address: str) -> None:
    _ = assert_problem(client.get(with_query(address, 'terminology=ncit@25.01a')), '/problems/unknown-state')


@pytest.mark.parametrize('address', [usage(), within('500@1')], ids=['the list', 'one data element'])
def test_with_no_ncit_release_current_the_state_is_unknown(
    database: Database, reader: Reader, tmp_path: Path, address: str
) -> None:
    del reader
    load_export(database, tmp_path / 'export', *ROWS)

    with running_service() as running:
        held = answered(running, f'/registry/data-elements?concept={ASKED}')
        response = running.get(address)

    assert refs(held['dataElements']) == EXACT
    _ = assert_problem(response, '/problems/unknown-state')


@pytest.mark.parametrize('address', [usage(), within('500@1')], ids=['the list', 'one data element'])
def test_with_no_export_current_the_state_is_unknown(
    database: Database, reader: Reader, tmp_path: Path, address: str
) -> None:
    del reader
    load_releases(database, tmp_path)
    load_export(database, tmp_path / 'export', *ROWS, activate=False)

    with running_service() as running:
        response = running.get(address)

    _ = assert_problem(response, '/problems/unknown-state')


# --- cost -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize('query', ['', BELOW], ids=['exact', 'with narrower'])
def test_the_rows_read_for_a_page_do_not_grow_with_the_data_elements_that_use_the_code(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, query: str
) -> None:
    """Given two codes, used by N and by 4N data elements, when a first and a second page of each are asked, then as
    many rows come from the database for the one as for the other (D26)."""
    del reader
    load_releases(database, tmp_path)
    few, many = 210, 840
    used = [(5000, few, LEFT), (6000, many, RIGHT)]
    rows = [element(str(start + number), property_=(code,)) for start, count, code in used for number in range(count)]
    load_export(database, tmp_path / 'export', *rows)
    counts: dict[str, list[list[int]]] = {}
    with running_service() as client, monkeypatch.context() as patch:
        _ = answered(client, usage(LEFT, query))  # what the first request alone reads
        handed = rows_read(patch)
        for _, count, code in used:
            handed.clear()
            first = answered(client, usage(code, query))
            pages = [handed.copy()]
            handed.clear()
            second = answered(client, first['next'])
            counts[code] = [*pages, handed.copy()]
            assert (first['total'], len(first['dataElements']), len(second['dataElements'])) == (count, 100, 100)

    assert counts[LEFT] == counts[RIGHT]


def test_the_rows_read_for_a_page_do_not_grow_with_the_uses_in_one_data_element(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given two data elements with N and with 4N uses of a code, when the list's entry and a first and a second page
    of the uses are asked, then as many rows come from the database for the one as for the other (D26)."""
    del reader
    load_releases(database, tmp_path)
    used = [('8000', 210, LEFT), ('8001', 840, RIGHT)]
    rows = [
        holding(element(public_id), '1', *((f'v{n:03}', f'{public_id}{n:04}', code) for n in range(count)))
        for public_id, count, code in used
    ]
    load_export(database, tmp_path / 'export', *rows)
    counts: dict[str, list[list[int]]] = {}
    with running_service() as client, monkeypatch.context() as patch:
        _ = answered(client, usage(LEFT))
        _ = answered(client, within('8000@1', LEFT))
        handed = rows_read(patch)
        for public_id, count, code in used:
            pages: list[list[int]] = []
            handed.clear()
            entry = answered(client, usage(code))['dataElements'][0]
            pages.append(handed.copy())
            handed.clear()
            first = answered(client, within(f'{public_id}@1', code))
            pages.append(handed.copy())
            handed.clear()
            second = answered(client, first['next'])
            counts[code] = [*pages, handed.copy()]
            assert (entry['usesTotal'], len(entry['uses'])) == (count, 10)
            assert (len(first['uses']), len(second['uses'])) == (PAGE, PAGE)

    assert counts[LEFT] == counts[RIGHT]
