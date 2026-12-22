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
import warnings
import zipfile

from defusedxml import ElementTree
import pytest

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
STATE_FILES: Final = sorted([*ITEM_FILES, 'export.json', 'manifest.json'])

# The distinct items of the fixture, counted from its XML.
FIXTURE_ITEMS: Final = {
    DATA_ELEMENTS: 33,
    CONCEPTS: 33,
    VALUE_DOMAINS: 30,
    OBJECT_CLASSES: 30,
    PROPERTIES: 31,
    REPRESENTATIONS: 23,
    CONCEPTUAL_DOMAINS: 24,
    SCHEMES: 13,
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
    """Given the fixture, then manifest.json states format 1, registry `cadsr`, the members' day, the zip's name,
    size and SHA-256, and the SHA-256 of each other file's bytes."""
    source = (tmp_path / 'export.zip').read_bytes()

    assert read(state / 'manifest.json') == {
        'format': 1,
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
    are 35 rows, 33 distinct pairs, 2 pairs that repeat and the items of each file."""
    assert read(state / 'export.json') == {
        'members': [
            {'name': path.name, 'bytes': len(path.read_bytes()), 'sha256': sha256(path.read_bytes())}
            for path in MEMBERS
        ],
        'counted_by_builder': {'rows': 35, 'distinct_pairs': 33, 'repeated_pairs': 2, 'items': FIXTURE_ITEMS},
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


def test_permissible_values_are_in_no_file(tmp_path: Path) -> None:
    """Part 1 writes none (#31 does): the value domain has no such key and keeps its other content, and a permissible
    value's text is in no file."""
    values = (
        '<PermissibleValues><PermissibleValues_ITEM><VALIDVALUE>sentinel-value</VALIDVALUE>'
        '</PermissibleValues_ITEM></PermissibleValues>\n<Datatype>CHARACTER</Datatype>'
    )

    built = build_rows(tmp_path, changed(row(), '<LongName>vd</LongName>', f'<LongName>vd</LongName>\n{values}'))

    assert item(built, VALUE_DOMAINS, '5500')['Datatype'] == 'CHARACTER'
    assert 'PermissibleValues' not in item(built, VALUE_DOMAINS, '5500')
    assert not [path.name for path in built.iterdir() if b'sentinel-value' in path.read_bytes()]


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
        ('<PUBLICID>9001</PUBLICID>', '(data element ?@1): a data element whose PUBLICID is not a number: None'),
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
    + '</PermissibleValues_ITEM></PermissibleValues>'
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
    """A difference in permissible values counts although part 1 does not write them (#30, "How copies are
    compared")."""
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


@pytest.mark.parametrize(
    ('public_id', 'version'),
    [
        *(pytest.param(bad, '1', id=f'id-{bad!r}') for bad in ['', '12a', '1.5', '-1', ' 12', '²']),
        *(pytest.param('12', bad, id=f'version-{bad!r}') for bad in ['', 'a', '1.x', '-1', '1 ', '1..2', '.']),
    ],
)
@pytest.mark.parametrize('place', ['data-element', 'part'])
def test_an_id_or_version_that_is_not_a_number_fails_the_build(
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


def test_members_naming_two_days_fail_the_build(tmp_path: Path) -> None:
    other = 'cde_xml_20260702000001_2.xml'

    assert_refused(
        tmp_path, {FIRST: member(bare_row()), other: member(bare_row())}, f'{other}: names another day than {FIRST}'
    )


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
    assert len(lines) == 33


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
