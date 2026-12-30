# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of B2, a data element of the current caDSR export by id and version, and its versions (#161, #166):
`GET /registry/data-elements/{id}@{v}` and `GET /registry/data-elements/{id}/versions`, through the service over the
loaded fixture export of 1 July 2026 and over small exports of this module's own.

Expected values are read from the fixture's XML by the mapping below, which fails on an element it does not name, or
are literals written from those files; none is computed by the service's code.
"""

from contextlib import contextmanager
import hashlib
import os
import re
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

from defusedxml import ElementTree
from fastapi.testclient import TestClient
import pytest

from oncospec import cadsr
from oncospec import service
from oncospec import store
from oncospec.service import create_app
from tests.service_support import administer
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import contract
from tests.service_support import load_fixture_state
from tests.service_support import load_registry_state
from tests.service_support import sql
from tests.service_support import trace_of
from tests.store_support import CADSR_FIXTURE
from tests.store_support import REGISTRY_VERSION
from tests.test_build_cadsr import bare_row
from tests.test_build_cadsr import member
from tests.test_build_cadsr import part
from tests.test_build_cadsr import write_zip
from tests.test_service_problems import BACKSTOP
from tests.test_service_problems import locked_table

if TYPE_CHECKING:
    from collections.abc import Generator
    from collections.abc import Iterator
    from pathlib import Path
    from xml.etree.ElementTree import Element

    import asyncpg

    from tests.service_support import Reader
    from tests.store_support import Database

ELEMENTS: Final = '/registry/data-elements'
ELEMENT: Final = f'{ELEMENTS}/2178126@1'
VERSIONS: Final = f'{ELEMENTS}/2178126/versions'
ROUTES: Final = {'data element': ELEMENT, 'versions': VERSIONS}
STATE: Final = {'registry': 'cadsr', 'version': '2026-07-01'}


def license_for(version: str) -> dict[str, object]:
    return {
        'stated': False,
        'attribution': f'caDSR public export of {version}, National Cancer Institute',
        'lookedAt': 'https://cadsr.nci.nih.gov/ftp/caDSR_Downloads/CDE/XML/',
        'lookedOn': '2026-12-29',
    }


# --- the export's own XML, mapped to the answer --------------------------------------------------------------------

# The export's tag to the answer's field: a name, `outer.inner` for a nested one, or `(field, ITEM or LIST, shape)`
# for an object or a list of them. A tag that is not here fails the walk.
type Shape = dict[str, str | tuple[str, str, Shape]]

ITEM: Final = 'object'
LIST: Final = 'list'
PART: Final[Shape] = {'PublicId': 'id', 'Version': 'version', 'LongName': 'longName'}
# What a data element refers to and does not hold: those elements are the part's own.
OF_THE_PART: Final = frozenset(
    {
        'PreferredName',
        'PreferredDefinition',
        'WorkflowStatus',
        'ContextName',
        'ContextVersion',
        'Origin',
        'ConceptualDomain',
        'ObjectClass',
        'Property',
        'Representation',
        'Datatype',
        'ValueDomainType',
        'DisplayFormat',
        'DecimalPlace',
        'MaximumLength',
        'MinimumLength',
        'MaximumValue',
        'MinimumValue',
        'PermissibleValues',
        'ReferenceTerminology',
        'ReferenceTerminologyDataValueSource',
    }
)
OF_THE_SCHEME: Final = frozenset({'PreferredName', 'ContextName', 'ContextVersion'})
CONTEXT: Final[Shape] = {'ContextName': 'context.name', 'ContextVersion': 'context.version'}
DOCUMENT: Final[Shape] = {
    'Name': 'name',
    'DocumentType': 'type',
    'DocumentText': 'text',
    'Language': 'language',
    'DisplayOrder': 'displayOrder',
    'URL': 'url',
}
CLASSIFICATION: Final[Shape] = {
    'ClassificationScheme': ('scheme', ITEM, {'PublicId': 'id', 'Version': 'version'}),
    'CsiPublicId': 'item.id',
    'CsiVersion': 'item.version',
    'ClassificationSchemeItemName': 'item.name',
    'ClassificationSchemeItemType': 'item.type',
}
ALTERNATE: Final[Shape] = {'AlternateName': 'name', 'AlternateNameType': 'type', 'Language': 'language'} | CONTEXT
COMPONENT: Final[Shape] = {
    'PublicId': 'id',
    'Version': 'version',
    'LongName': 'longName',
    'PreferredName': 'preferredName',
    'PreferredDefinition': 'definition',
    'WorkflowStatus': 'workflowStatus',
    'ContextName': 'context.name',
    'DisplayOrder': 'displayOrder',
}
DERIVATION: Final[Shape] = {
    'DerivationType': 'type',
    'DerivationTypeDescription': 'typeDescription',
    'Methods': 'methods',
    'Rule': 'rule',
    'ConcatenationCharacter': 'concatenationCharacter',
    'ComponentDataElementList': ('components', LIST, COMPONENT),
}
ROW: Final[Shape] = {
    'PUBLICID': 'id',
    'VERSION': 'version',
    'LONGNAME': 'longName',
    'PREFERREDNAME': 'preferredName',
    'PREFERREDDEFINITION': 'definition',
    'WORKFLOWSTATUS': 'workflowStatus',
    'REGISTRATIONSTATUS': 'registrationStatus',
    'CONTEXTNAME': 'context.name',
    'CONTEXTVERSION': 'context.version',
    'DATAELEMENTCONCEPT': ('dataElementConcept', ITEM, PART),
    'VALUEDOMAIN': ('valueDomain', ITEM, PART),
    'RAI': 'registrationAuthorityId',
    'ORIGIN': 'origin',
    'REFERENCEDOCUMENTSLIST': ('referenceDocuments', LIST, DOCUMENT),
    'CLASSIFICATIONSLIST': ('classifications', LIST, CLASSIFICATION),
    'ALTERNATENAMELIST': ('alternateNames', LIST, ALTERNATE),
    'DATAELEMENTDERIVATION': ('derivation', ITEM, DERIVATION),
}
SUMMARY_FIELDS: Final = frozenset(
    {
        'id',
        'version',
        'longName',
        'preferredName',
        'definition',
        'workflowStatus',
        'registrationStatus',
        'context',
        'dataElementConcept',
        'valueDomain',
    }
)


def ignored_in(element: Element, shape: Shape) -> frozenset[str]:
    """The tags of `element` that belong to the item it refers to."""
    if shape is PART:
        return OF_THE_PART
    return OF_THE_SCHEME if element.tag == 'ClassificationScheme' else frozenset[str]()


def put(found: dict[str, Any], target: str, text: str | None) -> None:
    """`text` as written under `target` (`field` or `outer.field`), unless it holds nothing."""
    if text is None or not text.strip():
        return
    outer, _, inner = target.rpartition('.')
    (found.setdefault(outer, {}) if outer else found)[inner] = text


def shaped(element: Element, shape: Shape) -> dict[str, Any]:
    """`element`'s children under the answer's names, text as written; one that holds nothing is left out."""
    found: dict[str, Any] = {}
    for child in element:
        if child.tag in ignored_in(element, shape):
            continue
        assert child.tag in shape, f'the walk has no field for {element.tag}/{child.tag}'
        target = shape[child.tag]
        if isinstance(target, str):
            put(found, target, child.text)
            continue
        name, kind, below = target
        value = [shaped(item, below) for item in child] if kind == LIST else shaped(child, below)
        if value:
            found[name] = value
    return found


def fixture_elements() -> dict[str, dict[str, Any]]:
    """Every data element of the committed fixture as the full view holds it, by `id@version`."""
    rows = [row for path in CADSR_FIXTURE.glob('*.xml') for row in ElementTree.fromstring(path.read_bytes())]
    return {f'{row.findtext("PUBLICID")}@{row.findtext("VERSION")}': shaped(row, ROW) for row in rows}


# --- serving -------------------------------------------------------------------------------------------------------


@contextmanager
def running_service() -> Generator[TestClient]:
    with TestClient(create_app(), follow_redirects=False) as running:
        yield running


def load_export(
    database: Database, directory: Path, *rows: str, day: str = '2026-07-02', activate: bool = True
) -> None:
    """Build an export of `day` that holds `rows`, load it and, unless told not to, make it current."""
    directory.mkdir()
    source = write_zip(directory, {f'cde_xml_{day.replace("-", "")}000000_1.xml': member(*rows)})
    cadsr.build(source, directory / 'state')

    async def load(connection: asyncpg.Connection) -> None:
        await store.load(connection, directory / 'state')
        if activate:
            await store.activate(connection, 'cadsr', day)

    database.run(load)


@pytest.fixture
def registry(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the fixture export, loaded and current; no terminology is loaded."""
    del reader
    _ = load_registry_state(database, tmp_path)
    with running_service() as running:
        yield running


def element_of(client: TestClient, ref: str, query: str = '') -> dict[str, Any]:
    return answered(client, f'{ELEMENTS}/{ref}{query}')['dataElement']


# --- the answers ---------------------------------------------------------------------------------------------------


def test_the_full_view_of_every_data_element_of_the_fixture_holds_each_of_its_leaves_once(
    registry: TestClient,
) -> None:
    """Given the fixture's 36 data elements, when each is read in the full view, then it holds exactly the leaves of
    its XML under the answer's names, in the export's order, as text, and nothing else (no null, no empty value)."""
    expected = fixture_elements()
    assert len(expected) == 36

    assert {ref: element_of(registry, ref, '?view=full') for ref in expected} == expected


def test_the_summary_of_every_data_element_holds_the_summary_fields_alone_and_is_the_default(
    registry: TestClient,
) -> None:
    expected = {
        ref: {name: value for name, value in element.items() if name in SUMMARY_FIELDS}
        for ref, element in fixture_elements().items()
    }

    assert {ref: element_of(registry, ref, '?view=summary') for ref in expected} == expected
    assert {ref: element_of(registry, ref) for ref in expected} == expected


def test_a_summary_answer_holds_the_state_the_licence_statement_and_the_data_element(registry: TestClient) -> None:
    """Literals from the XML of 2178126@1; the names of its concept and value domain are the export's own."""
    assert answered(registry, ELEMENT) == {
        'state': STATE,
        'license': license_for('2026-07-01'),
        'dataElement': {
            'id': '2178126',
            'version': '1',
            'longName': 'Questionnaire Completion Date',
            'preferredName': 'QUEST_COMP_DT',
            'definition': 'the date on which this questionnaire was completed.',
            'workflowStatus': 'RETIRED ARCHIVED',
            'registrationStatus': 'Superceded',
            'context': {'name': 'CTEP', 'version': '2.31'},
            'dataElementConcept': {'id': '2178125', 'version': '1', 'longName': 'Questionnaire Completed'},
            'valueDomain': {'id': '2018550', 'version': '1', 'longName': 'Date'},
        },
    }


def test_the_full_view_names_the_lists_and_their_fields(registry: TestClient) -> None:
    """Literals from the XML of 2178126@1, which has no origin and an empty derivation."""
    element = element_of(registry, '2178126@1', '?view=full')

    assert element['registrationAuthorityId'] == '2.16.840.1.113883.3.26.2'
    assert element['referenceDocuments'] == [
        {
            'name': 'Date this questionnaire is co',
            'type': 'Preferred Question Text',
            'text': 'Date this questionnaire is completed',
            'language': 'ENGLISH',
        }
    ]
    assert element['classifications'][0] == {
        'scheme': {'id': '2183535', 'version': '1'},
        'item': {'id': '2811716', 'version': '1', 'name': 'UC Irvine', 'type': 'GROUP_TYPE'},
    }
    assert [each['item']['id'] for each in element['classifications']] == ['2811716', '2812577', '2812587', '2812625']
    assert element['alternateNames'] == [
        {
            'name': 'QUEST_COMP_DT',
            'type': 'USED_BY',
            'language': 'ENGLISH',
            'context': {'name': 'NCIP', 'version': '1'},
        }
    ]
    assert 'origin' not in element
    assert 'derivation' not in element


def test_the_full_view_holds_a_derivation_with_its_components_inline(registry: TestClient) -> None:
    derivation = element_of(registry, '2262145@1', '?view=full')['derivation']

    assert derivation['type'] == 'COMPOUND'
    assert derivation['typeDescription'] == 'COMPOUND'
    assert derivation['rule'].startswith('When there is the need for a birth name, ')
    assert derivation['components'][0] == {
        'id': '2262142',
        'version': '1',
        'longName': 'Person Name Type',
        'preferredName': 'PRSN_NM_TP',
        'definition': 'A name type that describes a non-current person name.',
        'workflowStatus': 'RELEASED',
        'context': {'name': 'NCIP'},
        'displayOrder': '1',
    }
    assert [each['id'] for each in derivation['components']] == ['2262142', '2222323']
    assert set(derivation) == {'type', 'typeDescription', 'rule', 'components'}


def test_text_is_served_as_written_and_lists_keep_the_exports_order(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given an export with untrimmed text, a number written with zeros, the derivation fields the fixture lacks and
    documents in no sorted order, then each is served as written."""
    del reader
    documents = ''.join(
        f'<REFERENCEDOCUMENTSLIST_ITEM><Name>{name}</Name><DisplayOrder>{order}</DisplayOrder></REFERENCEDOCUMENTSLIST_ITEM>'
        for name, order in (('z', '007'), ('a', '1.50'))
    )
    inner = (
        '<LONGNAME>  two\nlines </LONGNAME><ORIGIN>   </ORIGIN>'
        f'<REFERENCEDOCUMENTSLIST>{documents}</REFERENCEDOCUMENTSLIST>'
        '<DATAELEMENTDERIVATION><Methods> add </Methods><ConcatenationCharacter>;</ConcatenationCharacter>'
        '</DATAELEMENTDERIVATION>'
    )
    load_export(database, tmp_path / 'export', bare_row(inner))

    with running_service() as client:
        element = element_of(client, '9001@1', '?view=full')

    assert element == {
        'id': '9001',
        'version': '1',
        'longName': '  two\nlines ',
        'referenceDocuments': [{'name': 'z', 'displayOrder': '007'}, {'name': 'a', 'displayOrder': '1.50'}],
        'derivation': {'methods': ' add ', 'concatenationCharacter': ';'},
    }


def test_what_the_export_lacks_is_absent_from_both_views(database: Database, reader: Reader, tmp_path: Path) -> None:
    """Given a data element with an id and a version alone, then both views hold those two and no other field."""
    del reader
    load_export(database, tmp_path / 'export', bare_row())

    with running_service() as client:
        views = [element_of(client, '9001@1'), element_of(client, '9001@1', '?view=full')]
        versions = answered(client, f'{ELEMENTS}/9001/versions')['versions']

    assert views == [{'id': '9001', 'version': '1'}] * 2
    assert versions == [{'version': '1'}]


# --- versions ------------------------------------------------------------------------------------------------------


def test_the_versions_of_a_data_element_are_listed_with_their_statuses(registry: TestClient) -> None:
    assert answered(registry, VERSIONS) == {
        'state': STATE,
        'license': license_for('2026-07-01'),
        'id': '2178126',
        'versions': [
            {
                'version': '1',
                'longName': 'Questionnaire Completion Date',
                'workflowStatus': 'RETIRED ARCHIVED',
                'registrationStatus': 'Superceded',
            },
            {
                'version': '2',
                'longName': 'Protocol Questionnaire Complete Date',
                'workflowStatus': 'RELEASED',
                'registrationStatus': 'Qualified',
            },
        ],
    }


def test_versions_ascend_as_the_decimal_numbers_they_are(database: Database, reader: Reader, tmp_path: Path) -> None:
    """Given versions written 10, 2.4, 3.2, 2.31, 3.02, 2 and 2.0, and another id that begins with the same digits, then
    the id's own are listed by their value, of equal ones the shorter text first, and each is read by its text."""
    del reader
    written = ('10', '2.4', '3.2', '2.31', '3.02', '2.0', '2')
    rows = [bare_row(public_id='9001', version=version) for version in written]
    load_export(database, tmp_path / 'export', *rows, bare_row(public_id='90010', version='1'))

    with running_service() as client:
        listed = answered(client, f'{ELEMENTS}/9001/versions')['versions']
        read = element_of(client, '9001@2.4')['version']
        _ = assert_problem(client.get(f'{ELEMENTS}/9001@2.40'), '/problems/unknown-registry-item')

    assert [each['version'] for each in listed] == ['2', '2.0', '2.31', '2.4', '3.02', '3.2', '10']
    assert read == '2.4'


def test_a_part_is_named_as_the_version_of_it_that_the_element_refers_to(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given two elements that refer to two versions of one concept and of one value domain, each version with a long
    name of its own, then each element names the parts as the version it refers to does."""
    del reader
    rows = [
        bare_row(
            part('DATAELEMENTCONCEPT', '71', f'concept {version}', version=version)
            + part('VALUEDOMAIN', '72', f'domain {version}', version=version),
            public_id=f'900{version}',
        )
        for version in ('1', '2')
    ]
    load_export(database, tmp_path / 'export', *rows)

    with running_service() as client:
        elements = {version: element_of(client, f'900{version}@1') for version in ('1', '2')}

    for version, element in elements.items():
        concept = {'id': '71', 'version': version, 'longName': f'concept {version}'}
        domain = {'id': '72', 'version': version, 'longName': f'domain {version}'}
        assert (element['dataElementConcept'], element['valueDomain']) == (concept, domain)


# --- the export that is read ---------------------------------------------------------------------------------------


def test_the_answers_come_from_the_export_that_is_current(database: Database, reader: Reader, tmp_path: Path) -> None:
    """Given the fixture export current and a later one loaded, when the later one is activated, then the running
    service answers from it alone: its state, its attribution, its names, only its versions."""
    del reader
    _ = load_registry_state(database, tmp_path)
    concept = part('DATAELEMENTCONCEPT', '2178125', 'later concept')
    later = bare_row(f'<LONGNAME>later</LONGNAME>{concept}', public_id='2178126', version='3')
    load_export(database, tmp_path / 'later', later, activate=False)

    with running_service() as client:
        before = answered(client, VERSIONS)
        _ = assert_problem(client.get(f'{ELEMENTS}/2178126@3'), '/problems/unknown-registry-item')
        database.run(lambda connection: store.activate(connection, 'cadsr', '2026-07-02'))
        after = answered(client, f'{ELEMENTS}/2178126@3')
        versions = answered(client, VERSIONS)['versions']
        gone = assert_problem(client.get(ELEMENT), '/problems/unknown-registry-item')

    assert before['state'] == STATE
    assert [each['version'] for each in before['versions']] == ['1', '2']
    assert after['state'] == {'registry': 'cadsr', 'version': '2026-07-02'}
    assert after['license'] == license_for('2026-07-02')
    assert after['dataElement']['dataElementConcept']['longName'] == 'later concept'
    assert versions == [{'version': '3', 'longName': 'later'}]
    assert gone['state'] == {'registry': 'cadsr', 'version': '2026-07-02'}


def test_no_tag_of_one_export_validates_a_read_of_another_that_holds_the_same_element(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given two exports that hold the same data element, when the second is made current, then the tags read before it
    are answered in full, by GET and HEAD, on both routes."""
    del reader
    paths = [f'{ELEMENTS}/9001@1', f'{ELEMENTS}/9001/versions']
    load_export(database, tmp_path / 'first', bare_row())
    load_export(database, tmp_path / 'second', bare_row(), day='2026-07-03', activate=False)

    with running_service() as client:
        tags = [client.get(path).headers['etag'] for path in paths]
        database.run(lambda connection: store.activate(connection, 'cadsr', '2026-07-03'))
        after = [
            client.request(method, path, headers={'If-None-Match': tag}).status_code
            for path, tag in zip(paths, tags, strict=True)
            for method in ('GET', 'HEAD')
        ]

    assert after == [200] * 4


# --- addresses and queries -----------------------------------------------------------------------------------------


BAD_IDS: Final = ['0', '02178126', '12345678901', 'abc', '-1', '1.5', 'latest', 'current', '2178126%20']
BAD_VERSIONS: Final = ['latest', 'current', '12345', '1.12345', '1.', '.1', '1.2.3', 'v1', '-1', '1%20']


@pytest.mark.parametrize(
    'path',
    [
        *(f'{ELEMENTS}/{public_id}@1' for public_id in BAD_IDS),
        *(f'{ELEMENTS}/2178126@{version}' for version in BAD_VERSIONS),
        *(f'{ELEMENTS}/{public_id}/versions' for public_id in BAD_IDS),
    ],
)
def test_an_address_outside_the_forms_is_an_invalid_request(registry: TestClient, path: str) -> None:
    _ = assert_problem(registry.get(path), '/problems/invalid-request')


@pytest.mark.parametrize(
    ('path', 'item'),
    [
        (f'{ELEMENTS}/2178126@1.0', '2178126@1.0'),
        (f'{ELEMENTS}/2178126@01', '2178126@01'),
        (f'{ELEMENTS}/2178126@3', '2178126@3'),
        (f'{ELEMENTS}/9999999999@9999.9999', '9999999999@9999.9999'),
        (f'{ELEMENTS}/999/versions', '999'),
        (f'{ELEMENTS}/9999999999/versions', '9999999999'),
    ],
)
def test_an_item_the_export_lacks_is_an_unknown_registry_item_naming_kind_item_and_export(
    registry: TestClient, path: str, item: str
) -> None:
    body = assert_problem(registry.get(path), '/problems/unknown-registry-item')

    assert body['state'] == STATE
    for named in ('data element', item, '2026-07-01'):
        assert named in body['detail']


@pytest.mark.parametrize(
    'query', ['color=blue', 'color=', '=', '&', 'terminology=ncit', 'a=1&a=1'], ids=lambda query: query
)
@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
def test_a_query_parameter_the_route_does_not_take_is_an_invalid_request(
    registry: TestClient, path: str, query: str
) -> None:
    _ = assert_problem(registry.get(f'{path}?{query}'), '/problems/invalid-request')


@pytest.mark.parametrize(
    'path',
    [
        f'{ELEMENT}?view=',
        f'{ELEMENT}?view=brief',
        f'{ELEMENT}?view=full&view=full',
        f'{ELEMENT}?view=full&',
        f'{VERSIONS}?view=summary',
    ],
)
def test_a_view_outside_the_two_repeated_or_on_the_versions_is_an_invalid_request(
    registry: TestClient, path: str
) -> None:
    _ = assert_problem(registry.get(path), '/problems/invalid-request')


# --- no export, another layout, the store away ---------------------------------------------------------------------


@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
@pytest.mark.parametrize('loaded_as', ['nothing', 'a terminology alone', 'an export never activated'])
def test_without_a_current_export_the_routes_are_an_unknown_state(
    database: Database, reader: Reader, tmp_path: Path, loaded_as: str, path: str
) -> None:
    del reader
    if loaded_as == 'a terminology alone':
        _ = load_fixture_state(database, tmp_path)
    elif loaded_as == 'an export never activated':
        _ = load_registry_state(database, tmp_path, activate=False)

    with running_service() as client:
        body = assert_problem(client.get(path), '/problems/unknown-state')

    assert 'state' not in body


@pytest.mark.parametrize('layout', [2, 4], ids=['an earlier layout', "the terminology's layout"])
@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
def test_an_export_in_another_table_layout_is_not_implemented(
    registry: TestClient, database: Database, path: str, layout: int
) -> None:
    sql(database, f'update oncospec.states set layout = {layout}')  # noqa: S608

    body = assert_problem(registry.get(path), '/problems/unreadable-layout')

    assert body['state'] == STATE


@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
def test_a_store_that_goes_away_is_unavailable(
    registry: TestClient, database: Database, reader: Reader, path: str
) -> None:
    _ = answered(registry, path)
    administer(f'alter database "{database.name}" allow_connections false')
    try:
        administer(
            f"select pg_terminate_backend(pid, 5000) from pg_stat_activity where datname = '{database.name}'"  # noqa: S608
            + f" and usename = '{reader.user}'"
        )
        response = registry.get(path)
    finally:
        administer(f'alter database "{database.name}" allow_connections true')

    body = assert_problem(response, '/problems/store-unavailable')
    assert os.environ['PGHOST'] not in body['detail']


@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
def test_a_read_past_the_limit_of_b2_is_unavailable_with_its_state(
    registry: TestClient, database: Database, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    """Given the data elements held locked, B2's limit half a second and every other far past the lock's end, then
    503 naming the current export; once the lock is let go the read is answered."""
    state = database.run(lambda connection: store.resolve(connection, 'cadsr', REGISTRY_VERSION, kind='registry'))
    assert state is not None
    with locked_table(database, f'"{state.schema}".data_elements'), monkeypatch.context() as patch:
        for operation in service.TIME_LIMITS:
            patch.setitem(service.TIME_LIMITS, operation, BACKSTOP * 6)
        patch.setitem(service.TIME_LIMITS, 'B2', 0.5)
        response = registry.get(path)

    body = assert_problem(response, '/problems/store-unavailable')
    assert body['state'] == STATE
    _ = answered(registry, path)


def test_the_limits_list_two_seconds_for_b2(registry: TestClient) -> None:
    limits = answered(registry, '/platform/limits')['limits']

    assert [each for each in limits if each['operation'] == 'B2'] == [{'operation': 'B2', 'timeLimitSeconds': 2.0}]


# --- headers and methods -------------------------------------------------------------------------------------------


@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
def test_a_read_is_tagged_cached_a_minute_and_traced_and_names_no_content_location(
    registry: TestClient, path: str
) -> None:
    trace_id = '4bf92f3577b34da6a3ce929d0e0e4736'

    response = registry.get(path, headers={'traceparent': f'00-{trace_id}-00f067aa0ba902b7-01'})

    assert response.status_code == 200, response.text
    assert re.fullmatch(r'"[0-9a-f]{64}"', response.headers['etag'])
    assert response.headers['etag'] == f'"{hashlib.sha256(response.content).hexdigest()}"'
    assert response.headers['cache-control'] == 'public, max-age=60, must-revalidate'
    assert 'content-location' not in response.headers
    assert trace_of(response)['trace'] == trace_id


@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
def test_a_head_and_a_read_with_the_tag_answer_with_the_headers_of_the_get(registry: TestClient, path: str) -> None:
    answer = registry.get(path)
    assert answer.status_code == 200, answer.text
    condition = {'If-None-Match': answer.headers['etag']}

    head = registry.head(path)
    not_modified = [registry.get(path, headers=condition), registry.head(path, headers=condition)]

    assert head.status_code == 200
    assert [response.status_code for response in not_modified] == [304, 304]
    assert not_modified[0].content == b''
    for response in (head, *not_modified):
        for name in ('etag', 'cache-control'):
            assert response.headers[name] == answer.headers[name]
        _ = trace_of(response)
    assert head.headers['content-type'] == answer.headers['content-type']


@pytest.mark.parametrize(
    ('path', 'status'),
    [
        (ELEMENT, 200),
        (VERSIONS, 200),
        (f'{ELEMENTS}/999@1', 404),
        (f'{ELEMENTS}/999/versions', 404),
        (f'{ELEMENTS}/abc@1', 400),
    ],
)
@pytest.mark.parametrize('origin', [{}, {'Origin': 'https://example.org'}], ids=['no origin', 'an origin'])
def test_no_answer_of_a_registry_route_grants_cross_origin_access(
    registry: TestClient, path: str, status: int, origin: dict[str, str]
) -> None:
    response = registry.get(path, headers=origin)

    assert response.status_code == status, response.text
    if status != 200:
        assert response.json()['type'] != '/problems/unknown-route'
    assert [name for name in response.headers if name.startswith('access-control-')] == []


@pytest.mark.parametrize('method', ['OPTIONS', 'POST', 'PUT', 'DELETE'])
@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
def test_a_method_other_than_get_and_head_is_not_allowed_and_no_preflight_is_granted(
    registry: TestClient, path: str, method: str
) -> None:
    preflight = {'Origin': 'https://example.org', 'Access-Control-Request-Method': 'GET'}

    response = registry.request(method, path, headers=preflight)

    _ = assert_problem(response, '/problems/method-not-allowed')
    assert {'GET', 'HEAD'} <= {name.strip() for name in response.headers['allow'].split(',')}
    assert [name for name in response.headers if name.startswith('access-control-')] == []


@pytest.mark.parametrize(
    ('route', 'operations'),
    [
        ('/registry/data-elements/{id}@{v}', {'get': 'getDataElement', 'head': 'headDataElement'}),
        (
            '/registry/data-elements/{id}/versions',
            {'get': 'listDataElementVersions', 'head': 'headDataElementVersions'},
        ),
    ],
)
def test_the_contract_names_the_operations_of_b2_with_a_key_that_is_switched_off(
    route: str, operations: dict[str, str]
) -> None:
    """Given the contract, then each route's GET and HEAD are B2's under their operation ids, and each takes no key or
    a `registryKey`, an API key in a header: the empty requirement is what switches it off."""
    document = contract()
    assert route in document['paths'], f'the contract has no path {route}'

    for method, operation_id in operations.items():
        operation = document['paths'][route][method]
        assert (operation['operationId'], operation['x-operation']) == (operation_id, 'B2')
        assert operation['security'] == [{}, {'registryKey': []}]
    scheme = document['components']['securitySchemes']['registryKey']
    assert (scheme['type'], scheme['in']) == ('apiKey', 'header')
