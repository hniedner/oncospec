# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of B6, the data elements of the current caDSR export that use an NCIt concept (#205, #233):
`GET /registry/data-elements?concept=&terminology=&role=&workflowStatus=&registrationStatus=&primary=&cursor=`,
through the service over small exports of this module's own and the synthetic releases of
test_service_permissible_values.py. The rules all registry routes share are in test_service_registry_rules.py.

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
    """The concept details of a part. A code written `*C1` is marked the primary concept, `-C1` is marked not to be,
    and a bare one has no mark."""
    marks = {'*': {'PRIMARY_FLAG_IND': 'Yes'}, '-': {'PRIMARY_FLAG_IND': 'No'}}
    held = ''.join(
        '<ConceptDetails_ITEM>\n'
        + elements(
            {'PREFERRED_NAME': code.lstrip('*-'), 'ORIGIN': origin, 'EVS_SOURCE': 'NCI_CONCEPT_CODE'}
            | marks.get(code[:1], {})
        )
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


DRAFT: Final = 'DRAFT NEW'
TRIAL: Final = 'APPRVD FOR TRIAL USE'

# Written out of order; ids order as numbers (99 < 100 < 1000), versions as decimals (2 < 2.5 < 10).
ROWS: Final = (
    element('1000', name='thousand', property_=(USED,), workflow=ARCHIVED),
    element('100', '10', representation=(f'-{USED}',), workflow=DRAFT, registration='Standard'),
    element('100', '2', name=None, meanings=(USED, USED)),
    element(
        '100',
        '2.5',
        meanings=(USED,),
        object_class=(f'*{USED}', f'-{PAGED}'),
        workflow='RELEASED',
        registration='Standard',
    ),
    element('99', property_=(f'*{USED}',), name='first', workflow=ARCHIVED, registration='Retired'),
    element('101', object_class=(USED,), origin='NCI Metathesaurus'),
    element('102', object_class=(PAGED,), workflow=TRIAL, registration='Qualified'),
    element('103', property_=(MERGED,), meanings=(MERGED,), meant_origin=''),
    element('104', property_=(ABSENT,)),
    element('105', meanings=(USED,), origin=''),
    element('106', object_class=(USED,), property_=(USED,), origin='UMLS_CUI', workflow=ARCHIVED),
    element('107', property_=(f'{USED}::5', ONLY_OTHER), origin='UMLS_CUI'),
    element('108', property_=(f'{USED}::5',)),
    *(
        element(
            str(2000 + number),
            property_=(f'{"-" if number % 5 == 4 else "*"}{PAGED}',),
            workflow={0: ARCHIVED, 1: 'RELEASED', 2: 'RELEASED'}.get(number % 5),
        )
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
    'primaryRoles': ['property'],
}
SECOND: Final = {'id': '100', 'version': '2', 'roles': ['value meaning'], 'primaryRoles': []}
THIRD: Final = {
    'id': '100',
    'version': '2.5',
    'longName': 'element',
    'workflowStatus': 'RELEASED',
    'registrationStatus': 'Standard',
    'roles': ['object class', 'value meaning'],
    'primaryRoles': ['object class'],
}
FOURTH: Final = {
    'id': '100',
    'version': '10',
    'longName': 'element',
    'workflowStatus': DRAFT,
    'registrationStatus': 'Standard',
    'roles': ['representation'],
    'primaryRoles': [],
}
FIFTH: Final = {
    'id': '1000',
    'version': '1',
    'longName': 'thousand',
    'workflowStatus': ARCHIVED,
    'roles': ['property'],
    'primaryRoles': [],
}
EVERY: Final = [FIRST, SECOND, THIRD, FOURTH, FIFTH]
WORKFLOW_COUNTS: Final = [(DRAFT, 1), ('RELEASED', 1), (ARCHIVED, 2), ('none', 1)]


def uses(code: str, query: str = '') -> str:
    return f'/registry/data-elements?concept={code}' + (f'&{query}' if query else '')


def given(name: str, *values: str) -> str:
    """The query of a filter given once for each value."""
    return '&'.join(f'{name}={quote(value)}' for value in values)


def workflow(*values: str) -> str:
    return given('workflowStatus', *values)


def registration(*values: str) -> str:
    return given('registrationStatus', *values)


def listed(body: dict[str, Any]) -> list[str]:
    return [f'{each["id"]}@{each["version"]}' for each in body['dataElements']]


def counted(body: dict[str, Any]) -> list[tuple[str, int]]:
    return [(entry['value'], entry['count']) for entry in body['byWorkflowStatus']]


def by_role(object_class: int, property_: int, representation: int, value_meaning: int) -> dict[str, int]:
    return {
        'object class': object_class,
        'property': property_,
        'representation': representation,
        'value meaning': value_meaning,
    }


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
    assert body['total'] == 5
    assert body['byWorkflowStatus'] == [{'value': value, 'count': count} for value, count in WORKFLOW_COUNTS]
    assert 'retiredArchived' not in body
    assert not {'workflowStatus', 'registrationStatus', 'primary'} & set(body)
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
        (uses(USED, workflow('RELEASED')), 1, 3),
        (uses(USED, registration('none')), 2, 3),
        (uses(USED, 'primary=true'), 2, 3),
        (uses(ONLY_OTHER), 0, 1),
        (uses(MERGED), 1, 0),
        (uses(UNUSED), 0, 0),
    ],
    ids=[
        'all',
        'a role',
        'a workflow status',
        'a registration status',
        'primary',
        'only under another label',
        'counted and also not',
        'unused',
    ],
)
def test_the_data_elements_that_name_the_code_only_in_lines_that_do_not_count_are_numbered(
    client: TestClient, path: str, total: int, otherwise: int
) -> None:
    """Given data elements that name a code without a label or with another one, then the answer numbers them,
    whatever the filters ask; one that also names it as NCIt's is listed and not numbered, and a compound code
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
    ('role', 'entries', 'statuses'),
    [
        ('object class', [THIRD], [('RELEASED', 1)]),
        ('property', [FIRST, FIFTH], [(ARCHIVED, 2)]),
        ('representation', [FOURTH], [(DRAFT, 1)]),
        ('value meaning', [SECOND, THIRD], [('RELEASED', 1), ('none', 1)]),
    ],
)
def test_a_role_narrows_the_list_and_the_counts_by_workflow_status_and_not_the_counts_by_role(
    client: TestClient, role: str, entries: list[dict[str, Any]], statuses: list[tuple[str, int]]
) -> None:
    body = answered(client, uses(USED, f'role={quote(role)}'))

    assert body['dataElements'] == entries
    assert (body['role'], body['total'], counted(body)) == (role, len(entries), statuses)
    assert body['byRole'] == by_role(1, 2, 1, 2)


def test_released_only_gives_no_drafts_and_the_unfiltered_list_stays_whole(client: TestClient) -> None:
    released = answered(client, uses(USED, workflow('RELEASED')))
    unfiltered = answered(client, uses(USED))

    assert released['dataElements'] == [THIRD]
    assert (released['total'], released['byRole']) == (1, by_role(1, 0, 0, 1))
    assert counted(released) == WORKFLOW_COUNTS
    assert unfiltered['dataElements'] == EVERY


@pytest.mark.parametrize(
    ('query', 'ids', 'roles', 'statuses'),
    [
        (workflow(DRAFT), ['100@10'], by_role(0, 0, 1, 0), WORKFLOW_COUNTS),
        (workflow(ARCHIVED), ['99@1', '1000@1'], by_role(0, 2, 0, 0), WORKFLOW_COUNTS),
        (workflow('none'), ['100@2'], by_role(0, 0, 0, 1), WORKFLOW_COUNTS),
        (workflow('none', DRAFT), ['100@2', '100@10'], by_role(0, 0, 1, 1), WORKFLOW_COUNTS),
        (registration('Standard'), ['100@2.5', '100@10'], by_role(1, 0, 1, 1), [(DRAFT, 1), ('RELEASED', 1)]),
        (registration('none'), ['100@2', '1000@1'], by_role(0, 1, 0, 1), [(ARCHIVED, 1), ('none', 1)]),
        (
            registration('Retired', 'none'),
            ['99@1', '100@2', '1000@1'],
            by_role(0, 2, 0, 1),
            [(ARCHIVED, 2), ('none', 1)],
        ),
        (
            f'{workflow("RELEASED", DRAFT)}&{registration("Standard")}',
            ['100@2.5', '100@10'],
            by_role(1, 0, 1, 1),
            [(DRAFT, 1), ('RELEASED', 1)],
        ),
        (f'{workflow(DRAFT)}&{registration("Retired")}', [], by_role(0, 0, 0, 0), [(ARCHIVED, 1)]),
        ('primary=true', ['99@1', '100@2.5'], by_role(1, 1, 0, 0), [('RELEASED', 1), (ARCHIVED, 1)]),
        (f'primary=true&{workflow(ARCHIVED)}', ['99@1'], by_role(0, 1, 0, 0), [('RELEASED', 1), (ARCHIVED, 1)]),
        (f'primary=true&{registration("Standard")}', ['100@2.5'], by_role(1, 0, 0, 0), [('RELEASED', 1)]),
        (f'role=property&{workflow("none")}', [], by_role(0, 0, 0, 1), [(ARCHIVED, 2)]),
    ],
    ids=[
        'drafts',
        'archived',
        'no workflow status',
        'none or a draft',
        'a registration status',
        'no registration status',
        'one of two registration statuses',
        'both kinds of status',
        'statuses no data element has together',
        'primary',
        'primary and a workflow status',
        'primary and a registration status',
        'a role and a workflow status',
    ],
)
def test_the_filters_narrow_the_list_and_each_count_leaves_out_its_own_filter(
    client: TestClient, query: str, ids: list[str], roles: dict[str, int], statuses: list[tuple[str, int]]
) -> None:
    """`total` counts with every filter; `byWorkflowStatus` without `workflowStatus`; `byRole` without `role`."""
    body = answered(client, uses(USED, query))

    assert (listed(body), body['total']) == (ids, len(ids))
    assert body['byRole'] == roles
    assert counted(body) == statuses


@pytest.mark.parametrize(
    ('path', 'name', 'holding'),
    [
        (
            '/registry/workflow-statuses',
            'workflowStatus',
            {TRIAL: [], DRAFT: ['100@10'], 'RELEASED': ['100@2.5'], ARCHIVED: ['99@1', '1000@1']},
        ),
        (
            '/registry/registration-statuses',
            'registrationStatus',
            {'Qualified': [], 'Retired': ['99@1'], 'Standard': ['100@2.5', '100@10']},
        ),
    ],
)
def test_each_value_of_a_published_status_list_works_in_its_filter(
    client: TestClient, path: str, name: str, holding: dict[str, list[str]]
) -> None:
    """A value that no data element of the concept carries gives an empty list, not a refusal."""
    published = [entry['value'] for entry in answered(client, path)[f'{name}es']]

    assert published == list(holding)
    assert {value: listed(answered(client, uses(USED, given(name, value)))) for value in published} == holding


@pytest.mark.parametrize(
    ('name', 'values'),
    [
        ('workflowStatus', ['NOT_A_STATUS']),
        ('workflowStatus', ['Standard']),
        ('workflowStatus', ['Released']),
        ('workflowStatus', ['RELEASED ']),
        ('workflowStatus', ['NONE']),
        ('workflowStatus', ['']),
        ('workflowStatus', ['RELEASED', 'NOT_A_STATUS']),
        ('registrationStatus', ['NOT_A_STATUS']),
        ('registrationStatus', ['RELEASED']),
        ('registrationStatus', ['standard']),
        ('registrationStatus', ['']),
        ('registrationStatus', ['Standard', 'NOT_A_STATUS']),
    ],
    ids=[
        'unknown workflow status',
        'a registration status as workflow status',
        'workflow status in another letter case',
        'workflow status with a blank',
        'none in capitals',
        'empty workflow status',
        'one good and one unknown workflow status',
        'unknown registration status',
        'a workflow status as registration status',
        'registration status in another letter case',
        'empty registration status',
        'one good and one unknown registration status',
    ],
)
def test_an_invalid_status_is_refused_by_name_and_never_gives_an_unfiltered_list(
    client: TestClient, name: str, values: list[str]
) -> None:
    _ = answered(client, uses(USED, given(name, 'none')))  # the filter itself is taken

    body = assert_problem(client.get(uses(USED, given(name, *values))), '/problems/invalid-request')

    assert body['detail'].startswith(name)
    assert 'dataElements' not in body
    every = (TRIAL, DRAFT, ARCHIVED) if name == 'workflowStatus' else ('Qualified', 'Retired', 'Standard')
    assert not all(value in body['detail'] for value in every)


@pytest.mark.parametrize(('name', 'value'), [('workflowStatus', 'RELEASED'), ('registrationStatus', 'Standard')])
def test_a_status_given_twice_is_refused(client: TestClient, name: str, value: str) -> None:
    _ = answered(client, uses(USED, given(name, value)))

    _ = assert_problem(client.get(uses(USED, given(name, value, value))), '/problems/invalid-request')


@pytest.mark.parametrize('name', ['workflowStatus', 'registrationStatus'])
def test_a_status_filter_takes_50_values_and_not_51(
    database: Database, reader: Reader, tmp_path: Path, name: str
) -> None:
    del reader
    values = [f'S{number:02}' for number in range(51)]
    rows = [
        element(str(100 + place), property_=(USED,), workflow=value, registration=value)
        for place, value in enumerate(values)
    ]
    load_export(database, tmp_path / 'export', *rows)

    with running_service() as running:
        taken = answered(running, uses(USED, given(name, *values[:50])))
        refused = running.get(uses(USED, given(name, *values)))

    assert taken['total'] == 50
    _ = assert_problem(refused, '/problems/invalid-request')


def test_the_filters_asked_are_said_in_the_answer_sorted_and_their_order_changes_nothing(client: TestClient) -> None:
    one = f'{workflow("none", "RELEASED")}&{registration("none", "Standard")}&primary=true&role=object%20class'
    other = f'role=object%20class&primary=true&{registration("Standard", "none")}&{workflow("RELEASED", "none")}'

    body = answered(client, uses(USED, one))

    assert (body['workflowStatus'], body['registrationStatus']) == (['RELEASED', 'none'], ['Standard', 'none'])
    assert (body['role'], body['primary'], listed(body)) == ('object class', True, ['100@2.5'])
    assert answered(client, uses(USED, other)) == body


@pytest.mark.parametrize(
    ('query', 'ids', 'roles'),
    [
        ('', ['101@1', '102@1', '104@1', '105@1'], by_role(2, 2, 1, 1)),
        ('primary=true', ['101@1', '102@1'], by_role(1, 1, 1, 0)),
        ('primary=true&role=object%20class', ['101@1'], by_role(1, 1, 1, 0)),
        ('primary=true&role=property', ['102@1'], by_role(1, 1, 1, 0)),
        ('primary=true&role=representation', ['102@1'], by_role(1, 1, 1, 0)),
    ],
    ids=['unfiltered', 'primary in any role', 'object class', 'property', 'representation'],
)
def test_primary_keeps_the_data_elements_the_export_marks_the_concept_as_primary_of_and_in_the_role_asked(  # noqa: PLR0913, PLR0917 (fixtures and table)
    database: Database, reader: Reader, tmp_path: Path, query: str, ids: list[str], roles: dict[str, int]
) -> None:
    """101 marks it primary as object class and not as property; 102 as property and representation, labelled CTCAE;
    104 marks it only in a line not labelled as NCIt's; 105 marks another concept of the part."""
    del reader
    rows = (
        element('101', object_class=(f'*{USED}',), property_=(f'-{USED}',)),
        element('102', property_=(f'*{USED}',), representation=(f'*{USED}',), origin='CTCAE'),
        element('104', object_class=(f'*{USED}',), meanings=(USED,), origin='UMLS_CUI', meant_origin=NCIT),
        element('105', object_class=(f'-{USED}', f'*{PAGED}')),
    )
    load_export(database, tmp_path / 'export', *rows)
    marked: dict[str, tuple[list[str], list[str]]] = {
        '101@1': (['object class', 'property'], ['object class']),
        '102@1': (['property', 'representation'], ['property', 'representation']),
        '104@1': (['value meaning'], []),
        '105@1': (['object class'], []),
    }

    with running_service() as running:
        body = answered(running, uses(USED, query))

    assert (listed(body), body['total']) == (ids, len(ids))
    assert [(each['roles'], each['primaryRoles']) for each in body['dataElements']] == [marked[each] for each in ids]
    assert body['byRole'] == roles


def test_primary_in_the_role_value_meaning_is_refused_because_the_export_marks_none(client: TestClient) -> None:
    _ = answered(client, uses(USED, 'primary=true'))

    response = client.get(uses(USED, 'primary=true&role=value%20meaning'))

    body = assert_problem(response, '/problems/invalid-request')
    assert 'value meaning' in body['detail']
    assert 'mark' in body['detail']


@pytest.mark.parametrize('query', ['primary=false', 'primary=', 'primary=yes', 'primary=true&primary=true'])
def test_primary_takes_true_once_and_nothing_else(client: TestClient, query: str) -> None:
    _ = answered(client, uses(USED, 'primary=true'))

    _ = assert_problem(client.get(uses(USED, query)), '/problems/invalid-request')


@pytest.mark.parametrize(
    ('query', 'ids'),
    [
        ('', ['100@2.5', '102@1', *(f'{2000 + n}@1' for n in range(250))]),
        (workflow(ARCHIVED, 'RELEASED'), ['100@2.5', *(f'{2000 + n}@1' for n in range(250) if n % 5 < 3)]),
        ('role=property&primary=true', [f'{2000 + n}@1' for n in range(250) if n % 5 != 4]),
    ],
    ids=['all', 'two statuses', 'a role and primary'],
)
def test_the_list_comes_in_pages_of_100_that_keep_the_filters(client: TestClient, query: str, ids: list[str]) -> None:
    first = answered(client, uses(PAGED, query))
    found = walk(client, uses(PAGED, query), 'dataElements', len(ids))

    assert (len(first['dataElements']), first['total']) == (100, len(ids))
    assert [f'{each["id"]}@{each["version"]}' for each in found] == ids


def test_the_counts_by_workflow_status_are_of_every_page(client: TestClient) -> None:
    first = answered(client, uses(PAGED))
    second = answered(client, first['next'])

    expected = [(TRIAL, 1), ('RELEASED', 101), (ARCHIVED, 50), ('none', 100)]
    assert (counted(first), counted(second)) == (expected, expected)


def test_the_links_carry_the_filters_in_one_order_with_their_values_sorted(client: TestClient) -> None:
    query = f'primary=true&{registration("none", "Standard")}&{workflow(ARCHIVED, "RELEASED")}&role=property'

    response = client.get(uses(PAGED, query))

    body = response.json()
    pinned = uses(
        PAGED,
        f'terminology=ncit@{FIXTURE_VERSION}&role=property&workflowStatus=RELEASED&workflowStatus=RETIRED%20ARCHIVED'
        + '&registrationStatus=Standard&registrationStatus=none&primary=true',
    )
    assert body['total'] == 150
    assert body['next'] == f'{pinned}&cursor={quote(body["nextCursor"], safe="@")}'
    assert response.headers['content-location'] == pinned


def test_a_walk_stays_on_the_release_it_began_with(client: TestClient, database: Database) -> None:
    first = answered(client, uses(PAGED))
    activate(database, SYNTHETIC_VERSION)

    following = answered(client, first['next'])

    assert following['checkedAgainst']['version'] == FIXTURE_VERSION


TWO: Final = f'workflowStatus=RELEASED&workflowStatus={quote(ARCHIVED)}'


@pytest.mark.parametrize(
    ('issued', 'other'),
    [
        ('', uses(USED)),
        ('', uses(PAGED, 'role=property')),
        ('', uses(PAGED, workflow('RELEASED'))),
        ('', uses(PAGED, f'terminology=ncit@{SYNTHETIC_VERSION}')),
        (TWO, uses(PAGED)),
        (TWO, uses(PAGED, workflow('RELEASED'))),
        (TWO, uses(PAGED, f'{TWO}&registrationStatus=none')),
        (TWO, uses(PAGED, f'{TWO}&primary=true')),
    ],
    ids=[
        'concept',
        'role',
        'a filter added',
        'release',
        'the filters dropped',
        'one status dropped',
        'a registration status added',
        'primary added',
    ],
)
def test_a_cursor_continues_only_the_list_it_was_issued_for(client: TestClient, issued: str, other: str) -> None:
    cursor = cursor_of(client, uses(PAGED, issued))

    joined = '&' if '?' in other else '?'
    _ = assert_problem(client.get(f'{other}{joined}cursor={cursor}'), '/problems/invalid-request')


def test_a_refusal_says_which_parameters_may_be_repeated(client: TestClient) -> None:
    body = assert_problem(client.get(uses(USED, 'retired=exclude')), '/problems/invalid-request')

    assert 'each at most once but registrationStatus, workflowStatus' in body['detail']


def test_a_cursor_continues_the_list_whatever_the_order_of_the_values(client: TestClient) -> None:
    first = answered(client, uses(PAGED, TWO))

    turned = answered(client, uses(PAGED, f'{workflow(ARCHIVED, "RELEASED")}&cursor={first["nextCursor"]}'))

    assert turned == answered(client, first['next'])


@pytest.mark.parametrize(
    ('place', 'held'),
    [(0, 'maps'), (1, '2026-01-01'), (3, 'ncit'), (-1, '999999@1'), (-1, '2249@1'), (-1, 7)],
    ids=['another list', 'another export', 'no release', 'a row that is not listed', 'the last row', 'not a text'],
)
def test_a_forged_cursor_is_refused(client: TestClient, place: int, held: object) -> None:
    parts = parts_of(cursor_of(client, uses(PAGED)))
    parts[place] = held

    body = assert_problem(client.get(uses(PAGED, f'cursor={cursor_holding(parts)}')), '/problems/invalid-request')

    assert body['state'] == STATE


def test_a_release_named_is_the_one_checked_and_the_current_one_is_said_to_be_chosen(client: TestClient) -> None:
    named = client.get(uses(USED, f'terminology=ncit@{SYNTHETIC_VERSION}'))
    chosen = client.get(uses(USED, workflow('RELEASED')))

    assert named.json()['checkedAgainst']['version'] == SYNTHETIC_VERSION
    assert named.json()['concept']['check']['stage'] == 'retired'
    assert 'content-location' not in named.headers
    assert chosen.headers['content-location'] == uses(
        USED, f'terminology=ncit@{FIXTURE_VERSION}&workflowStatus=RELEASED'
    )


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

    assert (body['total'], body['byWorkflowStatus'], body['byRole'], body['dataElements']) == (0, [], NONE, [])


def test_with_no_release_current_the_list_is_served_unchecked(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    del reader
    load_export(database, tmp_path / 'export', *ROWS)

    with running_service() as running:
        response = running.get(uses(USED))
        walked = walk(running, uses(PAGED), 'dataElements', 252)

    body = response.json()
    assert len(walked) == 252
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
        uses(USED, 'retired=exclude'),
    ],
)
def test_what_is_no_code_role_or_parameter_is_refused(client: TestClient, path: str) -> None:
    _ = assert_problem(client.get(path), '/problems/invalid-request')


@pytest.mark.parametrize('query', ['', 'workflowStatus=none&registrationStatus=none'], ids=['all', 'filtered'])
def test_the_rows_read_for_a_page_do_not_grow_with_the_data_elements_that_use_the_code(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, query: str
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
        _ = answered(client, uses(USED, query))  # what the first request alone reads
        handed = rows_read(patch)
        for _, count, code in used:
            handed.clear()
            first = answered(client, uses(code, query))
            pages = [handed.copy()]
            handed.clear()
            second = answered(client, first['next'])
            counts[code] = [*pages, handed.copy()]
            assert (first['total'], len(first['dataElements']), len(second['dataElements'])) == (count, 100, 100)

    assert counts[USED] == counts[PAGED]
    assert max(counts[PAGED][0]) == 101
