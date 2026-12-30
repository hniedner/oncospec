# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of B2, a data element of the current caDSR export by id and version, and its versions (#161, #166):
`GET /registry/data-elements/{id}@{v}` and `GET /registry/data-elements/{id}/versions`, through the service over the
loaded fixture export of 1 July 2026 and over small exports of this module's own.

The rules all registry routes share are in test_service_registry_rules.py.

Expected values are read from the fixture's XML by the mapping below, which fails on an element it does not name, or
are literals written from those files; none is computed by the service's code.
"""

from contextlib import contextmanager
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

from defusedxml import ElementTree
from fastapi.testclient import TestClient
import pytest

from oncospec import cadsr
from oncospec import store
from oncospec.service import create_app
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import load_registry_state
from tests.store_support import CADSR_FIXTURE
from tests.test_build_cadsr import bare_row
from tests.test_build_cadsr import member
from tests.test_build_cadsr import part
from tests.test_build_cadsr import write_zip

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


# --- addresses and queries -----------------------------------------------------------------------------------------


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
