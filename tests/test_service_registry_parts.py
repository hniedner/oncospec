# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of B3, the parts of a data element of the current caDSR export and where each is used (#163):
`GET /registry/{kind}/{id}@{v}` and `.../used-by?cursor=` for value domains, data element concepts, object classes,
properties and value meanings, through the service over the fixture export of 1 July 2026 and over small exports of
this module's own. The rules all registry routes share are in test_service_registry_rules.py.

Expected values are read from the fixture's XML by the mapping below, which fails on an element it does not name, or
are literals written by hand; none is computed by the service's code.
"""

from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast
from urllib.parse import quote

from defusedxml import ElementTree
import pytest
import schemathesis

from oncospec import store
from tests.service_support import BAD_CURSORS
from tests.service_support import CONTRACT
from tests.service_support import OUTSIDE_THE_CONTRACTS_FORM
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import contract
from tests.service_support import cursor_holding
from tests.service_support import cursor_of
from tests.service_support import load_registry_state
from tests.service_support import parts_of
from tests.service_support import walk
from tests.store_support import CADSR_FIXTURE
from tests.store_support import FIXTURE_VERSION
from tests.store_support import REGISTRY_VERSION
from tests.store_support import SYNTHETIC_VERSION
from tests.test_build_cadsr import bare_row
from tests.test_build_cadsr import part
from tests.test_build_cadsr import pv
from tests.test_service_permissible_values import ABSENT
from tests.test_service_permissible_values import ACTIVE
from tests.test_service_permissible_values import CHECKED_VALUES
from tests.test_service_permissible_values import MERGED_INTO
from tests.test_service_permissible_values import NCIT
from tests.test_service_permissible_values import NCIT_LICENSE
from tests.test_service_permissible_values import NOT_CHECKED
from tests.test_service_permissible_values import built
from tests.test_service_permissible_values import domain_row
from tests.test_service_permissible_values import expected_checked
from tests.test_service_permissible_values import expected_value
from tests.test_service_permissible_values import load_releases
from tests.test_service_permissible_values import location
from tests.test_service_permissible_values import read_for_two_pages
from tests.test_service_permissible_values import value
from tests.test_service_registry import STATE
from tests.test_service_registry import license_for
from tests.test_service_registry import load_export
from tests.test_service_registry import put
from tests.test_service_registry import running_service

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from collections.abc import Mapping
    from pathlib import Path
    from xml.etree.ElementTree import Element

    from fastapi.testclient import TestClient

    from tests.service_support import Reader
    from tests.store_support import Database

PAGE: Final = 100
# Each kind: its path and the key of its item in an answer.
KINDS: Final = {
    'value-domains': 'valueDomain',
    'data-element-concepts': 'dataElementConcept',
    'object-classes': 'objectClass',
    'properties': 'property',
    'value-meanings': 'valueMeaning',
}
CHECKED_KINDS: Final = ('value-domains', 'object-classes', 'properties', 'value-meanings')
"""The kinds whose items hold concepts, so take `terminology=`."""


def path_of(kind: str, ref: str, query: str = '') -> str:
    return f'/registry/{kind}/{ref}' + (f'?{query}' if query else '')


def uses_path(kind: str, ref: str, query: str = '') -> str:
    return f'/registry/{kind}/{ref}/used-by' + (f'?{query}' if query else '')


# --- the export's own XML, mapped to the answers -------------------------------------------------------------------

type Fields = dict[str, str]
type Nested = dict[str, tuple[str, Callable[[Element], object]]]


def mapped(element: Element, fields: Fields, nested: Nested | None = None) -> dict[str, Any]:
    """`element`'s children under the answer's names, text as written; one that holds nothing is left out, and one
    this mapping does not name fails the walk."""
    found: dict[str, Any] = {}
    for child in element:
        if nested and child.tag in nested:
            name, read = nested[child.tag]
            if (held := read(child)) not in (None, {}, []):
                found[name] = held
            continue
        assert child.tag in fields, f'the walk has no field for {element.tag}/{child.tag}'
        put(found, fields[child.tag], child.text)
    return found


IDS: Final = {'PublicId': 'id', 'Version': 'version', 'LongName': 'longName'}
NAMED: Final = IDS | {
    'PreferredName': 'preferredName',
    'ContextName': 'context.name',
    'ContextVersion': 'context.version',
}
DESCRIBED: Final = NAMED | {
    'PreferredDefinition': 'definition',
    'WorkflowStatus': 'workflowStatus',
    'Origin': 'origin',
}
DOMAIN: Final = DESCRIBED | {
    'ValueDomainType': 'type',
    'Datatype': 'datatype',
    'UnitOfMeasure': 'unitOfMeasure',
    'DisplayFormat': 'displayFormat',
    'MinimumLength': 'minimumLength',
    'MaximumLength': 'maximumLength',
    'DecimalPlace': 'decimalPlace',
    'MinimumValue': 'minimumValue',
    'MaximumValue': 'maximumValue',
    'ReferenceTerminology': 'referenceTerminology',
    'ReferenceTerminologyDataValueSource': 'referenceTerminologyDataValueSource',
}
CONCEPT: Final = {
    'LONG_NAME': 'name',
    'DISPLAY_ORDER': 'order',
    'EVS_SOURCE': 'source',
    'DEFINITION_SOURCE': 'definitionSource',
    'CON_ID': 'conceptId',
}


def _concept_limits(code: str, origin: str, source: str | None) -> list[str]:
    """D4 and D36, on the trimmed code."""
    if ':' in code:
        return ['compound']
    standalone = code.startswith('C') and code[1:].isdigit()
    return ['other-source'] if origin == NCIT and standalone and source != 'NCI_CONCEPT_CODE' else []


def _concept(item: Element, role: str) -> dict[str, Any]:
    special = {'PREFERRED_NAME', 'ORIGIN', 'PRIMARY_FLAG_IND'}
    held: dict[str, Any] = {}
    for each in item:
        if each.tag not in special:
            assert each.tag in CONCEPT, f'the walk has no field for {each.tag} of a concept'
            put(held, CONCEPT[each.tag], each.text)
    code = item.findtext('PREFERRED_NAME') or ''
    written = item.findtext('ORIGIN') or ''
    held |= {'system': written if written.strip() else 'unknown', 'code': code, 'role': role}
    if flag := item.findtext('PRIMARY_FLAG_IND'):
        held['primary'] = {'Yes': True, 'No': False}[flag]
    if limits := _concept_limits(code.strip(), written, item.findtext('EVS_SOURCE')):
        held['limits'] = limits
    return held


def concepts_of(role: str) -> Callable[[Element], list[dict[str, Any]]]:
    """The reading of a `ConceptDetails` list of a part that is `role`, without a release to check against."""
    return lambda details: [_concept(item, role) for item in details]


def value_domain_of(element: Element) -> dict[str, Any]:
    nested: Nested = {
        'ConceptualDomain': ('conceptualDomain', lambda child: mapped(child, NAMED)),
        'Representation': (
            'representation',
            lambda child: mapped(child, NAMED, {'ConceptDetails': ('concepts', concepts_of('representation'))}),
        ),
        'PermissibleValues': ('permissibleValues', len),
    }
    held = mapped(element, DOMAIN, nested)
    return held | {'valueCount': held.pop('permissibleValues', 0)}


def concept_reference(element: Element) -> dict[str, Any]:
    """The id, version and long name by which a data element concept names its object class or property."""
    held: dict[str, Any] = {}
    for tag, name in IDS.items():
        put(held, name, element.findtext(tag))
    return held


def data_element_concept_of(element: Element) -> dict[str, Any]:
    nested: Nested = {
        'ConceptualDomain': ('conceptualDomain', lambda child: mapped(child, NAMED)),
        'ObjectClass': ('objectClass', concept_reference),
        'Property': ('property', concept_reference),
    }
    return mapped(element, DESCRIBED, nested)


def class_or_property_of(role: str) -> Callable[[Element], dict[str, Any]]:
    return lambda element: mapped(element, NAMED, {'ConceptDetails': ('concepts', concepts_of(role))})


def fixture_rows() -> list[Element]:
    return [row for path in sorted(CADSR_FIXTURE.glob('*.xml')) for row in ElementTree.fromstring(path.read_bytes())]


def child(element: Element, path: str) -> Element:
    found = element.find(path)
    assert found is not None, f'{element.tag} holds no {path}'
    return found


def ref_of(element: Element, identifier: str = 'PublicId', version: str = 'Version') -> str:
    return f'{element.findtext(identifier)}@{element.findtext(version)}'


def parts_in(row: Element) -> Iterator[tuple[str, str, Element]]:
    """Each part a data element row holds: its kind, its `id@version` and its element."""
    domain, concept = child(row, 'VALUEDOMAIN'), child(row, 'DATAELEMENTCONCEPT')
    for kind, element in (
        ('value-domains', domain),
        ('data-element-concepts', concept),
        ('object-classes', concept.find('ObjectClass')),
        ('properties', concept.find('Property')),
    ):
        if element is not None and len(element):
            yield kind, ref_of(element), element
    for item in domain.findall('PermissibleValues/PermissibleValues_ITEM'):
        yield 'value-meanings', ref_of(item, 'VMPUBLICID', 'VMVERSION'), item


def fixture_items() -> dict[str, dict[str, dict[str, Any]]]:
    """Every part of the committed fixture as its item route holds it, by kind and `id@version`."""
    read: dict[str, Callable[[Element], dict[str, Any]]] = {
        'value-domains': value_domain_of,
        'data-element-concepts': data_element_concept_of,
        'object-classes': class_or_property_of('object class'),
        'properties': class_or_property_of('property'),
        'value-meanings': lambda item: expected_value(item)['meaning'],
    }
    found: dict[str, dict[str, dict[str, Any]]] = {kind: {} for kind in KINDS}
    for row in fixture_rows():
        for kind, ref, element in parts_in(row):
            found[kind][ref] = read[kind](element)
    return found


def order(ref: str) -> tuple[int, int, int]:
    """Where `id@version` stands in a used-by list: by the id as a number, then by the version's two numbers."""
    public_id, version = ref.split('@')
    before, _, after = version.partition('.')
    return int(public_id), int(before), int(after or 0)


def user_entry(element: Element, *, row: bool = False) -> dict[str, Any]:
    """A used-by entry of a data element's row, or of a data element concept's or value domain's element."""
    tags = (
        ('PUBLICID', 'VERSION', 'LONGNAME', 'WORKFLOWSTATUS', 'REGISTRATIONSTATUS')
        if row
        else ('PublicId', 'Version', 'LongName', 'WorkflowStatus')
    )
    names = ('id', 'version', 'longName', 'workflowStatus', 'registrationStatus')
    held: dict[str, Any] = {}
    for tag, name in zip(tags, names, strict=False):
        put(held, name, element.findtext(tag))
    return held


def fixture_uses() -> dict[str, dict[str, list[dict[str, Any]]]]:
    """Who uses each part of the committed fixture, by kind and `id@version`, each user once and in order."""
    found: dict[str, dict[str, dict[str, dict[str, Any]]]] = {kind: {} for kind in KINDS}
    for row in fixture_rows():
        element = ref_of(row, 'PUBLICID', 'VERSION')
        concept, domain = child(row, 'DATAELEMENTCONCEPT'), child(row, 'VALUEDOMAIN')
        for kind, ref, _ in parts_in(row):
            if kind in {'value-domains', 'data-element-concepts'}:
                user, entry = element, user_entry(row, row=True)
            elif kind == 'value-meanings':
                user, entry = ref_of(domain), user_entry(domain)
            else:
                user, entry = ref_of(concept), user_entry(concept)
            found[kind].setdefault(ref, {})[user] = entry
    return {
        kind: {ref: [users[user] for user in sorted(users, key=order)] for ref, users in refs.items()}
        for kind, refs in found.items()
    }


def head_of(kind: str, item: dict[str, Any]) -> dict[str, Any]:
    """The item as a used-by answer names it."""
    name = 'name' if kind == 'value-meanings' else 'longName'
    return {field: item[field] for field in ('id', 'version', name) if field in item}


def plain[Held](held: Held) -> Held:
    """`held` with every empty `limits` list left out: the requirement does not say which of the two is written."""
    if isinstance(held, list):
        return cast('Held', [plain(each) for each in cast('list[object]', held)])
    if isinstance(held, dict):
        fields = cast('dict[str, object]', held).items()
        return cast('Held', {name: plain(each) for name, each in fields if not (name == 'limits' and each == [])})
    return held


# --- serving --------------------------------------------------------------------------------------------------------


@pytest.fixture
def registry(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the fixture export; no terminology is loaded."""
    del reader
    _ = load_registry_state(database, tmp_path)
    with running_service() as running:
        yield running


def served(client: TestClient, kind: str, ref: str, query: str = '') -> dict[str, Any]:
    return plain(answered(client, path_of(kind, ref, query)))


def expected_answer(kind: str, item: dict[str, Any], version: str = REGISTRY_VERSION) -> dict[str, Any]:
    """An item's answer with no NCIt release current."""
    unchecked = {'notChecked': NOT_CHECKED} if kind in CHECKED_KINDS else {}
    state = {'registry': 'cadsr', 'version': version}
    return {'state': state, 'license': license_for(version), KINDS[kind]: item} | unchecked


# --- the items ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize('kind', KINDS)
def test_every_item_of_the_fixture_is_answered_with_each_of_its_leaves_once(registry: TestClient, kind: str) -> None:
    """Given the fixture export and no NCIt release, when each item of the kind is read, then it holds exactly the
    leaves of its XML under the answer's names, as text, concepts in the export's order, and nothing else (no null, no
    empty value)."""
    expected = fixture_items()[kind]
    assert len(expected) == {'value-meanings': 110, 'value-domains': 31, 'data-element-concepts': 36}.get(kind, 33)

    got = {ref: served(registry, kind, ref) for ref in expected}

    assert got == {ref: expected_answer(kind, item) for ref, item in expected.items()}


def test_a_value_domain_of_the_fixture(registry: TestClient) -> None:
    """Literals from the XML of 2018550@1, which has no permissible value."""
    assert served(registry, 'value-domains', '2018550@1') == {
        'state': STATE,
        'license': license_for(REGISTRY_VERSION),
        'notChecked': NOT_CHECKED,
        'valueDomain': {
            'id': '2018550',
            'version': '1',
            'longName': 'Date',
            'preferredName': 'DT',
            'definition': 'The date on which an observation was made or an event occurred.',
            'workflowStatus': 'RELEASED',
            'context': {'name': 'NCI Standards', 'version': '1'},
            'type': 'Non-enumerated',
            'datatype': 'DATE',
            'displayFormat': 'MM/DD/YYYY',
            'maximumLength': '8',
            'valueCount': 0,
            'conceptualDomain': {
                'id': '2008561',
                'version': '1',
                'longName': 'Occurrences',
                'preferredName': 'OCURS',
                'context': {'name': 'CTEP', 'version': '2.31'},
            },
            'representation': {
                'id': '2233081',
                'version': '1',
                'longName': 'Date',
                'preferredName': 'C25164',
                'context': {'name': 'NCIP', 'version': '1'},
                'concepts': [
                    {
                        'system': NCIT,
                        'code': 'C25164',
                        'role': 'representation',
                        'name': 'Date',
                        'primary': True,
                        'order': '0',
                        'source': 'NCI_CONCEPT_CODE',
                        'definitionSource': 'NCI',
                        'conceptId': '2202880',
                    }
                ],
            },
        },
    }


def test_the_value_count_of_a_value_domain_is_the_number_of_its_permissible_values(registry: TestClient) -> None:
    assert served(registry, 'value-domains', '3292828@1')['valueDomain']['valueCount'] == 47


def test_a_data_element_concept_of_the_fixture(registry: TestClient) -> None:
    """Literals from the XML of 2178125@1, whose origin is empty."""
    assert served(registry, 'data-element-concepts', '2178125@1') == {
        'state': STATE,
        'license': license_for(REGISTRY_VERSION),
        'dataElementConcept': {
            'id': '2178125',
            'version': '1',
            'longName': 'Questionnaire Completed',
            'preferredName': 'QUEST_COMP',
            'definition': 'the completion of a questionnaire.',
            'workflowStatus': 'RETIRED ARCHIVED',
            'context': {'name': 'CTEP', 'version': '2.31'},
            'conceptualDomain': {
                'id': '2008561',
                'version': '1',
                'longName': 'Occurrences',
                'preferredName': 'OCURS',
                'context': {'name': 'CTEP', 'version': '2.31'},
            },
            'objectClass': {'id': '7318107', 'version': '1', 'longName': 'Unspecified Object Class'},
            'property': {'id': '7318108', 'version': '1', 'longName': 'Unspecified Property'},
        },
    }


def _unspecified(role: str, code: str, name: str, order_: str, concept_id: str, **rest: object) -> dict[str, Any]:
    return {
        'system': NCIT,
        'code': code,
        'role': role,
        'name': name,
        'primary': order_ == '0',
        'order': order_,
        'source': 'NCI_CONCEPT_CODE',
        'definitionSource': 'NCI',
        'conceptId': concept_id,
    } | rest


@pytest.mark.parametrize(
    ('kind', 'role', 'item'),
    [
        (
            'object-classes',
            'object class',
            ('7318107', 'Unspecified Object Class', 'C38046:C41106', 'C41106', 'Object Class', '2223438', 'NCICB'),
        ),
        (
            'properties',
            'property',
            ('7318108', 'Unspecified Property', 'C38046:C42605', 'C42605', 'Property', '2231569', 'NCI'),
        ),
    ],
    ids=['an object class', 'a property'],
)
def test_an_object_class_and_a_property_of_the_fixture_hold_their_concepts_in_the_exports_order(
    registry: TestClient, kind: str, role: str, item: tuple[str, ...]
) -> None:
    """Literals from the XML: the export lists the qualifier, order 1, before the primary concept, order 0."""
    public_id, long_name, preferred, code, name, concept_id, source = item

    assert served(registry, kind, f'{public_id}@1')[KINDS[kind]] == {
        'id': public_id,
        'version': '1',
        'longName': long_name,
        'preferredName': preferred,
        'context': {'name': 'NCIP', 'version': '1'},
        'concepts': [
            _unspecified(role, 'C38046', 'Unspecified', '1', '2230154'),
            _unspecified(role, code, name, '0', concept_id, definitionSource=source),
        ],
    }


def test_a_value_meaning_of_the_fixture_is_as_the_permissible_values_hold_it(registry: TestClient) -> None:
    """Literals from the XML of the meaning 4339094@1 of the MedDRA value domain."""
    meaning = served(registry, 'value-meanings', '4339094@1')['valueMeaning']
    listed = plain(answered(registry, path_of('value-domains', '3292828@1') + '/permissible-values')['values'])

    description = meaning.pop('description')
    assert description.startswith('A benign or malignant, primary or metastatic neoplasm that affects the brain')
    assert meaning == {
        'id': '4339094',
        'version': '1',
        'name': 'Nongerminomatous germ cell tumor of the CNS',
        'concepts': [
            {'system': NCIT, 'code': code, 'role': 'value meaning', 'order': order_}
            for code, order_ in (('C3708', '0'), ('C1000093', '1'), ('C9293', '2'))
        ],
    }
    assert listed[29]['meaning'] == meaning | {'description': description}


def test_text_is_served_as_written_and_every_field_of_a_value_domain_has_its_name(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a value domain with every field, those the fixture lacks among them, untrimmed text, numbers written with
    zeros and two values of one meaning, then each is served as written and `valueCount` counts the values."""
    del reader
    fields = {
        'PreferredName': 'VD',
        'PreferredDefinition': '  two\nlines ',
        'WorkflowStatus': 'RELEASED',
        'ContextName': ' CTEP',
        'ContextVersion': '2.31',
        'Origin': 'origin ',
        'ValueDomainType': 'Enumerated',
        'Datatype': 'NUMBER',
        'UnitOfMeasure': 'mg/dL',
        'DisplayFormat': '99.9',
        'MinimumLength': '007',
        'MaximumLength': '12',
        'DecimalPlace': '0',
        'MinimumValue': '-1.50',
        'MaximumValue': '1e3',
        'ReferenceTerminology': 'LOINC',
        'ReferenceTerminologyDataValueSource': 'code',
    }
    values = ''.join(value(1, text) for text in ('a', 'b'))
    inner = ''.join(f'<{tag}>{text}</{tag}>\n' for tag, text in fields.items())
    inner += f'<PermissibleValues>\n{values}</PermissibleValues>\n'
    load_export(database, tmp_path / 'export', bare_row(part('VALUEDOMAIN', '61', 'all fields', inner)))

    with running_service() as client:
        held = served(client, 'value-domains', '61@1')['valueDomain']

    assert held == {
        'id': '61',
        'version': '1',
        'longName': 'all fields',
        'preferredName': 'VD',
        'definition': '  two\nlines ',
        'workflowStatus': 'RELEASED',
        'context': {'name': ' CTEP', 'version': '2.31'},
        'origin': 'origin ',
        'type': 'Enumerated',
        'datatype': 'NUMBER',
        'unitOfMeasure': 'mg/dL',
        'displayFormat': '99.9',
        'minimumLength': '007',
        'maximumLength': '12',
        'decimalPlace': '0',
        'minimumValue': '-1.50',
        'maximumValue': '1e3',
        'referenceTerminology': 'LOINC',
        'referenceTerminologyDataValueSource': 'code',
        'valueCount': 2,
    }


def test_the_values_of_a_value_domain_are_counted_for_its_own_version(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given two versions of one value domain with one value and with three, then each says its own number."""
    del reader
    rows: list[str] = []
    for version, texts in (('1', 'a'), ('2', 'abc')):
        held = f'<PermissibleValues>\n{"".join(value(1, text) for text in texts)}</PermissibleValues>\n'
        rows.append(bare_row(part('VALUEDOMAIN', '61', 'domain', held, version), public_id=f'900{version}'))
    load_export(database, tmp_path / 'export', *rows)

    with running_service() as client:
        counts = [served(client, 'value-domains', f'61@{version}')['valueDomain']['valueCount'] for version in '12']

    assert counts == [1, 3]


def test_what_the_export_lacks_is_absent_from_every_item_its_users_its_values_and_its_related_elements(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a data element and parts that hold their ids and versions alone, then each item holds those and what it
    refers to by them, and so does each used-by answer; the permissible values and the related elements name their
    item without a `longName`."""
    del reader
    concept = part('DATAELEMENTCONCEPT', '82', '', part('ObjectClass', '83', '') + part('Property', '84', ''))
    domain = part('VALUEDOMAIN', '81', '', f'<PermissibleValues>\n{pv("x", "85")}</PermissibleValues>\n')
    load_export(database, tmp_path / 'export', bare_row(concept + domain))
    ids: dict[str, dict[str, object]] = {
        kind: {'id': str(81 + place), 'version': '1'} for place, kind in enumerate(KINDS)
    }
    refs = {kind: f'{item["id"]}@1' for kind, item in ids.items()}
    items = ids | {
        'value-domains': ids['value-domains'] | {'valueCount': 1},
        'data-element-concepts': ids['data-element-concepts']
        | {'objectClass': ids['object-classes'], 'property': ids['properties']},
    }

    with running_service() as client:
        got = {kind: served(client, kind, refs[kind]) for kind in KINDS}
        used = {kind: answered(client, uses_path(kind, refs[kind])) for kind in KINDS}
        values = answered(client, '/registry/value-domains/81@1/permissible-values')
        related = [answered(client, f'/registry/data-elements/9001@1/{each}') for each in ('related', 'related-counts')]

    assert values['valueDomain'] == {'id': '81', 'version': '1'}
    assert [body['dataElement'] for body in related] == [{'id': '9001', 'version': '1'}] * 2
    assert got == {kind: expected_answer(kind, items[kind], '2026-07-02') for kind in KINDS}
    element = {'id': '9001', 'version': '1'}
    users: dict[str, object] = {
        'value-domains': element,
        'data-element-concepts': element,
        'object-classes': ids['data-element-concepts'],
        'properties': ids['data-element-concepts'],
        'value-meanings': ids['value-domains'],
    }
    assert {kind: (body[KINDS[kind]], body['usedBy']) for kind, body in used.items()} == {
        kind: (ids[kind], [users[kind]]) for kind in KINDS
    }


# --- structured concepts, checked -----------------------------------------------------------------------------------


def detail(code: str, *, origin: str | None = NCIT, source: str | None = 'NCI_CONCEPT_CODE', **more: str) -> str:
    fields = {'PREFERRED_NAME': code, 'ORIGIN': origin, 'EVS_SOURCE': source, **more}
    held = ''.join(f'<{tag}>{text}</{tag}>\n' for tag, text in fields.items() if text is not None)
    return f'<ConceptDetails_ITEM>\n{held}</ConceptDetails_ITEM>\n'


DETAILS: Final = ''.join(
    [
        detail(
            'C900001',
            PRIMARY_FLAG_IND='Yes',
            DISPLAY_ORDER='0',
            LONG_NAME=' Alpha ',
            CON_ID='11',
            DEFINITION_SOURCE='NCI',
        ),
        detail('C900002', PRIMARY_FLAG_IND='No', DISPLAY_ORDER='1'),
        detail('C900009'),
        detail('C900001:C900002'),
        detail('C900003', source='CTCAE_CODE'),
        detail(' C900001 '),
        detail('C900002', origin=None),
        detail('C900002', origin='CTCAE'),
        detail('C900001', source=None),
        detail('C900003 ', source='CTCAE_CODE'),
    ]
)


def expected_structured(role: str, *, alpha: Mapping[str, object] = ACTIVE) -> list[dict[str, Any]]:
    """`DETAILS` as a part that is `role` answers it against 26.09d."""

    def held(code: str, system: str = NCIT, source: str | None = 'NCI_CONCEPT_CODE', **rest: object) -> dict[str, Any]:
        named = {} if source is None else {'source': source}
        return {'system': system, 'code': code, 'role': role} | named | rest

    merged = {'name': 'Merged', 'stage': 'retired', 'replacements': MERGED_INTO}
    alone: dict[str, Any] = {'name': 'Alone', 'stage': 'retired', 'replacements': []}
    foreign: dict[str, Any] = {'limits': ['other-source'], 'check': alone}
    first = held('C900001', name=' Alpha ', primary=True, order='0', conceptId='11', definitionSource='NCI')
    return [
        first | {'check': alpha},
        held('C900002', primary=False, order='1', check=merged),
        held('C900009', check=ABSENT),
        held('C900001:C900002', limits=['compound']),
        held('C900003', source='CTCAE_CODE', **foreign),
        held(' C900001 ', check=alpha),
        held('C900002', 'unknown'),
        held('C900002', 'CTCAE', check=merged),
        held('C900001', source=None, limits=['other-source'], check=alpha),
        held('C900003 ', source='CTCAE_CODE', **foreign),
    ]


def _structured_row() -> str:
    details = f'<ConceptDetails>\n{DETAILS}</ConceptDetails>\n'
    concept = part(
        'DATAELEMENTCONCEPT',
        '74',
        'dec',
        part('ObjectClass', '71', 'oc', details) + part('Property', '72', 'prop', details),
    )
    domain = part('VALUEDOMAIN', '73', 'vd', part('Representation', '75', 'rep', details))
    return bare_row(concept + domain)


type Holder = Callable[[dict[str, Any]], dict[str, Any]]
HOLDERS: Final[dict[str, tuple[str, str, Holder]]] = {
    'object-classes': ('71@1', 'object class', lambda body: body['objectClass']),
    'properties': ('72@1', 'property', lambda body: body['property']),
    'value-domains': ('73@1', 'representation', lambda body: body['valueDomain']['representation']),
}
ROWS: Final = (_structured_row(), domain_row('700', CHECKED_VALUES))


@pytest.fixture
def checked(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over this module's export, current, and two synthetic releases, 26.09d current."""
    del reader
    load_releases(database, tmp_path)
    load_export(database, tmp_path / 'export', *ROWS)
    with running_service() as running:
        yield running


@pytest.mark.parametrize('kind', HOLDERS)
def test_each_structured_concept_of_an_ncit_reference_states_what_the_release_holds_of_its_code(
    checked: TestClient, kind: str
) -> None:
    """Given concepts that are active, retired with and without replacements, absent, compound, of another source, of
    no source, untrimmed, of no origin and of another origin, then each NCIt reference (by its origin, read with the
    trimmed code) has its `check`, the others none, the code is as written and the answer names the release."""
    ref, role, holder = HOLDERS[kind]

    body = served(checked, kind, ref)

    assert holder(body)['concepts'] == expected_structured(role)
    note = body['checkedAgainst'].pop('note')
    assert all(word in note for word in ('active', 'definition', 'split'))
    assert body['checkedAgainst'] == {
        'terminology': 'ncit',
        'version': FIXTURE_VERSION,
        'date': 'September 28, 2026',
        'license': NCIT_LICENSE,
    }
    assert 'notChecked' not in body


@pytest.mark.parametrize('number', range(1, 10))
def test_a_value_meaning_is_checked_as_the_permissible_values_check_it(checked: TestClient, number: int) -> None:
    body = served(checked, 'value-meanings', f'{number}@1')

    assert body['valueMeaning'] == expected_checked()[number - 1]['meaning']
    assert body['checkedAgainst']['version'] == FIXTURE_VERSION


def _checked_item(kind: str) -> tuple[str, Callable[[dict[str, Any]], str]]:
    """An item of `kind` whose first concept is C900001, and how to read that concept's status from an answer."""
    if kind == 'value-meanings':
        return '1@1', lambda body: body['valueMeaning']['concepts'][0]['check']['stage']
    ref, _, holder = HOLDERS[kind]
    return ref, lambda body: holder(body)['concepts'][0]['check']['stage']


# A query, the release it chooses, C900001's status there, and whether a `Content-Location` names the release.
CHOICES: Final = {
    'unnamed': ('', FIXTURE_VERSION, 'active', True),
    'current': ('terminology=ncit@current', FIXTURE_VERSION, 'active', True),
    'the current one by its version': (f'terminology=ncit@{FIXTURE_VERSION}', FIXTURE_VERSION, 'active', False),
    'another by its version': (f'terminology=ncit@{SYNTHETIC_VERSION}', SYNTHETIC_VERSION, 'retired', False),
}


@pytest.mark.parametrize('choice', CHOICES.values(), ids=CHOICES.keys())
@pytest.mark.parametrize('kind', CHECKED_KINDS)
def test_the_release_is_the_one_named_else_the_current_one_and_a_content_location_names_what_was_not(
    checked: TestClient, kind: str, choice: tuple[str, str, str, bool]
) -> None:
    query, version, status, located = choice
    ref, status_of = _checked_item(kind)
    path = path_of(kind, ref)

    response = checked.get(path_of(kind, ref, query))

    assert response.status_code == 200, response.text
    assert response.json()['checkedAgainst']['version'] == version
    assert status_of(response.json()) == status
    assert location(response) == ((path, {'terminology': [f'ncit@{version}']}) if located else None)


@pytest.mark.parametrize('kind', CHECKED_KINDS)
def test_with_no_release_current_an_item_is_not_checked_unless_one_is_named(
    database: Database, reader: Reader, tmp_path: Path, kind: str
) -> None:
    """Given a release loaded and never activated, then an unnamed read is answered with `notChecked`, no
    `checkedAgainst`, no `check` and no `Content-Location`; the release named is checked against; `current` is an
    unknown state."""
    del reader
    state = built(tmp_path / 'release')
    database.run(lambda connection: store.load(connection, state))
    load_export(database, tmp_path / 'export', *ROWS)
    ref, status_of = _checked_item(kind)

    with running_service() as client:
        unnamed = client.get(path_of(kind, ref))
        named = answered(client, path_of(kind, ref, f'terminology=ncit@{FIXTURE_VERSION}'))
        _ = assert_problem(client.get(path_of(kind, ref, 'terminology=ncit@current')), '/problems/unknown-state')

    assert unnamed.status_code == 200, unnamed.text
    assert unnamed.json()['notChecked'] == NOT_CHECKED
    assert 'checkedAgainst' not in unnamed.json()
    assert '"check"' not in unnamed.text
    assert 'content-location' not in unnamed.headers
    assert status_of(named) == 'active'


# --- where an item is used ------------------------------------------------------------------------------------------


@pytest.mark.parametrize('kind', KINDS)
def test_every_item_of_the_fixture_lists_the_users_the_export_gives_it(registry: TestClient, kind: str) -> None:
    """Given the fixture export, when the uses of each item of the kind are read, then the item, the number of its
    users and each user once, in the order of id and version, with exactly its fields."""
    items, uses = fixture_items()[kind], fixture_uses()[kind]
    assert set(items) == set(uses)

    got = {ref: answered(registry, uses_path(kind, ref)) for ref in items}

    assert got == {
        ref: {
            'state': STATE,
            'license': license_for(REGISTRY_VERSION),
            KINDS[kind]: head_of(kind, item),
            'total': len(uses[ref]),
            'usedBy': uses[ref],
            'next': None,
            'nextCursor': None,
        }
        for ref, item in items.items()
    }


@pytest.mark.parametrize(
    ('kind', 'ref', 'head', 'users'),
    [
        (
            'value-domains',
            '2018550@1',
            {'id': '2018550', 'version': '1', 'longName': 'Date'},
            [
                ('2178126', '1', 'Questionnaire Completion Date', 'RETIRED ARCHIVED', 'Superceded'),
                ('2178126', '2', 'Protocol Questionnaire Complete Date', 'RELEASED', 'Qualified'),
                ('2184859', '1', 'Serum Protein Immunoelectrophoresis Date', 'RELEASED', 'Application'),
                ('3060075', '1', 'Evaluation Date', 'RETIRED ARCHIVED', 'Application'),
            ],
        ),
        (
            'value-meanings',
            '4339094@1',
            {'id': '4339094', 'version': '1', 'name': 'Nongerminomatous germ cell tumor of the CNS'},
            [('3292828', '1', 'MedDRA Code', 'RELEASED')],
        ),
    ],
    ids=['a value domain', 'a value meaning'],
)
def test_the_users_of_an_item_of_the_fixture(
    registry: TestClient, kind: str, ref: str, head: dict[str, str], users: list[tuple[str, ...]]
) -> None:
    names = ('id', 'version', 'longName', 'workflowStatus', 'registrationStatus')

    body = answered(registry, uses_path(kind, ref))

    assert body[KINDS[kind]] == head
    assert body['usedBy'] == [dict(zip(names, user, strict=False)) for user in users]
    assert body['total'] == len(users)


# 250 users of one item of every kind, by `id@version`: ids of one to three digits, one of them in five versions that
# straddle the end of the first page, which falls between two that are the same number (2.4 and 2.40). `USERS` is in
# the order the lists answer; the export writes them in another.
USERS: Final = [
    *(f'{number}@1' for number in range(1, 98)),
    *(f'98@{version}' for version in ('2', '2.31', '2.4', '2.40', '10')),
    *(f'{number}@1' for number in range(99, 247)),
]
WRITTEN: Final = [USERS[(place * 7) % len(USERS)] for place in range(len(USERS))]
SHARED: Final = '500@1'
"""The item of every kind that all of `USERS` use: the same id and version in all five."""


def _element(inner: str, public_id: str, version: str = '1') -> str:
    return bare_row(inner, public_id=public_id, version=version)


def _meaning_rows(ref: str, meaning: str, data_element: int) -> str:
    """A data element whose value domain is `ref` and holds the value meaning `meaning` in two values."""
    public_id, version = ref.split('@')
    values = ''.join(value(int(meaning), text) for text in ('first', 'second'))
    held = f'<PermissibleValues>\n{values}</PermissibleValues>\n'
    return _element(part('VALUEDOMAIN', public_id, 'domain', held, version), str(data_element))


def _shared_rows(item: str, written: list[str], base: int) -> list[str]:
    """Rows in which the item `item` of each of the five kinds is used by the users of `written`."""
    own = part('ObjectClass', item, f'class {item}') + part('Property', item, f'property {item}')
    domain = part('VALUEDOMAIN', item, f'domain {item}')
    concept = part('DATAELEMENTCONCEPT', item, f'concept {item}')
    rows: list[str] = []
    for place, ref in enumerate(written):
        public_id, version = ref.split('@')
        # A data element using the value domain and the data element concept `item`.
        rows.append(_element(concept + domain, public_id=str(base + int(public_id)), version=version))
        # A data element concept using the object class and the property `item`.
        rows.append(_element(part('DATAELEMENTCONCEPT', public_id, 'user', own, version), str(base + 10_000 + place)))
        # A value domain holding the value meaning `item`.
        rows.append(_meaning_rows(ref, item, base + 20_000 + place))
    return rows


def _expected_users(kind: str) -> list[str]:
    """The users of the shared item of `kind`, as `id@version`, in the order of the list."""
    if kind in {'value-domains', 'data-element-concepts'}:
        return [f'{100_000 + int(ref.split("@")[0])}@{ref.split("@")[1]}' for ref in USERS]
    return USERS


@pytest.fixture
def many(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over an export in which each kind's item 500@1 has 250 users and its item 600@1 exactly 100."""
    del reader
    rows = _shared_rows('500', WRITTEN, 100_000)
    hundred = [f'{number}@1' for number in range(1001, 1101)]
    load_export(database, tmp_path / 'export', *rows, *_shared_rows('600', hundred, 300_000))
    with running_service() as running:
        yield running


def _refs(users: list[dict[str, Any]]) -> list[str]:
    return [f'{user["id"]}@{user["version"]}' for user in users]


@pytest.mark.parametrize('kind', KINDS)
def test_next_and_next_cursor_walk_the_users_in_pages_of_a_hundred_by_id_and_version(
    many: TestClient, kind: str
) -> None:
    """Given 250 users of an item, written in no order, then `next` and `nextCursor` each walk all of them once, 100 a
    page, by id as a number and then by the version's two numbers, every page stating the total."""
    path = uses_path(kind, SHARED)

    followed = walk(many, path, 'usedBy', 250)
    pages = [answered(many, path)]
    while (cursor := pages[-1]['nextCursor']) is not None:
        assert len(pages) < 3
        pages.append(answered(many, f'{path}?cursor={cursor}'))

    assert _refs(followed) == _expected_users(kind)
    assert [len(page['usedBy']) for page in pages] == [PAGE, PAGE, 50]
    assert [page['total'] for page in pages] == [250] * 3
    assert [page['next'] is None for page in pages] == [False, False, True]
    assert [user for page in pages for user in page['usedBy']] == followed


@pytest.mark.parametrize('kind', KINDS)
def test_a_list_of_exactly_a_page_names_no_next_one(many: TestClient, kind: str) -> None:
    body = answered(many, uses_path(kind, '600@1'))

    assert (body['total'], len(body['usedBy']), body['next'], body['nextCursor']) == (PAGE, PAGE, None, None)


# --- cursors --------------------------------------------------------------------------------------------------------


def refused_cursor(client: TestClient, url: str) -> None:
    body = assert_problem(client.get(url), '/problems/invalid-request')
    assert 'cursor' in body['detail']


@pytest.mark.parametrize('kind', KINDS)
def test_a_cursor_of_another_kind_with_the_same_id_and_version_or_of_another_item_is_refused(
    many: TestClient, kind: str
) -> None:
    cursor = cursor_of(many, uses_path(kind, SHARED))

    for other in KINDS:
        if other != kind:
            refused_cursor(many, uses_path(other, SHARED, f'cursor={cursor}'))
    refused_cursor(many, uses_path(kind, '600@1', f'cursor={cursor}'))

    assert answered(many, uses_path(kind, SHARED, f'cursor={cursor}'))['usedBy']


def test_a_cursor_of_an_export_that_is_no_longer_current_is_refused(
    many: TestClient, database: Database, tmp_path: Path
) -> None:
    path = uses_path('value-domains', SHARED)
    cursor = cursor_of(many, path)

    load_export(database, tmp_path / 'later', *_shared_rows('500', WRITTEN, 100_000), day='2026-07-03')

    refused_cursor(many, f'{path}?cursor={cursor}')


@pytest.mark.parametrize('forged', BAD_CURSORS.values(), ids=BAD_CURSORS.keys())
@pytest.mark.parametrize('kind', KINDS)
def test_a_cursor_the_service_could_not_have_issued_is_refused(many: TestClient, kind: str, forged: str) -> None:
    refused_cursor(many, uses_path(kind, SHARED, f'cursor={forged}'))


@pytest.mark.parametrize('rewrite', OUTSIDE_THE_CONTRACTS_FORM.values(), ids=OUTSIDE_THE_CONTRACTS_FORM.keys())
@pytest.mark.parametrize('kind', KINDS)
def test_an_issued_cursor_altered_is_refused(many: TestClient, kind: str, rewrite: Callable[[str], str]) -> None:
    cursor = cursor_of(many, uses_path(kind, SHARED))

    refused_cursor(many, uses_path(kind, SHARED, f'cursor={quote(rewrite(cursor), safe="%")}'))

    assert answered(many, uses_path(kind, SHARED, f'cursor={cursor}'))['usedBy']


@pytest.mark.parametrize('kind', KINDS)
def test_a_cursor_naming_a_place_that_is_no_user_of_the_item_is_refused(many: TestClient, kind: str) -> None:
    """Given the cursors of the first and the second page, which differ in the place they name alone, when that place
    is rewritten to one no user holds, then 400. It takes the cursor to be a list of parts in base64, as the other
    lists'."""
    path = uses_path(kind, SHARED)
    first = cursor_of(many, path)
    held, after = parts_of(first), parts_of(answered(many, f'{path}?cursor={first}')['nextCursor'])
    moved = [place for place, (one, other) in enumerate(zip(held, after, strict=True)) if one != other]
    assert moved, 'the two cursors do not differ'
    for place in moved:
        part_ = held[place]
        held[place] = 999_999_999 if isinstance(part_, int) else '999999999' + ('@1' if '@' in str(part_) else '')

    refused_cursor(many, f'{path}?cursor={cursor_holding(held)}')


@pytest.mark.parametrize('place', ['x@1', '1@x', '7', '99999999999@1', 7, None], ids=str)
def test_a_cursor_naming_a_place_that_has_no_form_of_an_item_is_refused(many: TestClient, place: object) -> None:
    parts = parts_of(cursor_of(many, uses_path('value-domains', SHARED)))

    refused_cursor(many, uses_path('value-domains', SHARED, f'cursor={cursor_holding([*parts[:-1], place])}'))


@pytest.mark.parametrize('kind', KINDS)
def test_a_cursor_naming_the_last_user_is_refused(many: TestClient, kind: str) -> None:
    """Given a cursor whose place is the last of the list, after which nothing comes, then 400: none was issued."""
    path = uses_path(kind, SHARED)
    parts = parts_of(cursor_of(many, path))

    refused_cursor(many, f'{path}?cursor={cursor_holding([*parts[:-1], _expected_users(kind)[-1]])}')


def test_a_cursor_of_another_list_with_the_same_parts_is_refused(many: TestClient) -> None:
    parts = parts_of(cursor_of(many, uses_path('value-domains', SHARED)))

    refused_cursor(
        many, uses_path('value-domains', SHARED, f'cursor={cursor_holding(["permissible-values", *parts[1:]])}')
    )


# --- cost (D26) -----------------------------------------------------------------------------------------------------


def _filler(count: int) -> list[str]:
    """`count` items of each kind that no page names."""
    rows: list[str] = []
    for number in range(400_000, 400_000 + count):
        parts = part('ObjectClass', str(number), 'o') + part('Property', str(number), 'p')
        held = f'<PermissibleValues>\n{value(number, "v")}</PermissibleValues>\n'
        domain = part('VALUEDOMAIN', str(number), 'd', held)
        rows.append(_element(part('DATAELEMENTCONCEPT', str(number), 'c', parts) + domain, str(number)))
    return rows


def test_the_rows_read_for_a_page_grow_neither_with_the_users_nor_with_the_items_of_the_kind(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given items of N and 4N users in exports of N and 4N items of each kind, when a first and a second page are
    read, then each reads the same number of rows."""
    del reader
    used = _shared_rows('500', [f'{number}@1' for number in range(1, 251)], 100_000)
    used += _shared_rows('600', [f'{number}@1' for number in range(2001, 3001)], 200_000)
    found: dict[tuple[str, str, int], tuple[int, int]] = {}

    for day, items in (('2026-07-02', 250), ('2026-07-03', 1000)):
        load_export(database, tmp_path / day, *used, *_filler(items), day=day)
        with running_service() as client:
            for kind in KINDS:
                for ref in (SHARED, '600@1'):
                    found[kind, ref, items] = read_for_two_pages(client, monkeypatch, uses_path(kind, ref), 'usedBy')

    for kind in KINDS:
        read = {key: rows for key, rows in found.items() if key[0] == kind}
        assert len(set(read.values())) == 1, read


# --- the contract ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize('suffix', ['', '/used-by'], ids=['the item', 'its users'])
@pytest.mark.parametrize('kind', KINDS)
def test_an_answer_is_one_the_contract_allows(checked: TestClient, kind: str, suffix: str) -> None:
    ref = {'value-meanings': '1@1', 'data-element-concepts': '74@1', 'value-domains': '73@1'}.get(kind)
    ref = ref or HOLDERS[kind][0]
    route = f'/registry/{kind}/{{id}}@{{v}}{suffix}'
    response = checked.get(f'{path_of(kind, ref)}{suffix}')
    assert response.status_code == 200, response.text
    assert route in contract()['paths'], f'the contract has no path {route}'

    schema = schemathesis.openapi.from_path(CONTRACT)  # pyright: ignore[reportUnknownMemberType]

    _ = schema[route]['GET'].validate_response(response)  # pyright: ignore[reportUnknownMemberType]
