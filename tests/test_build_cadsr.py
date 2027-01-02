# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of `oncospec build cadsr` (`oncospec.cadsr.build`): a caDSR XML export zip in, a content state out.

The fixture tests zip the committed cut `tests/fixtures/cadsr/2026-07-01/` (cut verbatim from the export of
1 July 2026; the pairs and what each covers are in `fixture-ids.txt`). Their expected values were read from those
files, never taken from the builder's output. The other tests build small members in the export's layout, with
stand-in values. No test reads the export under data/ and none needs the database.
"""

from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import resource
import signal
import subprocess
import sys
import tempfile
import tracemalloc
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast
import warnings
import zipfile

from defusedxml import ElementTree
import pytest

from oncospec import contract
from oncospec.cadsr import build
from oncospec.cli import main
from oncospec.states import BuildError

if TYPE_CHECKING:
    from collections.abc import Iterator
    from collections.abc import Mapping
    from xml.etree.ElementTree import Element

FIXTURE: Final = Path(__file__).parent / 'fixtures' / 'cadsr' / '2026-07-01'
MEMBERS: Final = sorted(FIXTURE.glob('*.xml'), key=lambda path: int(path.stem.rsplit('_', 1)[1]))
HEAD: Final = '<?xml version="1.0" encoding="UTF-8"?>\n<DataElementsList>\n'
TAIL: Final = '</DataElementsList>'
FIRST: Final = 'cde_xml_20260701193858_1.xml'
SECOND: Final = 'cde_xml_20260701195815_2.xml'

DATA_ELEMENTS: Final = 'data_elements.jsonl'
CONCEPTS: Final = 'data_element_concepts.jsonl'
VALUE_DOMAINS: Final = 'value_domains.jsonl'
OBJECT_CLASSES: Final = 'object_classes.jsonl'
PROPERTIES: Final = 'properties.jsonl'
REPRESENTATIONS: Final = 'representations.jsonl'
CONCEPTUAL_DOMAINS: Final = 'conceptual_domains.jsonl'
SCHEMES: Final = 'classification_schemes.jsonl'
ITEM_FILES: Final = [
    DATA_ELEMENTS,
    CONCEPTS,
    VALUE_DOMAINS,
    OBJECT_CLASSES,
    PROPERTIES,
    REPRESENTATIONS,
    CONCEPTUAL_DOMAINS,
    SCHEMES,
]
PERMISSIBLE_VALUES: Final = 'permissible_values.jsonl'
VALUE_MEANINGS: Final = 'value_meanings.jsonl'
CONCEPT_USAGE: Final = 'concept_usage.jsonl'
VALUE_FILES: Final = [PERMISSIBLE_VALUES, VALUE_MEANINGS, CONCEPT_USAGE]
STATE_FILES: Final = sorted([*ITEM_FILES, *VALUE_FILES, 'export.json', 'manifest.json'])

# The distinct items of the fixture, counted from its XML.
FIXTURE_ITEMS: Final = {
    DATA_ELEMENTS: 36,
    CONCEPTS: 36,
    VALUE_DOMAINS: 31,
    OBJECT_CLASSES: 33,
    PROPERTIES: 33,
    REPRESENTATIONS: 24,
    CONCEPTUAL_DOMAINS: 24,
    SCHEMES: 15,
}
# Where each file's items stand in a data element row of the export.
SOURCE_PATHS: Final = {
    CONCEPTS: ['DATAELEMENTCONCEPT'],
    VALUE_DOMAINS: ['VALUEDOMAIN'],
    OBJECT_CLASSES: ['DATAELEMENTCONCEPT/ObjectClass'],
    PROPERTIES: ['DATAELEMENTCONCEPT/Property'],
    REPRESENTATIONS: ['VALUEDOMAIN/Representation'],
    CONCEPTUAL_DOMAINS: ['DATAELEMENTCONCEPT/ConceptualDomain', 'VALUEDOMAIN/ConceptualDomain'],
    SCHEMES: ['CLASSIFICATIONSLIST/CLASSIFICATIONSLIST_ITEM/ClassificationScheme'],
}


type Json = str | int | float | bool | list[Json] | dict[str, Json] | None


# --- building exports ----------------------------------------------------------------------------------------------


def write_zip(tmp_path: Path, members: Mapping[str, bytes | str]) -> Path:
    path = tmp_path / 'export.zip'
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data.encode('utf-8') if isinstance(data, str) else data)
    return path


def fixture_zip(tmp_path: Path) -> Path:
    return write_zip(tmp_path, {path.name: path.read_bytes() for path in MEMBERS})


def part(tag: str, public_id: str, marker: str, inner: str = '', version: str = '1') -> str:
    return (
        f'<{tag}>\n<PublicId>{public_id}</PublicId>\n<Version>{version}</Version>\n'
        f'<LongName>{marker}</LongName>\n{inner}</{tag}>\n'
    )


def row(public_id: str = '9001', version: str = '1', *, num: int = 1, ids: Mapping[str, str] | None = None) -> str:
    """One data element row with all seven places a part stands in; `ids` overrides a part's public id by marker."""
    at = {'dec': '1100', 'oc': '2200', 'prop': '3300', 'cd': '4400', 'vd': '5500', 'rep': '6600', 'cs': '7700'}
    at.update(ids or {})
    domain = part('ConceptualDomain', at['cd'], 'cd')
    concept = part(
        'DATAELEMENTCONCEPT',
        at['dec'],
        'dec',
        part('ObjectClass', at['oc'], 'oc') + part('Property', at['prop'], 'prop') + domain,
    )
    values = part('VALUEDOMAIN', at['vd'], 'vd', domain + part('Representation', at['rep'], 'rep'))
    scheme = part('ClassificationScheme', at['cs'], 'cs')
    return (
        f'<DataElement num="{num}">\n<PUBLICID>{public_id}</PUBLICID>\n<VERSION>{version}</VERSION>\n'
        f'<LONGNAME>element</LONGNAME>\n{concept}{values}'
        f'<CLASSIFICATIONSLIST>\n<CLASSIFICATIONSLIST_ITEM>\n{scheme}<CsiPublicId>8800</CsiPublicId>\n'
        '</CLASSIFICATIONSLIST_ITEM>\n</CLASSIFICATIONSLIST>\n</DataElement>\n'
    )


def bare_row(inner: str = '', public_id: str = '9001', version: str = '1') -> str:
    """A row with its key and `inner` only."""
    key_lines = f'<PUBLICID>{public_id}</PUBLICID>\n<VERSION>{version}</VERSION>\n'
    return f'<DataElement num="1">\n{key_lines}{inner}</DataElement>\n'


def member(*rows: str) -> str:
    return HEAD + ''.join(rows) + TAIL


def changed(text: str, old: str, new: str) -> str:
    """`text` with the first `old` replaced; a test whose edit would change nothing fails here."""
    assert old in text
    return text.replace(old, new, 1)


def build_members(tmp_path: Path, members: Mapping[str, bytes | str]) -> Path:
    state = tmp_path / 'state'
    build(write_zip(tmp_path, members), state)
    return state


def build_rows(tmp_path: Path, *rows: str) -> Path:
    return build_members(tmp_path, {FIRST: member(*rows)})


def assert_refused(tmp_path: Path, members: Mapping[str, bytes | str], *fragments: str) -> None:
    """The build raises BuildError naming every fragment, and leaves neither a state nor a temporary directory."""
    source = write_zip(tmp_path, members)
    with pytest.raises(BuildError) as refusal:
        build(source, tmp_path / 'state')
    for fragment in fragments:
        assert fragment in str(refusal.value)
    assert [path.name for path in tmp_path.iterdir()] == ['export.zip']


# --- reading states and the source ---------------------------------------------------------------------------------


def jsonl(state: Path, name: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (state / name).read_text(encoding='utf-8').splitlines()]


def key(item: Mapping[str, Any]) -> tuple[str, str]:
    """A data element's pair, or a part's."""
    names = ('PUBLICID', 'VERSION') if 'PUBLICID' in item else ('PublicId', 'Version')
    return item[names[0]], item[names[1]]


def order(pair: tuple[str, str]) -> tuple[int, list[int]]:
    return int(pair[0]), [int(number) for number in pair[1].split('.')]


def item(state: Path, name: str, public_id: str, version: str = '1') -> dict[str, Any]:
    [found] = [each for each in jsonl(state, name) if key(each) == (public_id, version)]
    return found


def read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding='utf-8'))


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def source_rows() -> list[Element]:
    return [element for path in MEMBERS for element in ElementTree.fromstring(path.read_bytes())]


def source_pairs(path: str) -> set[tuple[str | None, str | None]]:
    found = (element for each in source_rows() for element in each.findall(path))
    return {(element.findtext('PublicId'), element.findtext('Version')) for element in found}


def source_texts(element: Element) -> Iterator[str]:
    """Every non-blank leaf text under `element`, permissible values apart."""
    if element.tag == 'PermissibleValues':
        return
    if len(element) == 0 and element.text is not None and element.text.strip():
        yield element.text
    for child in element:
        yield from source_texts(child)


def children(value: Json) -> list[Json]:
    """The values an object or array of a state line holds; none for anything else."""
    if isinstance(value, dict):
        return list(value.values())
    return value if isinstance(value, list) else []


def strings(value: Json) -> Iterator[Json]:
    """Every value of a state line that is neither an object nor an array: a `null` or a number would show."""
    if not isinstance(value, dict | list):
        yield value
    for each in children(value):
        yield from strings(each)


def keys(value: Json) -> Iterator[str]:
    if isinstance(value, dict):
        yield from value
    for each in children(value):
        yield from keys(each)


@pytest.fixture
def state(tmp_path: Path) -> Path:
    """The fixture, built for each test that reads it (per test, so that mutmut credits each reader)."""
    target = tmp_path / 'state'
    build(fixture_zip(tmp_path), target)
    return target


# --- the files, the manifest and the counts ------------------------------------------------------------------------


def test_the_state_holds_the_listed_files_and_no_other(state: Path) -> None:
    assert sorted(path.name for path in state.iterdir()) == STATE_FILES


def test_the_manifest_names_the_registry_its_version_the_source_and_each_files_checksum(
    tmp_path: Path, state: Path
) -> None:
    """Given the fixture, then manifest.json states format 3, registry `cadsr`, the members' day, the zip's name,
    size and SHA-256, and the SHA-256 of each other file's bytes."""
    source = (tmp_path / 'export.zip').read_bytes()

    assert read(state / 'manifest.json') == {
        'format': 3,
        'registry': 'cadsr',
        'version': '2026-07-01',
        'source': {'name': 'export.zip', 'bytes': len(source), 'sha256': sha256(source)},
        'files': {name: sha256((state / name).read_bytes()) for name in STATE_FILES if name != 'manifest.json'},
    }


def test_the_version_is_the_day_the_members_name(tmp_path: Path) -> None:
    """Given members of another day, at different times of it, then that day is the version."""
    built = build_members(
        tmp_path,
        {'cde_xml_20250131000000_1.xml': member(bare_row()), 'cde_xml_20250131235959_12.xml': member(bare_row())},
    )

    assert read(built / 'manifest.json')['version'] == '2025-01-31'


def test_export_json_lists_the_members_and_the_builders_counts_of_the_fixture(state: Path) -> None:
    """Given the fixture's 13 members, then each is listed with its name, unpacked size and SHA-256, and the counts
    are 38 rows, 36 distinct pairs, 2 pairs that repeat, the items of each file, the concept usage lines and, over
    the distinct value meanings, the unequal lists and the tokens without an origin or compound."""
    assert read(state / 'export.json') == {
        'members': [
            {'name': path.name, 'bytes': len(path.read_bytes()), 'sha256': sha256(path.read_bytes())}
            for path in MEMBERS
        ],
        'counted_by_builder': {
            'rows': 38,
            'distinct_pairs': 36,
            'repeated_pairs': 2,
            'items': {**FIXTURE_ITEMS, PERMISSIBLE_VALUES: 112, VALUE_MEANINGS: 110},
            'concept_usage': 457,
            'limits': {'unequal-lists': 4, 'no-origin': 4, 'compound': 33, 'other-source': 1},
        },
    }


def test_repeated_pairs_counts_the_pairs_that_repeat_not_the_extra_rows(tmp_path: Path) -> None:
    """Given one pair in three rows and another in one, then 4 rows, 2 distinct pairs, 1 repeated pair; the members
    are listed in the zip's order."""
    built = build_members(
        tmp_path,
        {SECOND: member(bare_row(), bare_row(public_id='9002'), bare_row()), FIRST: member(bare_row())},
    )

    export = read(built / 'export.json')

    assert [each['name'] for each in export['members']] == [SECOND, FIRST]
    counted = export['counted_by_builder']
    assert (counted['rows'], counted['distinct_pairs'], counted['repeated_pairs']) == (4, 2, 1)


@pytest.mark.parametrize('name', ITEM_FILES)
def test_each_file_holds_the_fixtures_distinct_items_once_in_id_and_version_order(state: Path, name: str) -> None:
    """Given the fixture, whose parts stand in many data elements, then each file holds one line per distinct
    (public id, version) the source has for that kind, both conceptual domain places in one file, sorted by the
    numbers."""
    pairs = [key(each) for each in jsonl(state, name)]
    listed = {(each.findtext('PUBLICID'), each.findtext('VERSION')) for each in source_rows()}
    expected = listed if name == DATA_ELEMENTS else {pair for path in SOURCE_PATHS[name] for pair in source_pairs(path)}

    assert len(pairs) == FIXTURE_ITEMS[name]
    assert set(pairs) == expected
    assert pairs == sorted(pairs, key=order)


@pytest.mark.parametrize('pair', ['6931104', '7737858'])
def test_a_data_element_the_export_repeats_has_one_row(state: Path, pair: str) -> None:
    """6931104 stands in two members, 7737858 twice in one."""
    assert [each['PUBLICID'] for each in jsonl(state, DATA_ELEMENTS)].count(pair) == 1


# --- conversion ----------------------------------------------------------------------------------------------------


def test_the_state_holds_every_leaf_text_of_the_source_as_written_and_no_other_value(state: Path) -> None:
    """Given the fixture, then the values of all item files are exactly its non-blank leaf texts outside permissible
    values: nothing trimmed, rewritten, typed, invented or left as null or an empty text."""
    written = {json.dumps(value) for name in ITEM_FILES for each in jsonl(state, name) for value in strings(each)}

    assert written == {json.dumps(text) for each in source_rows() for text in source_texts(each)}


def _paths(value: Json, path: str) -> Iterator[tuple[str, str]]:
    """(path, text) for every text of a state value; a list item's path is its list's tag and `_ITEM`, as in the
    export."""
    if isinstance(value, str):
        yield path, value
    entries = value.items() if isinstance(value, dict) else ()
    items = value if isinstance(value, list) else []
    for tag, each in entries:
        yield from _paths(each, f'{path}/{tag}')
    for each in items:
        yield from _paths(each, f'{path}/{path.rsplit("/", 1)[-1]}_ITEM')


def _tags(path: str) -> str:
    return '/'.join(part for part in path.split('/') if not part.endswith('_ITEM'))


def _inlined(state: Path, value: Json, path: str) -> Json:
    """`value` with each part's reference replaced by the part's own line, read from its file."""
    if isinstance(value, list):
        return [_inlined(state, each, path) for each in value]
    if not isinstance(value, dict):
        return value
    files = {_tags(source): name for name, sources in SOURCE_PATHS.items() for source in sources}
    tag_path = _tags(path)
    if tag_path in files and set(value) == {'PublicId', 'Version'}:
        value = item(state, files[tag_path], str(value['PublicId']), str(value['Version']))
    return {tag: _inlined(state, each, f'{path}/{tag}'.lstrip('/')) for tag, each in value.items()}


def _source_paths(element: Element, path: str) -> Iterator[tuple[str, str]]:
    if element.tag == 'PermissibleValues':
        return
    if len(element) == 0 and element.text is not None and element.text.strip():
        yield path, element.text
    for child in element:
        yield from _source_paths(child, f'{path}/{child.tag}')


def test_each_data_element_holds_every_leaf_text_of_its_row_at_its_place(state: Path) -> None:
    """Given the fixture, then each data element, with its parts read back from their files, holds exactly its row's
    non-blank leaf texts outside permissible values, each under the same path of tags (a value dropped in one place
    cannot hide behind the same text elsewhere)."""
    for row in source_rows():
        pair = (row.findtext('PUBLICID') or '', row.findtext('VERSION') or '')
        written = _inlined(state, item(state, DATA_ELEMENTS, *pair), '')

        assert Counter(_paths(written, '')) == Counter(_source_paths(row, '')), pair


def test_a_list_item_that_holds_no_value_is_dropped_and_a_list_of_only_such_items_is_absent(tmp_path: Path) -> None:
    """Given a list with an empty, a blank and a filled item, and a list whose only item is empty, then the first is
    the filled item alone and the second is absent (what holds no value is not served, not even as null or [])."""
    lists = '<L><L_ITEM/><L_ITEM><A>1</A></L_ITEM><L_ITEM> </L_ITEM></L>\n<M><M_ITEM/></M>\n'

    element = item(build_rows(tmp_path, bare_row(lists)), DATA_ELEMENTS, '9001')

    assert element['L'] == [{'A': '1'}]
    assert 'M' not in element


def test_two_members_of_one_name_fail_the_build(tmp_path: Path) -> None:
    """Given a zip holding two member names twice each (a zip reader opens only the last by name), then the build
    fails naming both rather than read one of each twice and the other never."""
    source = tmp_path / 'export.zip'
    with warnings.catch_warnings(), zipfile.ZipFile(source, 'w') as archive:
        warnings.simplefilter('ignore')
        for name in (SECOND, FIRST, SECOND, FIRST):
            archive.writestr(name, member(bare_row()))

    with pytest.raises(BuildError, match=f'^{FIRST}, {SECOND}: the export holds two members of this name$'):
        build(source, tmp_path / 'state')
    assert [path.name for path in tmp_path.iterdir()] == ['export.zip']


def test_leading_and_trailing_spaces_and_line_breaks_are_kept(state: Path, tmp_path: Path) -> None:
    """Fixture: the trailing blanks of two names and a display format. Synthetic: blanks at both ends, a line break,
    a tab and a carriage return written as a character reference."""
    element = item(state, DATA_ELEMENTS, '2007106', '3')
    concept = item(state, CONCEPTS, *key(element['DATAELEMENTCONCEPT']))
    display = item(state, VALUE_DOMAINS, *key(item(state, DATA_ELEMENTS, '6931104')['VALUEDOMAIN']))
    assert item(state, PROPERTIES, *key(concept['Property']))['LongName'] == 'Description '
    assert display['DisplayFormat'] == 'YYYY '

    other = tmp_path / 'synthetic'
    other.mkdir()
    built = build_rows(other, bare_row('<LONGNAME>  a &#13;\n\tZuñi &amp; 𠀋  </LONGNAME>\n'))

    assert item(built, DATA_ELEMENTS, '9001')['LONGNAME'] == '  a \r\n\tZuñi & 𠀋  '


def test_an_element_that_is_empty_or_holds_only_whitespace_is_absent(tmp_path: Path) -> None:
    """Given empty, self-closed and blank elements, at the top, inside an object, a list item and as a whole part or
    list, then none has a key and an absent part has no row."""
    inner = (
        '<ORIGIN/>\n<RAI></RAI>\n<LONGNAME>  \n\t </LONGNAME>\n<VALUEDOMAIN/>\n<ALTERNATENAMELIST/>\n'
        '<CLASSIFICATIONSLIST>\n  </CLASSIFICATIONSLIST>\n'
        '<REFERENCEDOCUMENTSLIST><REFERENCEDOCUMENTSLIST_ITEM><Name>n</Name><URL/><Language> </Language>'
        '</REFERENCEDOCUMENTSLIST_ITEM></REFERENCEDOCUMENTSLIST>\n'
    )

    built = build_rows(tmp_path, bare_row(inner))

    assert jsonl(built, DATA_ELEMENTS) == [
        {'PUBLICID': '9001', 'VERSION': '1', 'REFERENCEDOCUMENTSLIST': [{'Name': 'n'}]}
    ]
    assert jsonl(built, VALUE_DOMAINS) == []


def test_an_element_whose_children_are_all_absent_is_absent_too(state: Path) -> None:
    """2178126@1's derivation holds three empty elements only: nothing in it has a value, so it is absent, as an empty
    leaf is (one rule: what holds no value is not served)."""
    assert 'DATAELEMENTDERIVATION' not in item(state, DATA_ELEMENTS, '2178126')


def test_an_item_list_is_an_array_in_the_exports_order_under_the_exports_names(state: Path) -> None:
    """2178126@1: four classifications and one alternate name (one item is still an array); the object class's
    concepts stay in the export's order, display order 1 before 0."""
    element = item(state, DATA_ELEMENTS, '2178126')
    object_class = item(state, OBJECT_CLASSES, '7318107')

    assert [each['ClassificationSchemeItemName'] for each in element['CLASSIFICATIONSLIST']] == [
        'UC Irvine',
        'DFMO/Sul Colon III UCI 02_06',
        'UCI 97_05',
        'CTMS C3D Adopter Sites',
    ]
    assert element['ALTERNATENAMELIST'] == [
        {
            'ContextName': 'NCIP',
            'ContextVersion': '1',
            'AlternateName': 'QUEST_COMP_DT',
            'AlternateNameType': 'USED_BY',
            'Language': 'ENGLISH',
        }
    ]
    assert [(c['PREFERRED_NAME'], c['DISPLAY_ORDER']) for c in object_class['ConceptDetails']] == [
        ('C38046', '1'),
        ('C41106', '0'),
    ]


def test_derivation_components_stay_inline(state: Path) -> None:
    """2262145@1: its two component data elements are written where the export nests them, whole, not as
    references."""
    derivation = item(state, DATA_ELEMENTS, '2262145')['DATAELEMENTDERIVATION']

    components = derivation['ComponentDataElementList']
    assert [(c['PublicId'], c['PreferredName'], c['DisplayOrder']) for c in components] == [
        ('2262142', 'PRSN_NM_TP', '1'),
        ('2222323', 'DERIV_PRSN_FORMAT_NM', '2'),
    ]
    assert components[0]['PreferredDefinition'] == 'A name type that describes a non-current person name.'


@pytest.mark.parametrize(
    ('inner', 'named'),
    [
        pytest.param('<LONGNAME>a</LONGNAME><LONGNAME>a</LONGNAME>', 'DataElement holds LONGNAME more', id='in-a-row'),
        pytest.param('<LONGNAME/><LONGNAME>b</LONGNAME>', 'DataElement holds LONGNAME more', id='one-of-them-empty'),
        pytest.param('<X><Y>1</Y><Z/><Y>2</Y></X>', 'X holds Y more', id='nested'),
        pytest.param('<L><L_ITEM><A>1</A><A>2</A></L_ITEM></L>', 'L_ITEM holds A more', id='in-a-list-item'),
        pytest.param('<X><Y_ITEM/><Y_ITEM/></X>', 'X holds Y_ITEM more', id='another-tags-items'),
        pytest.param('<L><L_ITEM><A>1</A></L_ITEM><A>2</A><A>3</A></L>', 'L holds A more', id='beside-items'),
        pytest.param('<X><B>1</B><A>1</A><B>2</B><A>2</A></X>', 'X holds A, B more', id='two-tags'),
    ],
)
def test_a_tag_repeated_in_an_object_fails_the_build(tmp_path: Path, inner: str, named: str) -> None:
    """Only an element's own `<tag>_ITEM` children make a list; any other repeat would lose a value. The failure
    names the member, the element and the tags repeated in it, however deep."""
    assert_refused(tmp_path, {FIRST: member(bare_row(inner))}, f'{FIRST}: {named} than once')


@pytest.mark.parametrize(
    ('old', 'new', 'named'),
    [
        pytest.param('<DataElement num="1">', '<DataElement num="1" z="y" x="y">', 'DataElement: x, z', id='row'),
        pytest.param('<LONGNAME>', '<LONGNAME lang="en">', 'LONGNAME: lang', id='leaf'),
        pytest.param('<LONGNAME>', '<LONGNAME x="1" lang="en">', 'LONGNAME: lang, x', id='two-on-a-leaf'),
        pytest.param(
            '<CLASSIFICATIONSLIST>', '<CLASSIFICATIONSLIST total="1">', 'CLASSIFICATIONSLIST: total', id='list'
        ),
        pytest.param('<ObjectClass>', '<ObjectClass idref="1">', 'ObjectClass: idref', id='part'),
        pytest.param('<DataElementsList>', '<DataElementsList count="1">', 'not a plain DataElementsList', id='root'),
        pytest.param(
            '<LongName>vd</LongName>',
            '<LongName>vd</LongName><PermissibleValues><PermissibleValues_ITEM flag="1"/></PermissibleValues>',
            'PermissibleValues_ITEM: flag',
            id='permissible-value',
        ),
    ],
)
def test_an_attribute_other_than_the_row_counter_fails_the_build(
    tmp_path: Path, old: str, new: str, named: str
) -> None:
    """The failure names the member, the element and its attributes other than the row counter."""
    assert_refused(tmp_path, {FIRST: changed(member(row()), old, new)}, f'{FIRST}: ', named)


@pytest.mark.parametrize(
    'broken',
    [
        pytest.param(member(bare_row('stray\n<LONGNAME>a</LONGNAME>')), id='text-before-a-child'),
        pytest.param(member(bare_row('<LONGNAME>a</LONGNAME>stray\n')), id='text-after-a-child'),
        pytest.param(member(bare_row(), '<Form><PUBLICID>1</PUBLICID></Form>\n'), id='not-a-data-element'),
        pytest.param(f'<FormsList>\n{bare_row()}</FormsList>', id='another-root'),
        pytest.param(HEAD + 'stray\n' + bare_row() + TAIL, id='text-before-the-first-row'),
        pytest.param(member(bare_row(), 'stray\n', bare_row('', '9002')), id='text-between-rows'),
        pytest.param(member(bare_row(), 'stray\n'), id='text-after-the-last-row'),
        pytest.param(member(bare_row('<VALUEDOMAIN>text</VALUEDOMAIN>\n')), id='a-part-that-is-text'),
    ],
)
def test_content_the_state_would_drop_fails_the_build(tmp_path: Path, broken: str) -> None:
    assert_refused(tmp_path, {FIRST: broken}, FIRST)


def test_an_element_other_than_a_data_element_among_the_rows_fails_the_build(tmp_path: Path) -> None:
    """Given an element among the rows that holds a valid key, then only its tag tells it from a data element: the
    build fails rather than write it as one."""
    other = '<Form>\n<PUBLICID>9002</PUBLICID>\n<VERSION>1</VERSION>\n</Form>\n'

    assert_refused(tmp_path, {FIRST: member(bare_row(), other)}, f'{FIRST}: a Form among the rows')


def test_an_empty_row_fails_the_build_naming_its_member(tmp_path: Path) -> None:
    """A row without elements has no key, so it is named by a question mark."""
    expected = f'{FIRST} (data element ?): a data element that holds no elements'

    assert_refused(tmp_path, {FIRST: member('<DataElement num="1"/>\n')}, expected)


@pytest.mark.parametrize('empty', ['<DataElementsList/>', '<DataElementsList>\n</DataElementsList>'])
def test_a_member_without_rows_adds_none(tmp_path: Path, empty: str) -> None:
    """Given a member whose root holds no rows beside one with a row, then the build counts the other's row only."""
    built = build_members(tmp_path, {FIRST: member(bare_row()), SECOND: f'<?xml version="1.0"?>\n{empty}'})

    assert read(built / 'export.json')['counted_by_builder']['rows'] == 1
    assert [key(each) for each in jsonl(built, DATA_ELEMENTS)] == [('9001', '1')]


# --- the size of a data element ------------------------------------------------------------------------------------

# The stored line of `bare_row` with a LONGNAME, without the text of that name, written out by hand.
LINE_AROUND_THE_NAME: Final = '{"PUBLICID":"9001","VERSION":"1","LONGNAME":""}'


def named_row(name: str) -> str:
    return bare_row(f'<LONGNAME>{name}</LONGNAME>\n')


@pytest.mark.parametrize(
    'name',
    ['x' * (1_000_001 - len(LINE_AROUND_THE_NAME)), '\u00e9' * 500_000],
    ids=['one byte over', 'fewer characters than the limit but more bytes'],
)
def test_a_data_element_whose_stored_line_is_over_a_million_bytes_fails_the_build_naming_it(
    tmp_path: Path, name: str
) -> None:
    assert_refused(tmp_path, {FIRST: member(named_row(name))}, '9001@1')


def test_a_data_element_whose_stored_line_is_just_under_a_million_bytes_is_built(tmp_path: Path) -> None:
    built = build_rows(tmp_path, named_row('x' * (999_999 - len(LINE_AROUND_THE_NAME))))

    assert len((built / DATA_ELEMENTS).read_bytes()) == 999_999 + len('\n')


def test_the_size_limit_is_on_the_stored_line_not_on_the_parts_it_refers_to(tmp_path: Path) -> None:
    """Given a row whose value domain alone is over a million bytes, then the data element, which holds only a
    reference to it, is built."""
    definition = f'<PreferredDefinition>{"x" * 1_100_000}</PreferredDefinition>\n'

    built = build_rows(tmp_path, bare_row(part('VALUEDOMAIN', '5500', 'vd', definition)))

    assert [key(each) for each in jsonl(built, DATA_ELEMENTS)] == [('9001', '1')]


# --- parts ---------------------------------------------------------------------------------------------------------


def test_a_data_element_and_its_parts_refer_to_their_parts_by_id_and_version(state: Path) -> None:
    """2178126@1: each of the seven places holds `{PublicId, Version}` only, and the part is in its file."""
    element = item(state, DATA_ELEMENTS, '2178126')
    concept = item(state, CONCEPTS, '2178125')
    values = item(state, VALUE_DOMAINS, '2018550')
    domain = {'PublicId': '2008561', 'Version': '1'}

    assert element['DATAELEMENTCONCEPT'] == {'PublicId': '2178125', 'Version': '1'}
    assert element['VALUEDOMAIN'] == {'PublicId': '2018550', 'Version': '1'}
    assert concept['ObjectClass'] == {'PublicId': '7318107', 'Version': '1'}
    assert concept['Property'] == {'PublicId': '7318108', 'Version': '1'}
    assert concept['ConceptualDomain'] == values['ConceptualDomain'] == domain
    assert values['Representation'] == {'PublicId': '2233081', 'Version': '1'}
    assert [each['ClassificationScheme'] for each in element['CLASSIFICATIONSLIST']] == [
        {'PublicId': '2183535', 'Version': '1'}
    ] * 4
    assert item(state, REPRESENTATIONS, '2233081')['LongName'] == 'Date'
    assert item(state, SCHEMES, '2183535')['PreferredName'] == 'Clinical Trial Mgmt Systems'


def test_permissible_values_leave_their_value_domain_for_their_own_file(tmp_path: Path) -> None:
    """Given a value domain with a permissible value, then the value domain has no such key and keeps its other
    content, and the value's text is in the permissible values file alone."""
    values = with_values(row(), pv('sentinel-value', '5'))
    end = '</PermissibleValues>\n'

    built = build_rows(tmp_path, changed(values, end, f'{end}<Datatype>CHARACTER</Datatype>\n'))

    assert item(built, VALUE_DOMAINS, '5500')['Datatype'] == 'CHARACTER'
    assert 'PermissibleValues' not in item(built, VALUE_DOMAINS, '5500')
    assert [path.name for path in built.iterdir() if b'sentinel-value' in path.read_bytes()] == [PERMISSIBLE_VALUES]


def test_the_fixtures_permissible_values_are_in_no_item_file(state: Path) -> None:
    held = {tag for name in ITEM_FILES for each in jsonl(state, name) for tag in keys(each)}

    assert 'Datatype' in held
    assert not held & {'PermissibleValues', 'PermissibleValues_ITEM', 'VALIDVALUE'}


PART_KINDS: Final = {
    'dec': 'data element concept',
    'oc': 'object class',
    'prop': 'property',
    'cd': 'conceptual domain',
    'vd': 'value domain',
    'rep': 'representation',
    'cs': 'classification scheme',
}
PART_MARKERS: Final = list(PART_KINDS)


def test_a_classification_item_without_a_scheme_is_kept_as_it_is(tmp_path: Path) -> None:
    """Given a classification item that names no scheme, then it stays in the data element and no scheme is
    written."""
    inner = '<CLASSIFICATIONSLIST><CLASSIFICATIONSLIST_ITEM><CsiPublicId>8800</CsiPublicId>'
    built = build_rows(tmp_path, bare_row(f'{inner}</CLASSIFICATIONSLIST_ITEM></CLASSIFICATIONSLIST>\n'))

    assert item(built, DATA_ELEMENTS, '9001')['CLASSIFICATIONSLIST'] == [{'CsiPublicId': '8800'}]
    assert jsonl(built, SCHEMES) == []


@pytest.mark.parametrize('lacking', ['PublicId', 'Version'])
@pytest.mark.parametrize('marker', PART_MARKERS)
def test_a_part_without_its_id_or_version_fails_the_build(tmp_path: Path, marker: str, lacking: str) -> None:
    lines = row().splitlines(keepends=True)
    name = lines.index(f'<LongName>{marker}</LongName>\n')
    del lines[name - (2 if lacking == 'PublicId' else 1)]
    kind = PART_KINDS[marker]

    assert_refused(
        tmp_path, {FIRST: member(''.join(lines))}, f'{FIRST} (data element 9001@1): a {kind} whose {lacking} '
    )


@pytest.mark.parametrize(
    ('lacking', 'named'),
    [
        ('<PUBLICID>9001</PUBLICID>', '(data element ?@1): a data element whose PUBLICID is not a public id: None'),
        ('<VERSION>1</VERSION>', '(data element 9001@?): a data element whose VERSION is not a version number: None'),
    ],
)
def test_a_data_element_without_its_id_or_version_fails_the_build(tmp_path: Path, lacking: str, named: str) -> None:
    """The failure names the row by what of its key it has, with a question mark for what it lacks."""
    assert_refused(tmp_path, {FIRST: member(changed(bare_row(), lacking, ''))}, f'{FIRST} {named}')


@pytest.mark.parametrize(
    ('marker', 'part_id'),
    [
        ('dec', '1100'),
        ('oc', '2200'),
        ('prop', '3300'),
        ('cd', '4400'),
        ('vd', '5500'),
        ('rep', '6600'),
        ('cs', '7700'),
    ],
)
def test_two_copies_of_a_part_that_differ_fail_the_build_naming_both_places(
    tmp_path: Path, marker: str, part_id: str
) -> None:
    """Given two data elements in two members whose copies of one part differ by one trailing blank, then the failure
    names the part and both places: each member and its data element."""
    old = f'<LongName>{marker}</LongName>'
    second = row('9002').replace(old, f'<LongName>{marker} </LongName>')
    assert second != row('9002')

    assert_refused(tmp_path, {FIRST: member(row()), SECOND: member(second)}, part_id, FIRST, SECOND, '9001', '9002')


ONE_VALUE: Final = (
    '<LongName>vd</LongName><PermissibleValues><PermissibleValues_ITEM><VALIDVALUE>x</VALIDVALUE>'
    + '<VMPUBLICID>5</VMPUBLICID><VMVERSION>1</VMVERSION></PermissibleValues_ITEM></PermissibleValues>'
)


@pytest.mark.parametrize(
    ('old', 'new'),
    [
        pytest.param('<LongName>vd</LongName>', '<LongName>vd</LongName><Origin>x</Origin>', id='one-more-element'),
        pytest.param('<LongName>vd</LongName>', ONE_VALUE, id='permissible-values-only'),
        pytest.param('<PublicId>2200</PublicId>', '<PublicId>2201</PublicId>', id='another-part-of-a-part'),
    ],
)
def test_copies_differing_in_anything_they_hold_fail_the_build(tmp_path: Path, old: str, new: str) -> None:
    """A difference in permissible values counts although they are written apart from their value domain (#30, "How
    copies are compared")."""
    assert_refused(tmp_path, {FIRST: member(row(), changed(row('9002'), old, new))}, '9001', '9002')


def test_the_two_conceptual_domain_places_are_compared_with_each_other(tmp_path: Path) -> None:
    """The concept's conceptual domain and the value domain's share one file, so the same id and version with
    different content in one row fails."""
    text = row()
    start = text.rindex('<LongName>cd</LongName>')
    differing = text[:start] + '<LongName>other</LongName>' + text[start + len('<LongName>cd</LongName>') :]

    assert_refused(tmp_path, {FIRST: member(differing)}, '4400', FIRST, '9001')


@pytest.mark.parametrize(
    ('old', 'new'),
    [
        pytest.param('<LONGNAME>element</LONGNAME>', '<LONGNAME>element </LONGNAME>', id='own-text'),
        pytest.param('<CsiPublicId>8800</CsiPublicId>', '<CsiPublicId>8801</CsiPublicId>', id='inline-item'),
        pytest.param('<PublicId>5500</PublicId>', '<PublicId>5501</PublicId>', id='refers-to-another-part'),
    ],
)
def test_two_rows_of_one_data_element_that_differ_fail_the_build_naming_both_places(
    tmp_path: Path, old: str, new: str
) -> None:
    assert_refused(tmp_path, {FIRST: member(row()), SECOND: member(changed(row(), old, new))}, '9001', FIRST, SECOND)


def test_copies_differing_only_in_indentation_the_row_counter_and_empty_elements_are_one(tmp_path: Path) -> None:
    again = changed(row(num=77), '<LongName>vd</LongName>\n', '    <LongName>vd</LongName>\n<Origin/>\n')

    built = build_members(tmp_path, {FIRST: member(row()), SECOND: member(again)})

    assert [len(jsonl(built, name)) for name in ITEM_FILES] == [1] * len(ITEM_FILES)


def test_one_id_in_two_versions_or_two_kinds_is_not_a_repeat(tmp_path: Path) -> None:
    """Given an object class and a property with one id and version, and a value domain in two versions, then each
    has its own row."""
    second = changed(
        row('9002', ids={'oc': '4242', 'prop': '4242'}),
        '<Version>1</Version>\n<LongName>vd<',
        '<Version>2</Version>\n<LongName>vd<',
    )

    built = build_rows(tmp_path, row(ids={'oc': '4242', 'prop': '4242'}), second)

    assert [key(each) for each in jsonl(built, OBJECT_CLASSES)] == [('4242', '1')]
    assert [key(each) for each in jsonl(built, PROPERTIES)] == [('4242', '1')]
    assert [key(each) for each in jsonl(built, VALUE_DOMAINS)] == [('5500', '1'), ('5500', '2')]


# --- order, keys and bytes -----------------------------------------------------------------------------------------


def versioned_row(public_id: str, version: str) -> str:
    """A row whose data element and every part have this id and version."""
    text = row(public_id, version, ids=dict.fromkeys(PART_MARKERS, public_id))
    return text.replace('<Version>1</Version>', f'<Version>{version}</Version>')


def test_every_file_is_sorted_by_id_as_a_number_then_version_as_numbers(tmp_path: Path) -> None:
    """Given ids of different lengths and versions 2, 2.4, 2.31 and 10, then every file lists 999 before 1000 before
    20000, and 999's versions as 2, 2.4, 2.31, 10 (not as text, and not as decimal fractions)."""
    given = [('20000', '1'), ('999', '10'), ('999', '2.31'), ('1000', '1'), ('999', '2'), ('999', '2.4')]

    built = build_rows(tmp_path, *(versioned_row(*pair) for pair in given))

    expected = [('999', '2'), ('999', '2.4'), ('999', '2.31'), ('999', '10'), ('1000', '1'), ('20000', '1')]
    assert {name: [key(each) for each in jsonl(built, name)] for name in ITEM_FILES} == dict.fromkeys(
        ITEM_FILES, expected
    )


BAD_VERSIONS: Final = ['', 'a', '1.x', '-1', '1 ', '1..2', '.', '1.2.3', '12345', '1.12345']


@pytest.mark.parametrize(
    ('public_id', 'version'),
    [
        *(
            pytest.param(bad, '1', id=f'id-{bad!r}')
            for bad in ['', '12a', '1.5', '-1', ' 12', '²', '012', '12345678901']
        ),
        *(pytest.param('12', bad, id=f'version-{bad!r}') for bad in BAD_VERSIONS),
    ],
)
@pytest.mark.parametrize('place', ['data-element', 'part'])
def test_an_id_or_version_that_no_route_could_address_fails_the_build(
    tmp_path: Path, place: str, public_id: str, version: str
) -> None:
    text = bare_row(public_id=public_id, version=version)
    names = ('PUBLICID', 'VERSION')
    if place == 'part':
        text = bare_row(f'<VALUEDOMAIN><PublicId>{public_id}</PublicId><Version>{version}</Version></VALUEDOMAIN>\n')
        names = ('PublicId', 'Version')
    kind = 'value domain' if place == 'part' else 'data element'

    assert_refused(
        tmp_path, {FIRST: member(text)}, f'{FIRST} (data element ', f'a {kind} whose {names[version != "1"]} is'
    )


def test_each_line_is_compact_utf_8_json_with_a_line_feed(tmp_path: Path) -> None:
    """Given the fixture's kinds of line and a non-ASCII name, then each line is compact JSON with the character as
    UTF-8, not as an escape, ended by a line feed."""
    built = build_rows(tmp_path, changed(row(), '>vd<', '>Zuñi 𠀋<'))

    assert 'Zuñi 𠀋'.encode() in (built / VALUE_DOMAINS).read_bytes()
    for name in ITEM_FILES:
        for line in (built / name).read_bytes().splitlines(keepends=True):
            expected = json.dumps(json.loads(line), ensure_ascii=False, separators=(',', ':')) + '\n'
            assert line == expected.encode('utf-8'), name


def test_the_command_run_twice_writes_byte_identical_states(tmp_path: Path) -> None:
    """Given the documented command run twice, under different string hash seeds (so an order taken from a set would
    show), then every file has the same bytes."""
    source = fixture_zip(tmp_path)

    command = [sys.executable, '-c', 'import sys, oncospec.cli; sys.exit(oncospec.cli.main())', 'build', 'cadsr']

    for seed in ('1', '2'):
        done = subprocess.run(  # noqa: S603 - the interpreter running the tests, on this repository's command
            [*command, str(source), str(tmp_path / seed)],
            env={**os.environ, 'PYTHONHASHSEED': seed},
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, done.stderr

    first, second = ({p.name: p.read_bytes() for p in (tmp_path / seed).iterdir()} for seed in ('1', '2'))
    assert sorted(first) == STATE_FILES
    assert first == second


def test_a_member_is_read_row_by_row_not_held_in_memory(tmp_path: Path) -> None:
    """Given 20 MB of rows of one data element, then the build's peak of traced memory is under a quarter of that."""
    repeated = bare_row(f'<PREFERREDDEFINITION>{"x" * 2000}</PREFERREDDEFINITION>\n')
    text = member(repeated * 10_000)
    source = write_zip(tmp_path, {FIRST: text})
    size = len(text)
    del text

    tracemalloc.start()
    try:
        build(source, tmp_path / 'state')
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()

    assert size > 20 * 1000 * 1000
    assert peak < size // 4
    assert read(tmp_path / 'state' / 'export.json')['counted_by_builder']['rows'] == 10_000


# --- member names and sources --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    'name',
    [
        'export.xml',
        'readme.txt',
        'cde_xml_20260701193858.xml',
        'cde_xml_2026070119385_1.xml',
        'cde_xml_20260701193858_x.xml',
        'cde_xml_20260701193858_1.xml.bak',
        'old_cde_xml_20260701193858_1.xml',
        'sub/cde_xml_20260701193858_1.xml',
    ],
)
def test_a_member_name_not_of_the_exports_form_fails_the_build(tmp_path: Path, name: str) -> None:
    """Beside a good member, so that the member is not passed over."""
    assert_refused(tmp_path, {SECOND: member(bare_row()), name: member(bare_row())}, name)


def test_a_zip_without_members_fails_the_build(tmp_path: Path) -> None:
    assert_refused(tmp_path, {}, 'the export holds no members')


@pytest.mark.parametrize(
    'data',
    [
        pytest.param(member(bare_row())[: -len(TAIL) - 5], id='truncated'),
        pytest.param(
            changed(member(bare_row()), '<DataElementsList>', '<!DOCTYPE d [<!ENTITY e "x">]>\n<DataElementsList>'),
            id='entity-declaration',
        ),
    ],
)
def test_a_member_that_cannot_be_parsed_safely_fails_the_build_naming_it(tmp_path: Path, data: str) -> None:
    assert_refused(tmp_path, {FIRST: member(bare_row()), SECOND: data}, SECOND)


@pytest.mark.parametrize('kind', ['missing', 'not-a-zip', 'damaged-member', 'damaged-compressed-data'])
def test_a_source_that_cannot_be_read_is_a_build_error_naming_it(tmp_path: Path, kind: str) -> None:
    source = tmp_path / 'export.zip'
    if kind == 'not-a-zip':
        _ = source.write_bytes(b'<html>not found</html>')
    if kind == 'damaged-member':
        with zipfile.ZipFile(source, 'w', zipfile.ZIP_STORED) as archive:
            archive.writestr(FIRST, member(bare_row('<LONGNAME>sound</LONGNAME>\n')))
        _ = source.write_bytes(source.read_bytes().replace(b'sound', b'spoil'))
    if kind == 'damaged-compressed-data':
        # The deflate stream starts after the 30-byte local header and the name; 0xff opens a block of the
        # reserved type 3, so the stream is invalid however the rest reads (zlib.error, not a zip error).
        data = bytearray(write_zip(tmp_path, {FIRST: member(bare_row())}).read_bytes())
        data[30 + len(FIRST)] = 0xFF
        _ = source.write_bytes(bytes(data))

    with pytest.raises(BuildError) as refusal:
        build(source, tmp_path / 'state')

    assert 'export.zip' in str(refusal.value) or FIRST in str(refusal.value)
    assert not (tmp_path / 'state').exists()


# --- the state directory -------------------------------------------------------------------------------------------


def test_an_empty_or_absent_state_directory_is_filled(tmp_path: Path) -> None:
    source = write_zip(tmp_path, {FIRST: member(row())})
    (tmp_path / 'empty').mkdir()

    build(source, tmp_path / 'empty')
    build(source, tmp_path / 'absent' / 'states' / 'cadsr')

    assert sorted(p.name for p in (tmp_path / 'empty').iterdir()) == STATE_FILES
    assert sorted(p.name for p in (tmp_path / 'absent' / 'states' / 'cadsr').iterdir()) == STATE_FILES


def test_a_successful_build_leaves_only_the_state_beside_the_source(tmp_path: Path) -> None:
    _ = build_rows(tmp_path, row())

    assert sorted(p.name for p in tmp_path.iterdir()) == ['export.zip', 'state']


def test_the_state_is_written_beside_its_target_not_in_the_system_temporary_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a system temporary directory that cannot be used (it may be another filesystem, from which a rename
    fails), then the state is still built."""
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path / 'no-such-temporary-directory'))

    built = build_rows(tmp_path, row())

    assert sorted(p.name for p in built.iterdir()) == STATE_FILES


@pytest.mark.parametrize('held', ['manifest.json', 'notes.txt'])
def test_a_state_directory_holding_a_file_is_refused_and_left_as_it_was(tmp_path: Path, held: str) -> None:
    target = tmp_path / 'state'
    target.mkdir()
    _ = (target / held).write_bytes(b'mine')
    source = write_zip(tmp_path, {FIRST: member(row())})

    with pytest.raises(BuildError, match='not empty'):
        build(source, target)

    assert {p.name: p.read_bytes() for p in target.iterdir()} == {held: b'mine'}


def test_a_state_path_that_is_a_file_is_refused_and_left_as_it_was(tmp_path: Path) -> None:
    target = tmp_path / 'state'
    _ = target.write_bytes(b'mine')
    source = write_zip(tmp_path, {FIRST: member(row())})

    with pytest.raises(BuildError, match='state'):
        build(source, target)

    assert target.read_bytes() == b'mine'


def test_a_refused_build_leaves_a_given_empty_state_directory_empty(tmp_path: Path) -> None:
    target = tmp_path / 'state'
    target.mkdir()
    source = write_zip(tmp_path, {FIRST: member(row()), SECOND: member(changed(row(), '>element<', '>other<'))})

    with pytest.raises(BuildError):
        build(source, target)

    assert target.is_dir()
    assert not any(target.iterdir())


def test_a_write_that_fails_part_way_leaves_no_state(tmp_path: Path) -> None:
    """Given a file-size limit that the first large output file exceeds (the operating system's, so it holds for any
    way of writing), then the build fails and nothing is left behind."""
    source = fixture_zip(tmp_path)
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    previous = signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (4096, hard))
    try:
        with pytest.raises((OSError, BuildError)):
            build(source, tmp_path / 'state')
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
        _ = signal.signal(signal.SIGXFSZ, previous)

    assert [p.name for p in tmp_path.iterdir()] == ['export.zip']


# --- the command ---------------------------------------------------------------------------------------------------


def test_the_command_builds_the_state_and_returns_zero(tmp_path: Path) -> None:
    target = tmp_path / 'state'

    assert main(['build', 'cadsr', str(fixture_zip(tmp_path)), str(target)]) == 0

    lines = (target / DATA_ELEMENTS).read_text(encoding='utf-8').splitlines()
    assert Counter(json.loads(line)['PUBLICID'] for line in lines)['2178126'] == 2
    assert len(lines) == 36


def test_the_command_gives_a_refusal_as_one_reason_line_on_stderr_and_returns_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = write_zip(tmp_path, {'export.xml': member(row())})
    target = tmp_path / 'state'

    assert main(['build', 'cadsr', str(source), str(target)]) == 1

    error = capsys.readouterr().err
    assert len(error.strip().splitlines()) == 1
    assert 'export.xml' in error
    assert not target.exists()


# --- permissible values, value meanings and concept usage ----------------------------------------------------------

PV_TAGS: Final = ['VALIDVALUE', 'PVBEGINDATE', 'PVENDDATE', 'VMPUBLICID', 'VMVERSION']
MEANING_TAGS: Final = [
    'VMPUBLICID',
    'VMVERSION',
    'VALUEMEANING',
    'MEANINGDESCRIPTION',
    'MEANINGCONCEPTS',
    'MEANINGCONCEPTORIGIN',
    'MEANINGCONCEPTDISPLAYORDER',
]
NCIT: Final = 'NCI Thesaurus'
UNEQUAL: Final = {'limits': ['unequal-lists']}
NO_LIMITS: Final[list[str]] = []


def elements(fields: Mapping[str, str]) -> str:
    return ''.join(f'<{tag}>{text}</{tag}>\n' for tag, text in fields.items())


def pv(value: str, meaning_id: str, version: str = '1', **fields: str) -> str:
    """One permissible value of `value` whose value meaning is `meaning_id`@`version`; `fields` are more elements."""
    own = {'VALIDVALUE': value, **fields, 'VMPUBLICID': meaning_id, 'VMVERSION': version}
    return f'<PermissibleValues_ITEM>\n{elements(own)}</PermissibleValues_ITEM>\n'


def coded(codes: str, origins: str | None = None, display: str | None = None) -> dict[str, str]:
    """The three concept lists of a value meaning, those given."""
    lists = {'MEANINGCONCEPTS': codes, 'MEANINGCONCEPTORIGIN': origins, 'MEANINGCONCEPTDISPLAYORDER': display}
    return {tag: text for tag, text in lists.items() if text is not None}


def with_values(text: str, *values: str) -> str:
    """The row `text` whose value domain holds the permissible values."""
    held = f'<PermissibleValues>\n{"".join(values)}</PermissibleValues>\n'
    return changed(text, '<LongName>vd</LongName>\n', f'<LongName>vd</LongName>\n{held}')


def with_concepts(text: str, marker: str, *concepts: Mapping[str, str]) -> str:
    """The row `text` whose part `marker` holds the concept details."""
    held = ''.join(f'<ConceptDetails_ITEM>\n{elements(each)}</ConceptDetails_ITEM>\n' for each in concepts)
    old = f'<LongName>{marker}</LongName>\n'
    return changed(text, old, f'{old}<ConceptDetails>\n{held}</ConceptDetails>\n')


def use(code: str, role: str, held: str, element: str, *, ncit: bool, **more: str | list[str]) -> dict[str, object]:
    """One concept usage line; `held` (the item) and `element` (the data element) are `<id>@<version>`."""
    pairs = {'item': held.split('@'), 'data_element': element.split('@')}
    return {'code': code, 'role': role, **pairs, 'ncit': ncit, **more}


def plain(code: str, role: str, held: str, element: str, display: str) -> dict[str, object]:
    """The line of an NCI Thesaurus concept of an object class, property or representation; display order 0 is the
    primary one."""
    primary = 'Yes' if display == '0' else 'No'
    fields = {'origin': NCIT, 'evs_source': 'NCI_CONCEPT_CODE', 'primary': primary, 'display_order': display}
    return use(code, role, held, element, ncit=True, **fields)


def spoken(code: str, held: str, element: str, display: str, *limits: str) -> dict[str, object]:
    """The line of a value meaning's token: with the NCI Thesaurus origin unless a limit says it has none."""
    fields: dict[str, str | list[str]] = {'display_order': display}
    if 'no-origin' not in limits:
        fields['origin'] = NCIT
    if limits:
        fields['limits'] = list(limits)
    return use(code, 'value meaning', held, element, ncit=set(limits) <= {'unequal-lists'}, **fields)


def token(code: str, origin: str | None = None, display: str | None = None, *limits: str) -> dict[str, object]:
    """One entry of `parsed_by_builder`'s concepts."""
    found: dict[str, object] = {'code': code, 'origin': origin, 'display_order': display, 'limits': list(limits)}
    return {name: held for name, held in found.items() if held}


def usage_order(line: Mapping[str, Any]) -> tuple[object, ...]:
    element, held = (order((line[name][0], line[name][1])) for name in ('data_element', 'item'))
    return line['code'], line['role'], element, held, int(line.get('display_order', -1))


def meaning_key(line: Mapping[str, Any]) -> tuple[str, str]:
    return line['VMPUBLICID'], line['VMVERSION']


def meaning(state: Path, public_id: str) -> dict[str, Any]:
    [found] = [each for each in jsonl(state, VALUE_MEANINGS) if meaning_key(each) == (public_id, '1')]
    return found


def uses_of(state: Path, element: str) -> list[dict[str, Any]]:
    return [each for each in jsonl(state, CONCEPT_USAGE) if each['data_element'][0] == element]


def source_values() -> list[tuple[tuple[str, str], Element]]:
    """(value domain, permissible value) for every value of each distinct value domain of the fixture, the domains
    by the numbers of their id and version, the values in the export's order."""
    domains = {
        (each.findtext('PublicId') or '', each.findtext('Version') or ''): each
        for found in source_rows()
        for each in found.findall('VALUEDOMAIN')
    }
    return [
        (domain, value)
        for domain in sorted(domains, key=order)
        for value in domains[domain].findall('PermissibleValues/PermissibleValues_ITEM')
    ]


def held_texts(element: Element, tags: list[str]) -> dict[str, str]:
    return {tag: text for tag in tags if (text := element.findtext(tag)) is not None and text.strip()}


def test_the_fixtures_permissible_values_are_one_line_each_by_value_domain_then_the_exports_order(
    state: Path,
) -> None:
    """Given the fixture, then each line is one permissible value of a distinct value domain with the five fields that
    are its own, those that are not empty, and its value domain; none of its value meaning's fields."""
    expected = [
        {**held_texts(value, PV_TAGS), 'value_domain': {'PublicId': domain[0], 'Version': domain[1]}}
        for domain, value in source_values()
    ]

    assert len(expected) == 112
    assert jsonl(state, PERMISSIBLE_VALUES) == expected


def test_a_valid_value_repeated_with_another_meaning_is_kept(state: Path) -> None:
    """2984136@1: `Organ improvement` stands twice in its value domain, with two value meanings."""
    held = [
        each['VMPUBLICID']
        for each in jsonl(state, PERMISSIBLE_VALUES)
        if each['value_domain']['PublicId'] == '2984132' and each['VALIDVALUE'] == 'Organ improvement'
    ]

    assert held == ['2984133', '2984134']


def test_permissible_values_are_sorted_by_value_domain_numbers_and_keep_their_order_within_one(
    tmp_path: Path,
) -> None:
    """Given value domains given out of order, each with its values not in alphabetical order, then they are listed by
    the numbers of id and version, and each domain's values as the export has them."""

    def element(number: int, public_id: str, version: str) -> str:
        text = with_values(row(str(number), ids={'vd': public_id}), pv('b', '5'), pv('a', '6'))
        at = f'<PublicId>{public_id}</PublicId>\n<Version>'
        return changed(text, f'{at}1<', f'{at}{version}<')

    domains = [('20000', '1'), ('999', '10'), ('999', '2.31'), ('1000', '1'), ('999', '2.4')]

    built = build_rows(tmp_path, *(element(number, *pair) for number, pair in enumerate(domains, start=1)))

    expected = [('999', '2.4'), ('999', '2.31'), ('999', '10'), ('1000', '1'), ('20000', '1')]
    assert [(key(each['value_domain']), each['VALIDVALUE']) for each in jsonl(built, PERMISSIBLE_VALUES)] == [
        (domain, value) for domain in expected for value in ('b', 'a')
    ]


def test_one_valid_value_or_one_meaning_repeated_alone_is_not_a_repeated_pair(tmp_path: Path) -> None:
    """Given one valid value with two meanings and with two versions of one meaning, and one meaning under two valid
    values, then every permissible value is kept."""
    values = [pv('x', '5'), pv('x', '6'), pv('x', '5', '2'), pv('y', '5')]

    lines = jsonl(build_rows(tmp_path, with_values(row(), *values)), PERMISSIBLE_VALUES)

    assert [(each['VALIDVALUE'], each['VMPUBLICID'], each['VMVERSION']) for each in lines] == [
        ('x', '5', '1'),
        ('x', '6', '1'),
        ('x', '5', '2'),
        ('y', '5', '1'),
    ]


@pytest.mark.parametrize(
    'again',
    [
        pytest.param(pv('x', '5'), id='the-same'),
        pytest.param(pv('x', '5', PVENDDATE='2020-01-01'), id='another-end-date'),
    ],
)
def test_a_value_domain_that_holds_a_value_and_meaning_twice_fails_the_build(tmp_path: Path, again: str) -> None:
    """The failure names the member and the value domain, whatever else the two values differ in."""
    twice = with_values(row('9002', ids={'vd': '5501'}), pv('x', '5'), pv('y', '6'), again)

    held = "value domain 5501@1 holds the permissible value 'x' with value meaning 5@1 twice"

    assert_refused(tmp_path, {FIRST: member(row()), SECOND: member(twice)}, f'{SECOND} (data element 9002@1): {held}')


@pytest.mark.parametrize(('lacking', 'held'), [('VMPUBLICID', '5'), ('VMVERSION', '1')])
def test_a_permissible_value_without_its_meanings_id_or_version_fails_the_build(
    tmp_path: Path, lacking: str, held: str
) -> None:
    """A value meaning is keyed like any part, so one without its key cannot be written."""
    value = changed(pv('x', '5'), f'<{lacking}>{held}</{lacking}>\n', '')

    assert_refused(tmp_path, {FIRST: member(with_values(row(), value))}, FIRST, '9001', 'value meaning', lacking)


def test_the_fixtures_value_meanings_are_one_line_each_with_their_fields_as_given(state: Path) -> None:
    """Given the fixture, then each distinct (VMPUBLICID, VMVERSION) has one line, sorted by the numbers, with its
    seven fields as written; only the builder's reading stands beside them, for those that have concept codes."""
    expected = {
        (value.findtext('VMPUBLICID') or '', value.findtext('VMVERSION') or ''): held_texts(value, MEANING_TAGS)
        for _, value in source_values()
    }

    lines = jsonl(state, VALUE_MEANINGS)

    assert len(expected) == 110
    assert [meaning_key(each) for each in lines] == sorted(expected, key=order)
    for line in lines:
        fields = expected[meaning_key(line)]
        assert {tag: text for tag, text in line.items() if tag != 'parsed_by_builder'} == fields
        assert ('parsed_by_builder' in line) == ('MEANINGCONCEPTS' in fields), meaning_key(line)


def test_a_value_meaning_shared_by_value_domains_is_one_line_though_its_values_differ(tmp_path: Path) -> None:
    """Given two value domains whose permissible values differ in value and date but not in their value meaning, then
    there is one value meaning and two permissible values; versions of one id are two, sorted by the numbers."""
    first = with_values(row(), pv('x', '5', '10', VALUEMEANING='ten'), pv('z', '5', '2.4', VALUEMEANING='two'))
    second = with_values(row('9002', ids={'vd': '5501'}), pv('y', '5', '10', VALUEMEANING='ten', PVBEGINDATE='2020'))

    built = build_rows(tmp_path, first, second)

    assert [(meaning_key(each), each['VALUEMEANING']) for each in jsonl(built, VALUE_MEANINGS)] == [
        (('5', '2.4'), 'two'),
        (('5', '10'), 'ten'),
    ]
    assert len(jsonl(built, PERMISSIBLE_VALUES)) == 3


@pytest.mark.parametrize(
    ('tag', 'text'),
    [
        *(pytest.param(tag, 'C1 ', id=tag) for tag in MEANING_TAGS[2:]),
        pytest.param('VALUEMEANING', None, id='one-without-a-field'),
    ],
)
def test_two_copies_of_a_value_meaning_that_differ_fail_the_build_naming_both_places(
    tmp_path: Path, tag: str, text: str | None
) -> None:
    """Given two value domains whose copies of one value meaning differ by one trailing blank of one field, or in
    holding a field at all, then the failure names the value meaning and both places."""
    fields = dict.fromkeys(MEANING_TAGS[2:], 'C1')
    other = {name: held for name, held in {**fields, tag: text}.items() if held is not None}
    first = with_values(row(), pv('x', '424242', **fields))
    second = with_values(row('9002', ids={'vd': '5501'}), pv('x', '424242', **other))

    assert_refused(tmp_path, {FIRST: member(first), SECOND: member(second)}, '424242', FIRST, SECOND, '9001', '9002')


@pytest.mark.parametrize(
    ('lists', 'expected'),
    [
        pytest.param(
            coded(' C1 ,C2,  C3 ', f'{NCIT}, NCI Metathesaurus, {NCIT} ', '2, 0, 1'),
            {'concepts': [token('C1', NCIT, '2'), token('C2', 'NCI Metathesaurus', '0'), token('C3', NCIT, '1')]},
            id='paired-by-place-with-spaces-removed',
        ),
        pytest.param(
            coded('CL024863, C25662, C98275, C25476', f'{NCIT}, {NCIT}, {NCIT}', '0, 1, 2, 3'),
            {
                'concepts': [
                    token('CL024863', None, '0', 'no-origin'),
                    token('C25662', NCIT, '1'),
                    token('C98275', NCIT, '2'),
                    token('C25476', NCIT, '3'),
                ],
                **UNEQUAL,
            },
            id='an-origin-missing-not-at-the-end',
        ),
        pytest.param(
            coded('C1, C2', display='0, 1'),
            {'concepts': [token('C1', None, '0', 'no-origin'), token('C2', None, '1', 'no-origin')], **UNEQUAL},
            id='no-origin-list',
        ),
        pytest.param(
            coded('C1', f'{NCIT}, {NCIT}', '0'),
            {'concepts': [token('C1', None, '0', 'no-origin')], **UNEQUAL},
            id='more-origins-than-codes',
        ),
        pytest.param(
            coded('C1, C2', f'{NCIT}, {NCIT}', '0'),
            {'concepts': [token('C1', NCIT), token('C2', NCIT)], **UNEQUAL},
            id='fewer-display-orders-than-codes',
        ),
        pytest.param(
            coded('C1, C45255::22', f'{NCIT}, {NCIT}', '0, 1'),
            {'concepts': [token('C1', NCIT, '0'), token('C45255::22', NCIT, '1', 'compound')]},
            id='compound-passed-through',
        ),
        pytest.param(
            coded('C45255::22', display='0'),
            {'concepts': [token('C45255::22', None, '0', 'no-origin', 'compound')], **UNEQUAL},
            id='compound-without-origin',
        ),
    ],
)
def test_the_builders_reading_of_a_value_meanings_concept_lists(
    tmp_path: Path, lists: dict[str, str], expected: dict[str, object]
) -> None:
    """A token takes the origin and the display order at its place only from a list of the codes' length (but for the
    origins of D52); the three lists themselves are kept as given."""
    built = build_rows(tmp_path, with_values(row(), pv('x', '5', **lists)))

    assert meaning(built, '5') == {'VMPUBLICID': '5', 'VMVERSION': '1', **lists, 'parsed_by_builder': expected}


def test_a_value_meaning_without_codes_has_no_reading_and_no_usage_or_limit(tmp_path: Path) -> None:
    """Given an origin and a display order list but no codes, then they are kept, and nothing is read from them."""
    lists = {'MEANINGCONCEPTORIGIN': NCIT, 'MEANINGCONCEPTDISPLAYORDER': '0'}

    built = build_rows(tmp_path, with_values(row(), pv('x', '5', **lists)))

    assert meaning(built, '5') == {'VMPUBLICID': '5', 'VMVERSION': '1', **lists}
    assert jsonl(built, CONCEPT_USAGE) == []
    assert read(built / 'export.json')['counted_by_builder']['limits'] == {
        'unequal-lists': 0,
        'no-origin': 0,
        'compound': 0,
        'other-source': 0,
    }


@pytest.mark.parametrize(
    ('public_id', 'expected'),
    [
        pytest.param(
            '2565934',
            {'concepts': [token('CL024863', None, '0', 'no-origin')], **UNEQUAL},
            id='2007106-without-origin-list',
        ),
        pytest.param(
            '6132805',
            {
                'concepts': [token('C32705', NCIT, '0'), token('C0449788', None, '1', 'no-origin')],
                **UNEQUAL,
            },
            id='6132685-one-origin-for-two-codes',
        ),
        pytest.param(
            '6769009',
            {
                'concepts': [
                    token('C29848', NCIT, '0'),
                    token('C45255::10', NCIT, '1', 'compound'),
                    token('C61583', NCIT, '2'),
                ]
            },
            id='6762857-compound',
        ),
    ],
)
def test_the_fixtures_limit_cases_are_read_as_such(state: Path, public_id: str, expected: dict[str, object]) -> None:
    assert meaning(state, public_id)['parsed_by_builder'] == expected


@pytest.mark.parametrize(
    ('element', 'expected'),
    [
        pytest.param(
            '6762857',
            [
                plain('C15220', 'property', '2554159@1', '6762857@1', '1'),
                plain('C25150', 'property', '2554159@1', '6762857@1', '0'),
                plain('C25190', 'object class', '2236731@1', '6762857@1', '0'),
                plain('C25712', 'representation', '2414933@1', '6762857@1', '0'),
                spoken('C29848', '6769009@1', '6762857@1', '0'),
                spoken('C29848', '6769010@1', '6762857@1', '0'),
                spoken('C45255::10', '6769009@1', '6762857@1', '1', 'compound'),
                spoken('C45255::10', '6769010@1', '6762857@1', '1', 'compound'),
                spoken('C61583', '6769009@1', '6762857@1', '2'),
                spoken('C61585', '6769010@1', '6762857@1', '2'),
            ],
            id='all-four-roles-and-compound',
        ),
        pytest.param(
            '6132685',
            [
                spoken('C0449788', '6132805@1', '6132685@1', '1', 'no-origin', 'unequal-lists'),
                plain('C19157', 'object class', '2177026@1', '6132685@1', '0'),
                plain('C25284', 'representation', '6132806@1', '6132685@1', '0'),
                plain('C25452', 'property', '2177590@1', '6132685@1', '0'),
                plain('C25453', 'representation', '6132806@1', '6132685@1', '2'),
                plain('C25480', 'representation', '6132806@1', '6132685@1', '1'),
                spoken('C32705', '6132805@1', '6132685@1', '0', 'unequal-lists'),
                spoken('C43320', '6132682@1', '6132685@1', '0'),
                spoken('C48660', '5043360@1', '6132685@1', '0'),
            ],
            id='unequal-lists',
        ),
        pytest.param(
            '16318830',
            [
                plain('C25685', 'property', '2738805@1', '16318830@1', '0'),
                plain('C25685', 'representation', '2390957@1', '16318830@1', '0'),
                use(
                    'C86041',
                    'object class',
                    '5236230@1',
                    '16318830@1',
                    ncit=True,
                    origin=NCIT,
                    evs_source='CTCAE_CODE',
                    primary='Yes',
                    display_order='0',
                    limits=['other-source'],
                ),
            ],
            id='nci-thesaurus-origin-with-ctcae-source',
        ),
    ],
)
def test_the_concept_usage_of_a_fixture_data_element(
    state: Path, element: str, expected: list[dict[str, object]]
) -> None:
    assert uses_of(state, element) == expected


def test_a_concept_without_an_origin_is_listed_without_one(state: Path) -> None:
    """2184859@1: its property's concept has a CUI and no origin."""
    fields = {'evs_source': 'UMLS_CUI', 'primary': 'Yes', 'display_order': '0'}

    assert [each for each in uses_of(state, '2184859') if each['code'] == 'C0020997'] == [
        use('C0020997', 'property', '2187654@1', '2184859@1', ncit=False, **fields)
    ]


def test_the_fixtures_concept_usage_has_each_use_once_in_order(state: Path) -> None:
    """Given the fixture, then 457 lines: 46 of object classes, 46 of properties, 50 of representations and 315 of
    value meanings, none twice, sorted by code, role, data element, item and display order (ids, versions and the
    display order as numbers)."""
    lines = jsonl(state, CONCEPT_USAGE)

    assert Counter(each['role'] for each in lines) == {
        'object class': 46,
        'property': 46,
        'representation': 50,
        'value meaning': 315,
    }
    assert len({json.dumps(each, sort_keys=True) for each in lines}) == 457
    assert lines == sorted(lines, key=usage_order)


def test_concept_usage_is_sorted_by_code_role_data_element_item_and_display_order(tmp_path: Path) -> None:
    """Given uses that differ in one of the five alone, then code and role sort as text, the data element, the item
    and the display order as numbers."""
    twice = [{'PREFERRED_NAME': 'C10', 'DISPLAY_ORDER': number} for number in ('10', '2')]
    lists = coded('C10')
    values = [pv('a', '1000', **lists), pv('b', '999', '2.31', **lists), pv('c', '999', **lists)]

    def element(public_id: str, version: str) -> str:
        text = with_concepts(row(public_id, version), 'oc', *twice)
        text = with_concepts(text, 'prop', {'PREFERRED_NAME': 'C10'})
        text = with_concepts(text, 'rep', {'PREFERRED_NAME': 'C2'})
        return with_values(text, *values)

    built = build_rows(tmp_path, element('1000', '1'), element('999', '2.31'), element('999', '2.4'))

    elements_in_order = [['999', '2.4'], ['999', '2.31'], ['1000', '1']]
    meanings_in_order = [['999', '1'], ['999', '2.31'], ['1000', '1']]
    expected = [
        *(('C10', 'object class', de, ['2200', '1'], shown) for de in elements_in_order for shown in ('2', '10')),
        *(('C10', 'property', de, ['3300', '1'], None) for de in elements_in_order),
        *(('C10', 'value meaning', de, held, None) for de in elements_in_order for held in meanings_in_order),
        *(('C2', 'representation', de, ['6600', '1'], None) for de in elements_in_order),
    ]
    assert [
        (each['code'], each['role'], each['data_element'], each['item'], each.get('display_order'))
        for each in jsonl(built, CONCEPT_USAGE)
    ] == expected


def test_a_use_two_permissible_values_give_twice_is_one_line_and_each_data_element_has_its_own(
    tmp_path: Path,
) -> None:
    """Given a value domain with two permissible values of one value meaning, shared by two data elements, then each
    data element uses the concept once."""
    lists = coded('C1', NCIT, '0')
    values = [pv('x', '5', **lists), pv('y', '5', **lists)]

    built = build_rows(tmp_path, with_values(row(), *values), with_values(row('9002'), *values))

    assert jsonl(built, CONCEPT_USAGE) == [spoken('C1', '5@1', '9001@1', '0'), spoken('C1', '5@1', '9002@1', '0')]


@pytest.mark.parametrize(
    ('code', 'origin', 'ncit', 'limits'),
    [
        pytest.param('C1', NCIT, True, NO_LIMITS, id='nci-thesaurus'),
        pytest.param('C0439112', NCIT, True, NO_LIMITS, id='cui-form-labelled-nci-thesaurus'),
        pytest.param('C45255::22', NCIT, False, ['compound'], id='compound'),
        pytest.param('Exemption', NCIT, False, NO_LIMITS, id='free-text'),
        pytest.param('C1', 'CTCAE', True, NO_LIMITS, id='ctcae'),
        pytest.param('C45255::22', 'CTCAE', False, ['compound'], id='ctcae-compound'),
        pytest.param('C1', 'NCI Metathesaurus', False, NO_LIMITS, id='another-origin'),
        pytest.param('C1', 'ctcae', False, NO_LIMITS, id='another-spelling'),
        pytest.param('C1', None, False, ['no-origin', 'unequal-lists'], id='no-origin'),
    ],
)
def test_a_value_meanings_concept_is_ncit_by_its_origin_only_with_a_standalone_code(
    tmp_path: Path, code: str, origin: str | None, ncit: bool, limits: list[str]
) -> None:
    built = build_rows(tmp_path, with_values(row(), pv('x', '5', **coded(code, origin, '0'))))

    [line] = jsonl(built, CONCEPT_USAGE)

    assert (line['code'], line.get('origin'), line['ncit'], line.get('limits', [])) == (code, origin, ncit, limits)
    assert not {'primary', 'evs_source'} & set(line)


@pytest.mark.parametrize(
    ('source', 'origin', 'ncit', 'limits'),
    [
        pytest.param('NCI_CONCEPT_CODE', NCIT, True, NO_LIMITS, id='both'),
        pytest.param('CTCAE_CODE', NCIT, True, ['other-source'], id='ctcae-source'),
        pytest.param('RADLEX_CODE', NCIT, True, ['other-source'], id='radlex-source'),
        pytest.param('UMLS_CUI', NCIT, True, ['other-source'], id='umls-source'),
        pytest.param(None, NCIT, True, ['other-source'], id='no-source'),
        pytest.param('NCI_CONCEPT_CODE', 'NCI Metathesaurus', False, NO_LIMITS, id='another-origin'),
        pytest.param('CTCAE_CODE', 'CTCAE', True, ['other-source'], id='ctcae-origin-and-source'),
        pytest.param('NCI_CONCEPT_CODE', 'CTCAE', True, NO_LIMITS, id='ctcae-origin'),
        pytest.param('RADLEX_CODE', 'RadLex', False, NO_LIMITS, id='another-origin-and-source'),
        pytest.param('NCI_CONCEPT_CODE', None, False, NO_LIMITS, id='no-origin'),
        pytest.param(None, None, False, NO_LIMITS, id='neither'),
    ],
)
def test_a_structured_concept_is_ncit_by_its_origin_and_another_source_is_a_limit(
    tmp_path: Path, source: str | None, origin: str | None, ncit: bool, limits: list[str]
) -> None:
    """Given a standalone code, then its use is `ncit` exactly where its origin is NCI Thesaurus or CTCAE (D52),
    keeps the source as written, and has the limit `other-source`, counted, where an NCIt reference names no or another
    source."""
    given = {name: held for name, held in {'origin': origin, 'evs_source': source}.items() if held is not None}
    fields = {'PREFERRED_NAME': 'C1', **{name.upper(): held for name, held in given.items()}}

    built = build_rows(tmp_path, with_concepts(row(), 'oc', fields), with_concepts(row('9002'), 'oc', fields))

    more = {'limits': limits} if limits else {}
    assert jsonl(built, CONCEPT_USAGE) == [
        use('C1', 'object class', '2200@1', each, ncit=ncit, **given, **more) for each in ('9001@1', '9002@1')
    ]
    assert read(built / 'export.json')['counted_by_builder']['limits']['other-source'] == len(limits)


@pytest.mark.parametrize('beyond', [0, 1], ids=['at the bound', 'one more'])
def test_an_id_with_more_versions_than_the_contract_lists_is_refused(tmp_path: Path, beyond: int) -> None:
    """Given one data element with as many versions as the contract's list may hold, or one more, when the export is
    built, then the first is built whole and the second refused by its id and the bound."""
    schemas = cast('dict[str, Any]', contract.document()['components'])['schemas']
    most = cast('int', schemas['DataElementVersions']['properties']['versions']['maxItems'])
    rows = [bare_row(version=str(number)) for number in range(1, most + beyond + 1)]

    if beyond:
        with pytest.raises(BuildError, match=f'9001: more than {most} versions'):
            _ = build_rows(tmp_path, *rows, bare_row(public_id='9002'))
    else:
        assert len(jsonl(build_rows(tmp_path, *rows, bare_row(public_id='9002')), DATA_ELEMENTS)) == most + 1


def _with_codes(kind: str, codes: list[str]) -> str:
    """A row whose value meaning, or whose object class, holds a concept of each of `codes`."""
    if kind == 'value meaning':
        return with_values(row(), pv('1', '6100', **coded(','.join(codes))))
    return with_concepts(row(), 'oc', *({'PREFERRED_NAME': code, 'ORIGIN': NCIT} for code in codes))


@pytest.mark.parametrize('kind', ['value meaning', 'object class'])
def test_an_item_with_more_concepts_than_the_contract_lists_is_refused(tmp_path: Path, kind: str) -> None:
    """Given a value meaning, or an object class, with as many concepts as the contract lets a meaning hold, then it is
    built whole; with one more the build fails, naming the item and the bound."""
    schemas = cast('dict[str, Any]', contract.document()['components'])['schemas']
    most = cast('int', schemas['ValueMeaning']['properties']['concepts']['maxItems'])
    codes = [f'C{number}' for number in range(1, most + 2)]
    whole, more = tmp_path / 'whole', tmp_path / 'more'
    whole.mkdir()
    more.mkdir()

    held = [each['code'] for each in jsonl(build_rows(whole, _with_codes(kind, codes[:-1])), CONCEPT_USAGE)]
    with pytest.raises(BuildError, match=f'{kind} [0-9]+@1.*more than {most} concepts'):
        _ = build_rows(more, _with_codes(kind, codes))

    assert set(codes[:-1]) <= set(held)


@pytest.mark.parametrize('kind', ['oc', 'prop'])
def test_concepts_that_the_filter_of_a_group_could_not_name_are_refused(tmp_path: Path, kind: str) -> None:
    """Given an object class or a property with a code that holds the sign which joins codes in the filter, or with
    codes that are longer together than the filter may be, then the build fails, naming the item; at the filter's
    longest it is built."""
    parameters = cast('dict[str, Any]', contract.document()['components'])['parameters']
    most = cast('int', parameters['groupConcepts']['schema']['maxLength'])

    def built(name: str, *codes: str) -> Path:
        (tmp_path / name).mkdir()
        concepts = [{'PREFERRED_NAME': code, 'ORIGIN': 'CTCAE'} for code in codes]
        return build_rows(tmp_path / name, with_concepts(row(), kind, *concepts))

    _ = built('longest', 'C1', 'x' * (most - 3))
    with pytest.raises(BuildError, match=r"[0-9]+@1: the code 'X\|Y'"):
        _ = built('joined', 'C1', 'X|Y')
    with pytest.raises(BuildError, match=f'[0-9]+@1: .*longer than {most} characters'):
        _ = built('longer', 'C1', 'x' * (most - 2))


@pytest.mark.parametrize(
    ('written', 'source', 'expected'),
    [
        pytest.param('C25244 ', 'NCI_CONCEPT_CODE', ('C25244', True, NO_LIMITS), id='trailing-space'),
        pytest.param(' \n C25244', 'NCI_CONCEPT_CODE', ('C25244', True, NO_LIMITS), id='leading-space-and-line-break'),
        pytest.param('C25244 ', 'CTCAE_CODE', ('C25244', True, ['other-source']), id='padded-from-another-source'),
        pytest.param('C45255::24', 'NCI_CONCEPT_CODE', ('C45255::24', False, ['compound']), id='compound'),
        pytest.param('C45255::24 ', 'NCI_CONCEPT_CODE', ('C45255::24', False, ['compound']), id='padded-compound'),
        pytest.param('C45255::24', 'CTCAE_CODE', ('C45255::24', False, ['compound']), id='compound-of-another-source'),
        pytest.param('Exemption', 'NCI_CONCEPT_CODE', ('Exemption', False, NO_LIMITS), id='free-text'),
        pytest.param(
            'Cytarabine', 'NCI_CONCEPT_CODE', ('Cytarabine', False, NO_LIMITS), id='free-text-starting-with-c'
        ),
        pytest.param('C25244X', 'NCI_CONCEPT_CODE', ('C25244X', False, NO_LIMITS), id='text-after-the-digits'),
    ],
)
def test_a_structured_concept_is_ncit_only_with_a_standalone_code(
    tmp_path: Path, written: str, source: str, expected: tuple[str, bool, list[str]]
) -> None:
    """Given a concept with the NCI Thesaurus origin, then its use has the code trimmed, is `ncit` only for `C` and
    digits alone, and has the limit `compound` for a compound code, and `other-source` only as an NCIt reference;
    the builder counts the limits the use has."""
    code, ncit, limits = expected
    fields = {'PREFERRED_NAME': written, 'ORIGIN': NCIT, 'EVS_SOURCE': source}
    more: dict[str, str | list[str]] = {'origin': NCIT, 'evs_source': source}
    if limits:
        more['limits'] = limits

    built = build_rows(tmp_path, with_concepts(row(), 'oc', fields))

    assert jsonl(built, CONCEPT_USAGE) == [use(code, 'object class', '2200@1', '9001@1', ncit=ncit, **more)]
    counted = read(built / 'export.json')['counted_by_builder']['limits']
    assert {limit: count for limit, count in counted.items() if count} == dict.fromkeys(limits, 1)


def test_every_role_reads_its_code_alone_while_its_item_keeps_the_exports_text(tmp_path: Path) -> None:
    """Given a padded code in an object class, a compound one in a property and free text in a representation, each
    used by two data elements, then every use follows the standalone rule, each item holds the export's text, and
    the compound concept is counted once, as a value meaning's token is, however many data elements use it."""
    written = {'oc': 'C25244 ', 'prop': 'C45255::24', 'rep': 'Exemption'}
    given = {'ORIGIN': NCIT, 'EVS_SOURCE': 'NCI_CONCEPT_CODE'}

    def element(public_id: str) -> str:
        text = row(public_id)
        for marker, code in written.items():
            text = with_concepts(text, marker, {'PREFERRED_NAME': code, **given})
        return text

    built = build_rows(tmp_path, element('9001'), element('9002'))

    fields: dict[str, str] = {'origin': NCIT, 'evs_source': 'NCI_CONCEPT_CODE'}
    elements_used = ('9001@1', '9002@1')
    assert jsonl(built, CONCEPT_USAGE) == [
        *(use('C25244', 'object class', '2200@1', each, ncit=True, **fields) for each in elements_used),
        *(
            use('C45255::24', 'property', '3300@1', each, ncit=False, **fields, limits=['compound'])
            for each in elements_used
        ),
        *(use('Exemption', 'representation', '6600@1', each, ncit=False, **fields) for each in elements_used),
    ]
    items = [(OBJECT_CLASSES, '2200'), (PROPERTIES, '3300'), (REPRESENTATIONS, '6600')]
    held = [item(built, name, public_id)['ConceptDetails'][0]['PREFERRED_NAME'] for name, public_id in items]
    assert held == list(written.values())
    counted = read(built / 'export.json')['counted_by_builder']
    assert counted['limits'] == {'unequal-lists': 0, 'no-origin': 0, 'compound': 1, 'other-source': 0}


def test_the_counts_are_over_distinct_value_meanings_and_their_tokens(tmp_path: Path) -> None:
    """Given a value meaning of two tokens without origin that stands three times in two value domains, and a compound
    one, then its lists and each of its tokens are counted once, beside each file's lines."""
    shared = coded('C1, C2', display='0, 1')
    compound = coded('C45255::22', NCIT, '0')
    first = with_values(row(), pv('x', '5', **shared), pv('y', '5', **shared))
    second = with_values(row('9002', ids={'vd': '5501'}), pv('x', '5', **shared), pv('z', '6', **compound))

    counted = read(build_rows(tmp_path, first, second) / 'export.json')['counted_by_builder']

    assert (counted['items'][PERMISSIBLE_VALUES], counted['items'][VALUE_MEANINGS]) == (4, 2)
    assert counted['concept_usage'] == 5
    assert counted['limits'] == {'unequal-lists': 1, 'no-origin': 2, 'compound': 1, 'other-source': 0}


@pytest.mark.parametrize(
    ('values', 'named'),
    [
        pytest.param('<PermissibleValues><X>1</X></PermissibleValues>\n', 'not a list', id='values-not-a-list'),
        pytest.param(
            '<PermissibleValues><PermissibleValues_ITEM>x</PermissibleValues_ITEM></PermissibleValues>\n',
            'a permissible value that holds no elements',
            id='a-value-that-is-text',
        ),
    ],
)
def test_permissible_values_the_state_cannot_hold_fail_the_build(tmp_path: Path, values: str, named: str) -> None:
    text = changed(row(), '<LongName>vd</LongName>\n', f'<LongName>vd</LongName>\n{values}')

    assert_refused(tmp_path, {FIRST: member(text)}, f'{FIRST} (data element 9001@1): ', named)


def test_a_concept_list_that_is_not_text_fails_the_build(tmp_path: Path) -> None:
    value = changed(pv('x', '5'), '<VMPUBLICID>', '<MEANINGCONCEPTS><A>C1</A></MEANINGCONCEPTS>\n<VMPUBLICID>')

    assert_refused(
        tmp_path, {FIRST: member(with_values(row(), value))}, 'value meaning 5@1: MEANINGCONCEPTS is not text'
    )


@pytest.mark.parametrize(
    ('marker', 'concepts', 'named'),
    [
        pytest.param(
            'oc',
            '<ConceptDetails_ITEM>\n<LONG_NAME>uncoded</LONG_NAME>\n</ConceptDetails_ITEM>\n',
            'object class 2200@1 holds a concept item without a code',
            id='an-item-without-a-code',
        ),
        pytest.param(
            'prop',
            '<ConceptDetails_ITEM>text</ConceptDetails_ITEM>\n',
            'property 3300@1 holds a concept item without a code',
            id='an-item-that-is-text',
        ),
        pytest.param(
            'rep',
            '<X>1</X>\n',
            'representation 6600@1 holds ConceptDetails that are not a list of concept items',
            id='not-a-list',
        ),
    ],
)
def test_a_concept_item_concept_usage_could_not_list_fails_the_build(
    tmp_path: Path, marker: str, concepts: str, named: str
) -> None:
    """A concept item without a code, or concept details that are no list of items, would be in their part but in no
    use, so B6 and S4 would miss them without saying so: the build names the part instead."""
    old = f'<LongName>{marker}</LongName>\n'
    text = changed(row(), old, f'{old}<ConceptDetails>\n{concepts}</ConceptDetails>\n')

    assert_refused(tmp_path, {FIRST: member(text)}, f'{FIRST} (data element 9001@1): {named}')


@pytest.mark.parametrize('codes', ['C1,,C2', 'C1,', ','])
def test_a_concept_list_with_an_empty_code_fails_the_build(tmp_path: Path, codes: str) -> None:
    """An empty code could be neither listed nor looked up, so the build names the value meaning instead."""
    count = codes.count(',') + 1
    lists = coded(codes, ', '.join([NCIT] * count), ', '.join(str(each) for each in range(count)))
    value = pv('x', '5', **lists)

    assert_refused(
        tmp_path, {FIRST: member(with_values(row(), value))}, 'value meaning 5@1: an empty code in MEANINGCONCEPTS'
    )


@pytest.mark.parametrize('marker', ['element', 'rep'])
def test_permissible_values_outside_a_value_domain_stay_where_the_export_has_them(tmp_path: Path, marker: str) -> None:
    """Given permissible values under a data element or a representation, then they stay inline there, written whole,
    and are no value domain's."""
    values = f'<PermissibleValues>\n{pv("a", "5")}</PermissibleValues>\n'
    old = '<LONGNAME>element</LONGNAME>\n' if marker == 'element' else '<LongName>rep</LongName>\n'

    built = build_rows(tmp_path, changed(row(), old, f'{old}{values}'))

    holder = item(built, DATA_ELEMENTS, '9001') if marker == 'element' else item(built, REPRESENTATIONS, '6600')
    assert holder['PermissibleValues'] == [{'VALIDVALUE': 'a', 'VMPUBLICID': '5', 'VMVERSION': '1'}]
    assert jsonl(built, PERMISSIBLE_VALUES) == []
    assert jsonl(built, VALUE_MEANINGS) == []


def test_a_use_without_a_display_order_is_listed_before_those_with_one(tmp_path: Path) -> None:
    """Given one code twice in an object class, once with display order 1 and once without, then the use without one
    comes first, as an absent order sorts before any number."""
    text = with_concepts(row(), 'oc', {'PREFERRED_NAME': 'C1', 'DISPLAY_ORDER': '1'}, {'PREFERRED_NAME': 'C1'})

    lines = jsonl(build_rows(tmp_path, text), CONCEPT_USAGE)

    assert [line.get('display_order') for line in lines] == [None, '1']


def test_an_export_without_a_data_element_is_refused(tmp_path: Path) -> None:
    """Given an export whose every member is well formed and holds no data element, then no state is published: a state
    of it would answer that nothing exists."""
    assert_refused(tmp_path, {FIRST: member(), SECOND: member()}, 'no data element')


def _held(tag: str, value: int) -> str:
    """The inside of a data element that carries the `value`th value of the kind `tag`; a context's values differ in
    their version alone."""
    if tag == 'CONTEXT':
        return f'<CONTEXTNAME>C</CONTEXTNAME>\n<CONTEXTVERSION>{value}</CONTEXTVERSION>\n'
    if tag == 'CLASSIFICATIONSLIST':
        scheme = part('ClassificationScheme', str(30_000 + value), 'cs')
        return f'<{tag}>\n<{tag}_ITEM>\n{scheme}</{tag}_ITEM>\n</{tag}>\n'
    return f'<{tag}>value {value}</{tag}>\n'


@pytest.mark.parametrize(
    ('tag', 'kind'),
    [
        ('CONTEXT', 'context'),
        ('WORKFLOWSTATUS', 'workflow status'),
        ('REGISTRATIONSTATUS', 'registration status'),
        ('CLASSIFICATIONSLIST', 'classification scheme'),
    ],
)
def test_an_export_with_more_than_a_thousand_values_of_a_list_is_refused_naming_the_kind_and_the_number(
    tmp_path: Path, tag: str, kind: str
) -> None:
    """B7's lists are not paged, so the build bounds them as it does NCIt's closed lists (D35); that 1,000 are taken is
    held in test_service_registry_lists.py."""
    rows = [bare_row(_held(tag, value), str(20_000 + value)) for value in range(1, 1002)]

    assert_refused(tmp_path, {FIRST: member(*rows)}, kind, '1001')


@pytest.mark.parametrize('tag', ['CONTEXTNAME', 'WORKFLOWSTATUS', 'REGISTRATIONSTATUS'])
def test_an_export_whose_own_value_is_the_word_none_is_refused(tmp_path: Path, tag: str) -> None:
    """The filters ask by `none` for the data elements without a value, so as a value it would mean two things (D55)."""
    other, row = bare_row(f'<{tag}>None</{tag}>\n', '20001'), bare_row(f'<{tag}>none</{tag}>\n', '20002')

    assert_refused(tmp_path, {FIRST: member(other, row)}, "'none'")
    assert len(jsonl(build_rows(tmp_path, other), 'data_elements.jsonl')) == 1


def test_a_data_element_without_a_value_is_none_of_the_thousand(tmp_path: Path) -> None:
    rows = [bare_row(_held('WORKFLOWSTATUS', value), str(20_000 + value)) for value in range(1, 1001)]

    lines = jsonl(build_rows(tmp_path, *rows, bare_row('', '30000')), 'data_elements.jsonl')

    assert len(lines) == 1001


@pytest.mark.parametrize(
    ('tag', 'kind'),
    [
        ('CONTEXTNAME', 'context'),
        ('CONTEXTVERSION', 'context'),
        ('WORKFLOWSTATUS', 'workflow status'),
        ('REGISTRATIONSTATUS', 'registration status'),
    ],
)
def test_a_listed_value_that_is_not_text_is_refused_naming_the_data_element(
    tmp_path: Path, tag: str, kind: str
) -> None:
    row = bare_row(f'<{tag}><Name>RELEASED</Name></{tag}>\n', '20001')

    assert_refused(tmp_path, {FIRST: member(row)}, 'data element 20001@1', f'{kind} is not text')


def test_a_list_of_statuses_is_refused(tmp_path: Path) -> None:
    items = ''.join(f'<WORKFLOWSTATUS_ITEM>{status}</WORKFLOWSTATUS_ITEM>\n' for status in ('RELEASED', 'DRAFT NEW'))
    row = bare_row(f'<WORKFLOWSTATUS>\n{items}</WORKFLOWSTATUS>\n', '20001')

    assert_refused(tmp_path, {FIRST: member(row)}, 'data element 20001@1', 'is not text')


@pytest.mark.parametrize('held', ['just text', '<CLASSIFICATIONSLIST_ITEM/><Note>beside</Note>'])
def test_classifications_that_are_no_list_are_refused(tmp_path: Path, held: str) -> None:
    row = bare_row(f'<CLASSIFICATIONSLIST>{held}</CLASSIFICATIONSLIST>\n', '20001')

    assert_refused(tmp_path, {FIRST: member(row)}, 'data element', 'not a list of classification items')


def test_a_classification_item_that_is_text_is_refused(tmp_path: Path) -> None:
    items = '<CLASSIFICATIONSLIST_ITEM>x</CLASSIFICATIONSLIST_ITEM>'
    row = bare_row(f'<CLASSIFICATIONSLIST>{items}</CLASSIFICATIONSLIST>\n', '20001')

    assert_refused(tmp_path, {FIRST: member(row)}, 'data element', 'a classification item that holds no elements')


@pytest.mark.parametrize('tag', ['PreferredName', 'ContextName', 'ContextVersion'])
def test_a_classification_scheme_whose_name_or_context_is_not_text_is_refused(tmp_path: Path, tag: str) -> None:
    """The service lists the three as text, and would else show the elements themselves as the scheme's name."""
    scheme = f'<PublicId>1</PublicId><Version>1</Version><{tag}><Label>N</Label></{tag}>'
    items = (
        f'<CLASSIFICATIONSLIST_ITEM><ClassificationScheme>{scheme}</ClassificationScheme></CLASSIFICATIONSLIST_ITEM>'
    )
    row = bare_row(f'<CLASSIFICATIONSLIST>{items}</CLASSIFICATIONSLIST>\n', '20001')

    assert_refused(tmp_path, {FIRST: member(row)}, 'classification scheme 1@1', f'its {tag} is not text')


def test_the_bound_on_schemes_is_on_those_of_the_data_elements(tmp_path: Path) -> None:
    """Given 1,001 schemes of value domains and none of a data element, then the export is built: no list serves
    them."""
    rows = [
        bare_row(
            f'<VALUEDOMAIN>\n{part_key(value)}{_held("CLASSIFICATIONSLIST", value)}</VALUEDOMAIN>\n',
            str(20_000 + value),
        )
        for value in range(1, 1002)
    ]

    assert len(jsonl(build_rows(tmp_path, *rows), 'classification_schemes.jsonl')) == 1001


def part_key(value: int) -> str:
    return f'<PublicId>{40_000 + value}</PublicId>\n<Version>1</Version>\n'
