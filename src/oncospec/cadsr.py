"""Build a caDSR registry content state from the public caDSR XML export (`releasedCDEsXML-OD.zip`).

`build(source, state_dir)` writes a format-1 state (`FORMAT`, issues #30 and #31) into a new directory:

- `data_elements.jsonl`, `data_element_concepts.jsonl`, `value_domains.jsonl`, `object_classes.jsonl`,
  `properties.jsonl`, `representations.jsonl`, `conceptual_domains.jsonl` (those of data element concepts and of
  value domains), `classification_schemes.jsonl` and `value_meanings.jsonl`: one line per distinct item, keyed by its
  public id and version, sorted by the id as a number and the version as its numbers. A value meaning with concept
  codes also holds `parsed_by_builder`: its codes, each with the origin and display order at its place when that list
  has the codes' length, the limits `no-origin` and `compound` per code and `unequal-lists` for the lists;
- `permissible_values.jsonl`: each value domain's permissible values, without their value meanings' fields, with
  `value_domain`, sorted by value domain and within one in the export's order;
- `concept_usage.jsonl`, precomputed: one line per distinct use of a concept by a data element, through its object
  class, property, representation or a value meaning of its value domain, with `ncit` true only for a reference this
  project checks against NCIt;
- `export.json`: the members' names, unpacked sizes and SHA-256, and the builder's own counts;
- `manifest.json`: its format, the registry and version, the source zip's name, size and SHA-256, and the SHA-256
  of each file above.

The version is the day the member names carry (`cde_xml_<yyyymmdd><hhmmss>_<n>.xml`), as `yyyy-mm-dd`.

Each item is converted with the export's own element names as keys, renaming nothing. A leaf is its text, as the XML
parser reports it; an element holding no value (empty, blank, or holding only such elements) is absent. An element
whose children are all `<its tag>_ITEM` is an array in the export's order; any other is an object. A part (a data
element concept, a value domain, an object class, a property, a conceptual domain, a representation, a classification
scheme) is written once, and where it stands its parent holds `{"PublicId", "Version"}`. Every copy of a part, and
every row of a repeated data element, must equal the first after conversion; so must every copy of a value meaning.
A value domain may not hold one valid value with one value meaning twice. Derivation components stay inline.

It fails with `BuildError` rather than drop or invent content: an attribute other than a row's `num`, a repeated tag
in an object, text beside elements, an element other than the rows, an id or version that is not numeric, a part
without its key, differing copies, or a member name not of the export's form. Members are read as a stream.
"""

from collections import Counter
from dataclasses import dataclass
from dataclasses import field
import hashlib
import re
from typing import TYPE_CHECKING
from typing import cast
from xml.etree.ElementTree import ParseError
import zipfile
import zlib

from defusedxml import DefusedXmlException
from defusedxml import ElementTree

from oncospec.states import BuildError
from oncospec.states import check_target
from oncospec.states import json_line
from oncospec.states import publishing
from oncospec.states import write_lines

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path
    from typing import IO
    from xml.etree.ElementTree import Element

FORMAT = 1
"""The manifest format this builder writes; a loader names the formats it reads."""

type Json = str | list[Json] | dict[str, Json]
type Use = dict[str, object]  # a line of concept usage
type Readings = dict[tuple[str, str], dict[str, Json]]  # the builder's reading of each value meaning with codes

_MEMBER = re.compile(r'cde_xml_(?P<year>[0-9]{4})(?P<month>[0-9]{2})(?P<day>[0-9]{2})[0-9]{6}_[0-9]+\.xml')
_ID = re.compile(r'[0-9]+')
_VERSION = re.compile(r'[0-9]+(?:\.[0-9]+)*')
_ROOT = 'DataElementsList'
_IN_ROOT = 1  # the depth of an ended row: inside the root
_ROW = 'DataElement'
_ROW_KEY = ('PUBLICID', 'VERSION')
_PART_KEY = ('PublicId', 'Version')
_FILES = {
    'data element': 'data_elements.jsonl',
    'data element concept': 'data_element_concepts.jsonl',
    'value domain': 'value_domains.jsonl',
    'object class': 'object_classes.jsonl',
    'property': 'properties.jsonl',
    'representation': 'representations.jsonl',
    'conceptual domain': 'conceptual_domains.jsonl',
    'classification scheme': 'classification_schemes.jsonl',
    'value meaning': 'value_meanings.jsonl',
}
_KEYS = {'data element': _ROW_KEY, 'value meaning': ('VMPUBLICID', 'VMVERSION')}
# The parts each kind holds, by the tag they stand under.
_PARTS = {
    'data element': {'DATAELEMENTCONCEPT': 'data element concept', 'VALUEDOMAIN': 'value domain'},
    'data element concept': {
        'ObjectClass': 'object class',
        'Property': 'property',
        'ConceptualDomain': 'conceptual domain',
    },
    'value domain': {'ConceptualDomain': 'conceptual domain', 'Representation': 'representation'},
}
_SCHEMES = ('CLASSIFICATIONSLIST', 'ClassificationScheme')
_VALUES = 'PermissibleValues'  # a value domain's, written to their own file
_VALUES_FILE = 'permissible_values.jsonl'
_USAGE_FILE = 'concept_usage.jsonl'
# A permissible value's elements that belong to its value meaning, beside the meaning's key.
_MEANING = (
    'VALUEMEANING',
    'MEANINGDESCRIPTION',
    'MEANINGCONCEPTS',
    'MEANINGCONCEPTORIGIN',
    'MEANINGCONCEPTDISPLAYORDER',
)
_LISTS = _MEANING[2:]  # the concept codes, their origins and their display orders, each joined by commas
_NCIT = 'NCI Thesaurus'
# A structured concept's fields in concept usage, by the export's tag.
_STRUCTURED = {
    'origin': 'ORIGIN',
    'evs_source': 'EVS_SOURCE',
    'primary': 'PRIMARY_FLAG_IND',
    'display_order': 'DISPLAY_ORDER',
}


@dataclass
class _Items:
    """The distinct items of each kind, each with the place it was first read, and the rows read."""

    found: dict[str, dict[tuple[str, str], tuple[dict[str, Json], str]]] = field(
        default_factory=lambda: {kind: {} for kind in _FILES}
    )
    rows: Counter[tuple[str, str]] = field(default_factory=Counter[tuple[str, str]])

    def add(self, kind: str, item: Json, place: str) -> tuple[str, str]:
        """Record `item` (its parts first) and return its key; refuse a copy that differs from the first."""
        if not isinstance(item, dict):
            raise BuildError(f'{place}: a {kind} that holds no elements')
        pair = _key(kind, item, _KEYS.get(kind, _PART_KEY), place)
        self._parts(kind, item, place)
        first = self.found[kind].setdefault(pair, (item, place))
        if first[0] != item:
            raise BuildError(f'{kind} {pair[0]}@{pair[1]} differs between {first[1]} and {place}')
        return pair

    def _reference(self, kind: str, item: Json, place: str) -> dict[str, Json]:
        public_id, version = self.add(kind, item, place)
        return {_PART_KEY[0]: public_id, _PART_KEY[1]: version}

    def _parts(self, kind: str, item: dict[str, Json], place: str) -> None:
        """Replace each part `item` holds by its reference, the schemes of its classification items included."""
        for tag, part in _PARTS.get(kind, {}).items():
            if tag in item:
                item[tag] = self._reference(part, item[tag], place)
        self._schemes(item, place)
        if _VALUES in item:
            item[_VALUES] = self._values(item, item[_VALUES], place)

    def _schemes(self, item: dict[str, Json], place: str) -> None:
        for entry in item.get(_SCHEMES[0], []):
            if isinstance(entry, dict) and _SCHEMES[1] in entry:
                entry[_SCHEMES[1]] = self._reference('classification scheme', entry[_SCHEMES[1]], place)

    def _values(self, domain: dict[str, Json], values: Json, place: str) -> list[Json]:
        """The permissible values of `domain` without their value meanings' fields, the meanings recorded; refuse a
        value and meaning held twice."""
        if not isinstance(values, list):
            raise BuildError(f'{place}: {_VALUES} that are not a list of permissible values')
        kept: list[Json] = []
        held: set[tuple[bytes, tuple[str, str]]] = set()
        for value in values:
            if not isinstance(value, dict):
                raise BuildError(f'{place}: a permissible value that holds no elements')
            names = _KEYS['value meaning']
            meaning = {tag: text for tag, text in value.items() if tag in _MEANING or tag in names}
            pair = self.add('value meaning', meaning, place)
            twice = (json_line(value.get('VALIDVALUE')), pair)
            if twice in held:
                held_twice = f'the permissible value {value.get("VALIDVALUE")!r} with value meaning {pair[0]}@{pair[1]}'
                raise BuildError(f'{place}: value domain {_label(domain, _PART_KEY)} holds {held_twice} twice')
            held.add(twice)
            kept.append({tag: text for tag, text in value.items() if tag not in _MEANING})
        return kept


def _key(kind: str, item: dict[str, Json], names: tuple[str, str], place: str) -> tuple[str, str]:
    public_id, version = item.get(names[0]), item.get(names[1])
    if not isinstance(public_id, str) or _ID.fullmatch(public_id) is None:
        raise BuildError(f'{place}: a {kind} whose {names[0]} is not a number: {public_id!r}')
    if not isinstance(version, str) or _VERSION.fullmatch(version) is None:
        raise BuildError(f'{place}: a {kind} whose {names[1]} is not a version number: {version!r}')
    return public_id, version


def _order(pair: tuple[str, str]) -> tuple[int, tuple[int, ...]]:
    return int(pair[0]), tuple(int(number) for number in pair[1].split('.'))


def _value(element: Element, where: str) -> Json | None:
    """The element converted, or None when it holds no value; refuse what the conversion would drop."""
    if element.attrib:
        raise BuildError(f'{where}: an attribute on {element.tag}: {", ".join(sorted(element.attrib))}')
    if len(element) == 0:
        return element.text if element.text is not None and element.text.strip() else None
    if (element.text or '').strip() or any((child.tail or '').strip() for child in element):
        raise BuildError(f'{where}: text beside the elements of {element.tag}')
    if all(child.tag == f'{element.tag}_ITEM' for child in element):
        items = [value for child in element if (value := _value(child, where)) is not None]
        return items or None
    return _object(element, where)


def _object(element: Element, where: str) -> dict[str, Json] | None:
    tags = [child.tag for child in element]
    repeated = sorted({tag for tag in tags if tags.count(tag) > 1})
    if repeated:
        raise BuildError(f'{where}: {element.tag} holds {", ".join(repeated)} more than once')
    values = {child.tag: _value(child, where) for child in element}
    return {tag: value for tag, value in values.items() if value is not None} or None


def _rows(handle: IO[bytes], name: str) -> Iterator[Element]:
    """The rows of one member as each is read, each removed once the next starts; refuse another root, another
    element among the rows, or text between them."""
    depth, root, previous = 0, None, None
    events = cast('Iterator[tuple[str, Element]]', ElementTree.iterparse(handle, events=('start', 'end')))
    for event, element in events:
        if event == 'start':
            depth += 1
            root = _started(element, root, previous, name)
        else:
            depth -= 1
            if depth == _IN_ROOT:
                previous = _ended(element, name)
                yield previous
    _no_text(root.text if root is not None else None, name)
    _no_text(previous.tail if previous is not None else None, name)


def _started(element: Element, root: Element | None, previous: Element | None, name: str) -> Element:
    """The root, checked when `element` is it; when `element` starts the row after `previous`, that row is checked
    for text after it and released."""
    if root is None:
        if element.tag != _ROOT or element.attrib:
            raise BuildError(f'{name}: the root is not a plain {_ROOT}')
        return element
    if previous is not None and previous in root:
        _no_text(previous.tail, name)
        root.remove(previous)
    return root


def _ended(element: Element, name: str) -> Element:
    if element.tag != _ROW:
        raise BuildError(f'{name}: a {element.tag} among the rows')
    return element


def _no_text(text: str | None, name: str) -> None:
    if (text or '').strip():
        raise BuildError(f'{name}: text between the rows')


def _read_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo, items: _Items) -> None:
    name = info.filename
    with archive.open(info) as handle:
        for row in _rows(handle, name):
            if set(row.attrib) - {'num'}:
                raise BuildError(f'{name}: an attribute on {_ROW}: {", ".join(sorted(set(row.attrib) - {"num"}))}')
            row.attrib.clear()
            value = _value(row, name)
            items.rows[items.add('data element', value or '', f'{name} (data element {_label(value)})')] += 1


def _label(value: Json | None, names: tuple[str, str] = _ROW_KEY) -> str:
    if not isinstance(value, dict):
        return '?'
    return f'{value.get(names[0], "?")}@{value.get(names[1], "?")}'


def _version(names: list[str]) -> str:
    """The day the member names carry, as `yyyy-mm-dd`; refuse a name of another form or a second day."""
    if not names:
        raise BuildError('the export holds no members')
    days: set[str] = set()
    for name in names:
        matched = _MEMBER.fullmatch(name)
        if matched is None:
            raise BuildError(f'{name}: not a member name of the export (cde_xml_<yyyymmdd><hhmmss>_<n>.xml)')
        days.add(f'{matched["year"]}-{matched["month"]}-{matched["day"]}')
        if len(days) > 1:
            raise BuildError(f'{name}: names another day than {names[0]}')
    return next(iter(days))


def _names(infos: list[zipfile.ZipInfo]) -> list[str]:
    """The member names; refuse a name held twice, since a zip reader opens only the last member of a name."""
    names = [info.filename for info in infos]
    repeated = sorted({name for name in names if names.count(name) > 1})
    if repeated:
        raise BuildError(f'{", ".join(repeated)}: the export holds two members of this name')
    return names


def _member_record(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> dict[str, object]:
    digest = hashlib.sha256()
    with archive.open(info) as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b''):
            digest.update(chunk)
    return {'name': info.filename, 'bytes': info.file_size, 'sha256': digest.hexdigest()}


def _read(source: Path) -> tuple[str, _Items, list[dict[str, object]], dict[str, object]]:
    """The version, the items, the members' records and the source's own record."""
    try:
        with source.open('rb') as file:
            digest = hashlib.file_digest(file, 'sha256').hexdigest()
            size = file.tell()
        with zipfile.ZipFile(source) as archive:
            infos = archive.infolist()
            version = _version(_names(infos))
            items = _Items()
            for info in infos:
                try:
                    _read_member(archive, info, items)
                except (ParseError, DefusedXmlException) as error:
                    raise BuildError(f'{info.filename}: not a well-formed export member: {error}') from error
            members = [_member_record(archive, info) for info in infos]
    except (OSError, EOFError, zlib.error, zipfile.BadZipFile, NotImplementedError, RuntimeError) as error:
        raise BuildError(f'{source}: not a readable export zip: {error}') from error
    return version, items, members, {'name': source.name, 'bytes': size, 'sha256': digest}


def _tokens(meaning: dict[str, Json], tag: str) -> list[str]:
    text = meaning.get(tag)
    if text is None:
        return []
    if not isinstance(text, str):
        raise BuildError(f'value meaning {_label(meaning, _KEYS["value meaning"])}: {tag} is not text')
    return [token.strip() for token in text.split(',')]


def _reading(meaning: dict[str, Json]) -> dict[str, Json] | None:
    """The builder's reading of a value meaning's concept lists, or None when it has no codes. An origin or a display
    order is paired with a code by place only when its list has the codes' length."""
    codes, origins, orders = (_tokens(meaning, tag) for tag in _LISTS)
    if not codes:
        return None
    paired = [each if len(each) == len(codes) else [''] * len(codes) for each in (origins, orders)]
    reading: dict[str, Json] = {
        'concepts': [_concept(*each) for each in zip(codes, paired[0], paired[1], strict=True)],
    }
    if len(origins) != len(codes) or len(orders) != len(codes):
        reading['limits'] = ['unequal-lists']
    return reading


def _concept(code: str, origin: str, order: str) -> dict[str, Json]:
    limits: list[Json] = [name for name, holds in (('no-origin', not origin), ('compound', ':' in code)) if holds]
    concept: dict[str, Json] = {'code': code, 'origin': origin, 'display_order': order, 'limits': limits}
    return {name: value for name, value in concept.items() if value}


def _part(items: _Items, kind: str, reference: Json | None) -> tuple[tuple[str, str], dict[str, Json]] | None:
    """The part a reference names, with its key, or None when there is no reference."""
    if not isinstance(reference, dict):
        return None
    pair = (cast('str', reference[_PART_KEY[0]]), cast('str', reference[_PART_KEY[1]]))
    return pair, items.found[kind][pair][0]


def _structured(role: str, pair: tuple[str, str], part: dict[str, Json], element: tuple[str, str]) -> Iterator[Use]:
    for concept in cast('list[Json]', part.get('ConceptDetails', [])):
        if isinstance(concept, dict) and isinstance(code := concept.get('PREFERRED_NAME'), str):
            use: Use = {'code': code, 'role': role, 'item': list(pair), 'data_element': list(element)}
            use.update({name: concept[tag] for name, tag in _STRUCTURED.items() if tag in concept})
            use['ncit'] = concept.get('EVS_SOURCE') == 'NCI_CONCEPT_CODE' and concept.get('ORIGIN') == _NCIT
            yield use


def _meant(pair: tuple[str, str], reading: dict[str, Json], element: tuple[str, str]) -> Iterator[Use]:
    for concept in cast('list[dict[str, Json]]', reading['concepts']):
        code = cast('str', concept['code'])
        use: Use = {'code': code, 'role': 'value meaning', 'item': list(pair), 'data_element': list(element)}
        use.update({name: concept[name] for name in ('origin', 'display_order') if name in concept})
        use['ncit'] = concept.get('origin') == _NCIT and ':' not in code
        limits = cast('list[Json]', concept.get('limits', [])) + cast('list[Json]', reading.get('limits', []))
        if limits:
            use['limits'] = limits
        yield use


def _uses(items: _Items, readings: Readings, element: tuple[str, str], row: dict[str, Json]) -> Iterator[Use]:
    """The concepts the data element `element` uses: those of its object class, property and representation, and
    those of the value meanings in its value domain."""
    concept = _part(items, 'data element concept', row.get('DATAELEMENTCONCEPT'))
    domain = _part(items, 'value domain', row.get('VALUEDOMAIN'))
    holders = {'object class': (concept, 'ObjectClass'), 'property': (concept, 'Property')}
    for role, (holder, tag) in (holders | {'representation': (domain, 'Representation')}).items():
        if holder is not None and (part := _part(items, role, holder[1].get(tag))) is not None:
            yield from _structured(role, *part, element)
    for value in cast('list[dict[str, str]]', domain[1].get(_VALUES, []) if domain is not None else []):
        pair = (value[_KEYS['value meaning'][0]], value[_KEYS['value meaning'][1]])
        if pair in readings:
            yield from _meant(pair, readings[pair], element)


def _usage(items: _Items, readings: Readings) -> list[bytes]:
    """One line per distinct use of a concept by a data element, sorted by code, role, data element, item and display
    order (each id and version as numbers, the display order as a number)."""
    lines: dict[bytes, tuple[object, ...]] = {}
    for element, (row, _) in items.found['data element'].items():
        for use in _uses(items, readings, element, row):
            order = use.get('display_order')
            text = order if isinstance(order, str) else ''
            item = cast('list[str]', use['item'])
            lines[json_line(use)] = (
                use['code'],
                use['role'],
                _order(element),
                _order((item[0], item[1])),
                len(text),
                text,
            )
    return sorted(lines, key=lambda line: (lines[line], line))


def _lines(kind: str, items: _Items, readings: Readings) -> Iterator[bytes]:
    for pair in sorted(items.found[kind], key=_order):
        item = {tag: value for tag, value in items.found[kind][pair][0].items() if tag != _VALUES}
        if pair in readings and kind == 'value meaning':
            item['parsed_by_builder'] = readings[pair]
        yield json_line(item)


def _permissible_values(items: _Items) -> Iterator[bytes]:
    for pair in sorted(items.found['value domain'], key=_order):
        reference: Json = {_PART_KEY[0]: pair[0], _PART_KEY[1]: pair[1]}
        for value in cast('list[dict[str, Json]]', items.found['value domain'][pair][0].get(_VALUES, [])):
            yield json_line({'value_domain': reference, **value})


def _limits(readings: Readings) -> dict[str, int]:
    concepts = [
        cast('dict[str, Json]', concept)
        for reading in readings.values()
        for concept in cast('list[Json]', reading['concepts'])
    ]
    return {
        'unequal-lists': sum(1 for reading in readings.values() if 'limits' in reading),
        'no-origin': sum(1 for concept in concepts if 'no-origin' in cast('list[Json]', concept.get('limits', []))),
        'compound': sum(1 for concept in concepts if 'compound' in cast('list[Json]', concept.get('limits', []))),
    }


def build(source: Path, state_dir: Path) -> None:
    """Build the content state of the export `source` into `state_dir`, which must not exist or be empty."""
    check_target(state_dir)
    version, items, members, record = _read(source)
    readings = {
        pair: reading
        for pair, (meaning, _) in items.found['value meaning'].items()
        if (reading := _reading(meaning)) is not None
    }
    usage = _usage(items, readings)
    counts = {
        'rows': items.rows.total(),
        'distinct_pairs': len(items.rows),
        'repeated_pairs': sum(1 for count in items.rows.values() if count > 1),
        'items': {name: len(items.found[kind]) for kind, name in _FILES.items()}
        | {
            _VALUES_FILE: sum(
                len(cast('list[Json]', item.get(_VALUES, []))) for item, _ in items.found['value domain'].values()
            )
        },
        'concept_usage': len(usage),
        'limits': _limits(readings),
    }
    export = {'members': members, 'counted_by_builder': counts}
    with publishing(state_dir) as temporary:
        files = {name: write_lines(temporary / name, _lines(kind, items, readings)) for kind, name in _FILES.items()}
        files[_VALUES_FILE] = write_lines(temporary / _VALUES_FILE, _permissible_values(items))
        files[_USAGE_FILE] = write_lines(temporary / _USAGE_FILE, usage)
        files['export.json'] = write_lines(temporary / 'export.json', [json_line(export)])
        manifest = {'format': FORMAT, 'registry': 'cadsr', 'version': version, 'source': record, 'files': files}
        _ = write_lines(temporary / 'manifest.json', [json_line(manifest)])
