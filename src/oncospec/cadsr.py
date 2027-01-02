"""Build a caDSR registry content state from the public caDSR XML export (`releasedCDEsXML-OD.zip`).

`build(source, state_dir)` writes a format-3 state (`FORMAT`, issues #30 and #31) into a new directory:

- `data_elements.jsonl`, `data_element_concepts.jsonl`, `value_domains.jsonl`, `object_classes.jsonl`,
  `properties.jsonl`, `representations.jsonl`, `conceptual_domains.jsonl` (those of data element concepts and of
  value domains), `classification_schemes.jsonl` and `value_meanings.jsonl`: one line per distinct item, keyed by its
  public id and version, sorted by the id as a number and the version as its numbers. A value meaning with concept
  codes also holds `parsed_by_builder`: its codes, each with the origin and display order at its place when that list
  has the codes' length, the limits `no-origin` and `compound` per code and `unequal-lists` for the lists. A list of
  origins of another length, each of them NCI Thesaurus and as many as the codes of NCIt's form (`C` and digits
  without a leading zero, alone or compound), is those codes' (D52);
- `permissible_values.jsonl`: each value domain's permissible values, without their value meanings' fields, with
  `value_domain`, sorted by value domain and within one in the export's order;
- `concept_usage.jsonl`, precomputed: one line per distinct use of a concept by a data element, through its object
  class, property, representation or a value meaning of its value domain, its code trimmed, with `ncit` true only
  for a reference this project checks against NCIt (D4, D52: a standalone code, `C` and digits, labelled NCI
  Thesaurus or CTCAE),
  the limit `compound` for a compound code, and `other-source` for a structured reference to NCIt whose `EVS_SOURCE`
  is not `NCI_CONCEPT_CODE`;
- `export.json`: the members' names, unpacked sizes and SHA-256, and the builder's own counts;
- `manifest.json`: its format, the registry and version, the source zip's name, size and SHA-256, and the SHA-256
  of each file above.

The version is the day that the name of the first member carries (`cde_xml_<yyyymmdd><hhmmss>_<n>.xml`, the first by
`<n>`), as `yyyy-mm-dd`. caDSR writes the members one after another, which can take past midnight: the times of the
later members never fall and lie within 24 hours of the first. Any other times, and a name of no calendar day or of no
time of day, fail the build.

Each item is converted with the export's own element names as keys, renaming nothing. A leaf is its text, as the XML
parser reports it; an element holding no value (empty, blank, or holding only such elements) is absent. An element
whose children are all `<its tag>_ITEM` is an array in the export's order; any other is an object. A part (a data
element concept, a value domain, an object class, a property, a conceptual domain, a representation, a classification
scheme) is written once, and where it stands its parent holds `{"PublicId", "Version"}`. Every copy of a part, and
every row of a repeated data element, must equal the first after conversion; so must every copy of a value meaning.
A value domain may not hold one valid value with one value meaning twice. Derivation components stay inline.

It fails with `BuildError` rather than drop or invent content: an attribute other than a row's `num`, a repeated tag
in an object, text beside elements, an element other than the rows, an id or version that is not numeric, a part
without its key, differing copies, or a member name not of the export's form. Members are read as a stream, at most
`MAX_MEMBER_BYTES` of each and `MAX_EXPORT_BYTES` of all together, whatever the zip's header claims; the source must
be a regular file with no bytes before its first member, and each member UTF-8 without a document type declaration
(`oncospec.sources`).
"""

from collections import Counter
from dataclasses import dataclass
from dataclasses import field
from datetime import date
from datetime import datetime
from datetime import time
from datetime import timedelta
from decimal import Decimal
import hashlib
import re
from typing import TYPE_CHECKING
from typing import Final
from typing import cast
from xml.etree.ElementTree import ParseError
import zipfile
import zlib

from defusedxml import DefusedXmlException

from oncospec import contract
from oncospec import sources
from oncospec.sources import quoted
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

    from _typeshed import SupportsRead

FORMAT = 3
"""The manifest format this builder writes; a loader names the formats it reads. The files of formats 1 and 2 look the
same, but were built by the rules before D36 and D52 for which concepts refer to NCIt."""
MAX_MEMBER_BYTES = 256 * 1024 * 1024
"""The most bytes of one member read (the export of 1 July 2026: 105,100,424 at most); past it the build fails, whatever
the zip's header claims."""
MAX_EXPORT_BYTES = 4 * 1024 * 1024 * 1024
"""The most bytes of all members together read (the export of 1 July 2026: 1,318,221,540 in 14 members); past it the
build fails, whatever the zip's header claims."""

MAX_ELEMENT_BYTES = 1_000_000
"""The most bytes of one data element's line (the export of 1 July 2026: 160,820 at most), so that the service's full
view of one stays bounded; past it the build fails (D26)."""
MAX_VERSIONS = 100
"""The most versions of one data element (the export of 1 July 2026: 6 at most), so that the service's list of them
stays bounded; past it the build fails (D26)."""
MAX_CONCEPTS = 100
"""The most concepts of one value meaning, object class, property or representation (the export of 1 July 2026: 22 at
most), each of which the service looks up in a release; past it the build fails (D26)."""
MAX_JOINED = contract.max_length('groupConcepts')
"""The most characters the codes of one object class or property hold, joined by `|` (the export of 1 July 2026: 103):
as many as the filter of a group of related data elements takes; past it, or with a `|` in a code, the build fails."""

MAX_LISTED = 1000
"""The most distinct contexts, workflow statuses, registration statuses or classification schemes the data elements
carry (the export of 1 July 2026: 219 schemes at most), so that the service's lists of them, which are not paged, stay
bounded; past it the build fails (D26)."""

type Json = str | list[Json] | dict[str, Json]
type Use = dict[str, object]  # a line of concept usage

_MEMBER = re.compile(
    r'cde_xml_(?P<year>[0-9]{4})(?P<month>[0-9]{2})(?P<day>[0-9]{2})(?P<time>[0-9]{6})_(?P<number>[0-9]+)\.xml'
)
_LONGEST_RUN = timedelta(hours=24)  # from the first member's time to the last's
_ID = re.compile(contract.pattern('itemId'))  # the forms a route can address
_STANDALONE = re.compile(r'C[0-9]+')  # D4: a standalone code, the only form an NCIt reference has
_VERSION = re.compile(contract.pattern('itemVersion'))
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
# The lists the service counts over the data elements, by the tags of a value.
_LISTED = {
    'context': ('CONTEXTNAME', 'CONTEXTVERSION'),
    'workflow status': ('WORKFLOWSTATUS',),
    'registration status': ('REGISTRATIONSTATUS',),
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
NCIT_ORIGINS: Final = (_NCIT, 'CTCAE')
"""The origins that make a standalone code a reference to NCIt (D52)."""
_NCIT_FORM = re.compile(r'C[1-9][0-9]*(:.*)?', re.DOTALL)  # a code NCIt could have issued, alone or compound
_CONCEPT_ROLES = ('object class', 'property', 'representation')  # the kinds that hold concept items
_DETAILS, _CODE = 'ConceptDetails', 'PREFERRED_NAME'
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
        _ = _concepts_of(kind, pair, item, place)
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
        if kind == 'value domain' and _VALUES in item:
            item[_VALUES] = self._values(item, item[_VALUES], place)

    def _schemes(self, item: dict[str, Json], place: str) -> None:
        entries = item.get(_SCHEMES[0], [])
        if not isinstance(entries, list):
            raise BuildError(f'{place}: {_SCHEMES[0]} that is not a list of classification items')
        for entry in entries:
            if not isinstance(entry, dict):
                raise BuildError(f'{place}: a classification item that holds no elements')
            if _SCHEMES[1] in entry:
                scheme = entry[_SCHEMES[1]]
                entry[_SCHEMES[1]] = found = self._reference('classification scheme', scheme, place)
                _check_scheme(cast('dict[str, Json]', scheme), found, place)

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


def _check_scheme(scheme: dict[str, Json], found: dict[str, Json], place: str) -> None:
    """Refuse a scheme whose name or context, which the service lists as text, is none."""
    for tag in ('PreferredName', 'ContextName', 'ContextVersion'):
        if not isinstance(scheme.get(tag, ''), str):
            raise BuildError(f'{place}: classification scheme {_label(found, _PART_KEY)}: its {tag} is not text')


def _concepts_of(kind: str, pair: tuple[str, str], item: dict[str, Json], place: str) -> list[dict[str, Json]]:
    """The concept items of an object class, property or representation; refuse items concept usage could not list."""
    if kind not in _CONCEPT_ROLES or _DETAILS not in item:
        return []
    details = item[_DETAILS]
    if not isinstance(details, list):
        raise BuildError(f'{place}: {kind} {pair[0]}@{pair[1]} holds {_DETAILS} that are not a list of concept items')
    if not all(isinstance(concept, dict) and isinstance(concept.get(_CODE), str) for concept in details):
        raise BuildError(f'{place}: {kind} {pair[0]}@{pair[1]} holds a concept item without a code')
    if len(details) > MAX_CONCEPTS:
        raise BuildError(f'{place}: {kind} {pair[0]}@{pair[1]}: more than {MAX_CONCEPTS} concepts')
    concepts = cast('list[dict[str, Json]]', details)
    _check_joined({cast('str', concept[_CODE]).strip() for concept in concepts}, f'{place}: {kind} {pair[0]}@{pair[1]}')
    return concepts


def _check_joined(codes: set[str], held: str) -> None:
    """Refuse codes that the filter of a group, which joins them, could not name one by one."""
    if signs := sorted(code for code in codes if '|' in code):
        raise BuildError(f"{held}: the code {quoted(signs[0])} holds '|', which joins codes")
    if len('|'.join(codes)) > MAX_JOINED:
        raise BuildError(f'{held}: its codes are longer than {MAX_JOINED} characters')


def _key(kind: str, item: dict[str, Json], names: tuple[str, str], place: str) -> tuple[str, str]:
    public_id, version = item.get(names[0]), item.get(names[1])
    if not isinstance(public_id, str) or _ID.fullmatch(public_id) is None:
        raise BuildError(f'{place}: a {kind} whose {names[0]} is not a public id: {_quoted(public_id)}')
    if not isinstance(version, str) or _VERSION.fullmatch(version) is None:
        raise BuildError(f'{place}: a {kind} whose {names[1]} is not a version number: {_quoted(version)}')
    return public_id, version


def _quoted(value: Json | None) -> str:
    return quoted(value) if isinstance(value, str) else sources.cut(repr(value))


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


def _rows(handle: SupportsRead[bytes], name: str) -> Iterator[Element]:
    """The rows of one member as each is read, each removed once the next starts; refuse another root, another
    element among the rows, or text between them."""
    depth, root, previous = 0, None, None
    for event, element in sources.events(handle):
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


@dataclass
class _Export:
    """The export's name, and the bytes of its members read so far."""

    name: str
    read: int = 0


class _Member:
    """A member's bytes as the parser reads them, counted and hashed: past `MAX_MEMBER_BYTES`, or the export's members
    together past `MAX_EXPORT_BYTES`, BuildError. A read returns at most the bytes the bounds leave, plus one."""

    def __init__(self, handle: IO[bytes], name: str, export: _Export) -> None:
        self.handle: Final = handle
        self.name: Final = name
        self.export: Final = export
        self.size: int = 0
        self.digest: Final = hashlib.sha256()

    def read(self, size: int = -1) -> bytes:
        left = min(MAX_MEMBER_BYTES - self.size, MAX_EXPORT_BYTES - self.export.read) + 1
        data = self.handle.read(left if size < 0 else min(size, left))
        self.size += len(data)
        self.export.read += len(data)
        if self.size > MAX_MEMBER_BYTES:
            raise BuildError(f'{self.name}: longer than {MAX_MEMBER_BYTES} bytes')
        if self.export.read > MAX_EXPORT_BYTES:
            raise BuildError(f'{self.export.name}: its members together are longer than {MAX_EXPORT_BYTES} bytes')
        self.digest.update(data)
        return data

    def record(self) -> dict[str, object]:
        return {'name': self.name, 'bytes': self.size, 'sha256': self.digest.hexdigest()}


def _read_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo, items: _Items, export: _Export) -> dict[str, object]:
    """Read the member `info` into `items`, its declaration checked first; its name, size and SHA-256 as read."""
    name = info.filename
    try:
        with archive.open(info) as handle:
            sources.check_declaration(handle, name)
            member = _Member(handle, name, export)
            for row in _rows(member, name):
                _read_row(row, name, items)
    except (ParseError, DefusedXmlException) as error:
        raise BuildError(f'{name}: not a well-formed export member: {error}') from error
    return member.record()


def _read_row(row: Element, name: str, items: _Items) -> None:
    if set(row.attrib) - {'num'}:
        raise BuildError(f'{name}: an attribute on {_ROW}: {", ".join(sorted(set(row.attrib) - {"num"}))}')
    row.attrib.clear()
    value = _value(row, name)
    items.rows[items.add('data element', value or '', f'{name} (data element {_label(value)})')] += 1


def _label(value: Json | None, names: tuple[str, str] = _ROW_KEY) -> str:
    if not isinstance(value, dict):
        return '?'
    return f'{sources.cut(str(value.get(names[0], "?")))}@{sources.cut(str(value.get(names[1], "?")))}'


def export_day(names: list[str]) -> str:
    """The day of the first member, by the members' numbers, as `yyyy-mm-dd`: the export's version. Refuse a name of
    another form, of no calendar day or of no time of day, and a later member whose time falls behind the one before it
    or lies more than 24 hours after the first's."""
    if not names:
        raise BuildError('the export holds no members')
    written = sorted(_written(name) for name in names)
    _, first, first_name = written[0]
    last, before = first, first_name
    for _, when, name in written[1:]:
        if not last <= when <= first + _LONGEST_RUN:
            raise BuildError(f'{name}: not written after {before} and within 24 hours of {first_name}')
        last, before = when, name
    return first.date().isoformat()


def _written(name: str) -> tuple[Decimal, datetime, str]:
    """A member's number and the time its name carries, with the name."""
    matched = _MEMBER.fullmatch(name)
    if matched is None:
        raise BuildError(f'{quoted(name)}: not a member name of the export (cde_xml_<yyyymmdd><hhmmss>_<n>.xml)')
    written = f'{matched["year"]}-{matched["month"]}-{matched["day"]}'
    try:
        day = date(int(matched['year']), int(matched['month']), int(matched['day']))
    except ValueError as error:
        raise BuildError(f'{name}: names the day {written}, which is no calendar day') from error
    try:
        hour, minute, second = (int(matched['time'][start : start + 2]) for start in (0, 2, 4))
        at = time(hour, minute, second)
    except ValueError as error:
        raise BuildError(f'{name}: names no time of day') from error
    return Decimal(matched['number']), datetime.combine(day, at), name


def _names(infos: list[zipfile.ZipInfo]) -> list[str]:
    """The member names; refuse a name held twice, since a zip reader opens only the last member of a name."""
    names = [info.filename for info in infos]
    repeated = sorted(name for name, count in Counter(names).items() if count > 1)
    if repeated:
        raise BuildError(f'{sources.cut(", ".join(repeated))}: the export holds two members of this name')
    return names


def _read(source: Path) -> tuple[str, _Items, list[dict[str, object]], dict[str, object]]:
    """The version, the items, the members' records and the source's own record, from one open file."""
    try:
        with sources.open_regular(source) as file:
            digest = hashlib.file_digest(file, 'sha256').hexdigest()
            size = file.tell()
            _ = file.seek(0)
            sources.check_zip_start(file, source.name)
            with zipfile.ZipFile(file) as archive:
                sources.check_zip_members(archive, source.name)
                infos = archive.infolist()
                version = export_day(_names(infos))
                items, export = _Items(), _Export(source.name)
                members = [_read_member(archive, info, items, export) for info in infos]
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


@dataclass(frozen=True)
class _Concept:
    """One code of a value meaning, with the origin and display order at its place ('' for none) and its limits."""

    code: str
    origin: str
    order: str

    @property
    def limits(self) -> tuple[str, ...]:
        return tuple(name for name, holds in (('no-origin', not self.origin), ('compound', ':' in self.code)) if holds)

    def as_json(self) -> dict[str, Json]:
        limits: list[Json] = list(self.limits)
        held: dict[str, Json] = {
            'code': self.code,
            'origin': self.origin,
            'display_order': self.order,
            'limits': limits,
        }
        return {name: value for name, value in held.items() if value}


@dataclass(frozen=True)
class _Reading:
    """The builder's reading of a value meaning's three concept lists."""

    concepts: tuple[_Concept, ...]
    unequal: bool  # an origin or display order list whose length is not the codes'

    def as_json(self) -> dict[str, Json]:
        concepts: list[Json] = [concept.as_json() for concept in self.concepts]
        return {'concepts': concepts, 'limits': ['unequal-lists']} if self.unequal else {'concepts': concepts}


type Readings = dict[tuple[str, str], _Reading]


def _reading(meaning: dict[str, Json]) -> _Reading | None:
    """The reading of a value meaning's concept lists, or None when it has no codes. An origin or a display order is
    paired with a code by place only when its list has the codes' length; `_placed` says when a shorter list of origins
    is paired all the same."""
    codes, origins, orders = (_tokens(meaning, tag) for tag in _LISTS)
    if not codes:
        return None
    if len(codes) > MAX_CONCEPTS:
        label = _label(meaning, _KEYS['value meaning'])
        raise BuildError(f'value meaning {label}: more than {MAX_CONCEPTS} concepts')
    if '' in codes:
        raise BuildError(f'value meaning {_label(meaning, _KEYS["value meaning"])}: an empty code in {_LISTS[0]}')
    displayed = orders if len(orders) == len(codes) else [''] * len(codes)
    concepts = tuple(_Concept(*each) for each in zip(codes, _placed(codes, origins), displayed, strict=True))
    return _Reading(concepts, unequal=len(origins) != len(codes) or len(orders) != len(codes))


def _placed(codes: list[str], origins: list[str]) -> list[str]:
    """The origin of each code, '' for none. By place where the lists have one length. Else, where every origin written
    is NCI Thesaurus and they are as many as the codes of NCIt's form, those codes have it (D52)."""
    if len(origins) == len(codes):
        return origins
    formed = [_NCIT_FORM.fullmatch(code) is not None for code in codes]
    if set(origins) == {_NCIT} and len(origins) == sum(formed):
        return [_NCIT if each else '' for each in formed]
    return [''] * len(codes)


def _part(items: _Items, kind: str, reference: Json | None) -> tuple[tuple[str, str], dict[str, Json]] | None:
    """The part a reference names, with its key, or None when there is no reference."""
    if not isinstance(reference, dict):
        return None
    pair = (cast('str', reference[_PART_KEY[0]]), cast('str', reference[_PART_KEY[1]]))
    return pair, items.found[kind][pair][0]


def is_ncit(code: str, origin: Json | None) -> bool:
    """D4's rule, widened by D52, for every concept, structured or a value meaning's: labelled NCI Thesaurus or CTCAE,
    with a standalone code."""
    return origin in NCIT_ORIGINS and _STANDALONE.fullmatch(code) is not None


def limits_of(code: str, concept: dict[str, Json]) -> list[Json]:
    """The limits of a structured concept with the trimmed `code`."""
    if ':' in code:
        return ['compound']
    foreign = is_ncit(code, concept.get('ORIGIN')) and concept.get('EVS_SOURCE') != 'NCI_CONCEPT_CODE'
    return ['other-source'] if foreign else []


def _structured(role: str, pair: tuple[str, str], part: dict[str, Json], element: tuple[str, str]) -> Iterator[Use]:
    for concept in _concepts_of(role, pair, part, role):
        code = cast('str', concept[_CODE]).strip()  # trimmed, as a value meaning's tokens are; the item keeps its text
        use: Use = {'code': code, 'role': role, 'item': list(pair), 'data_element': list(element)}
        use.update({name: concept[tag] for name, tag in _STRUCTURED.items() if tag in concept})
        use['ncit'] = is_ncit(code, concept.get('ORIGIN'))
        if limits := limits_of(code, concept):
            use['limits'] = limits
        yield use


def _meant(pair: tuple[str, str], reading: _Reading, element: tuple[str, str]) -> Iterator[Use]:
    for concept in reading.concepts:
        use: Use = {'code': concept.code, 'role': 'value meaning', 'item': list(pair), 'data_element': list(element)}
        use.update(
            {name: value for name, value in (('origin', concept.origin), ('display_order', concept.order)) if value}
        )
        use['ncit'] = is_ncit(concept.code, concept.origin)
        limits = [*concept.limits, *(['unequal-lists'] if reading.unequal else [])]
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
    for value in _values_of(domain[1] if domain is not None else {}):
        pair = (cast('str', value[_KEYS['value meaning'][0]]), cast('str', value[_KEYS['value meaning'][1]]))
        if pair in readings:
            yield from _meant(pair, readings[pair], element)


def _usage(items: _Items, readings: Readings) -> list[bytes]:
    """One line per distinct use of a concept by a data element, sorted by code, role, data element, item and display
    order (each id and version as numbers, the display order as a number)."""
    orders: dict[tuple[str, str], tuple[int, tuple[int, ...]]] = {}
    keyed: list[tuple[str, str, tuple[int, tuple[int, ...]], tuple[int, tuple[int, ...]], int, str, bytes]] = []
    for element, (row, _) in items.found['data element'].items():
        placed = _order(element)
        for use in _uses(items, readings, element, row):
            item = cast('list[str]', use['item'])
            pair = (item[0], item[1])
            order = use.get('display_order')
            text = order if isinstance(order, str) else ''
            held = orders.setdefault(pair, _order(pair))
            keyed.append(
                (cast('str', use['code']), cast('str', use['role']), placed, held, len(text), text, json_line(use))
            )
    keyed.sort()
    return [line[-1] for place, line in enumerate(keyed) if place == 0 or keyed[place - 1] != line]


def _values_of(domain: dict[str, Json]) -> list[dict[str, Json]]:
    return cast('list[dict[str, Json]]', domain.get(_VALUES, []))


def _lines(kind: str, items: _Items, readings: Readings) -> Iterator[bytes]:
    for pair in sorted(items.found[kind], key=_order):
        item = items.found[kind][pair][0]
        if kind == 'value domain':
            item = {tag: value for tag, value in item.items() if tag != _VALUES}
        if kind == 'value meaning' and pair in readings:
            item = {**item, 'parsed_by_builder': readings[pair].as_json()}
        line = json_line(item)
        if kind == 'data element' and len(line) > MAX_ELEMENT_BYTES:
            raise BuildError(f'{kind} {pair[0]}@{pair[1]}: its line is longer than {MAX_ELEMENT_BYTES} bytes')
        yield line


def _check_versions(items: _Items) -> None:
    for public_id, count in Counter(public_id for public_id, _ in items.rows).items():
        if count > MAX_VERSIONS:
            raise BuildError(f'data element {public_id}: more than {MAX_VERSIONS} versions')


def _carried(items: _Items, kind: str) -> set[tuple[Json | None, ...]]:
    """The distinct values of the listed `kind` that the data elements carry, each one text (or two, of a context)."""
    carried: set[tuple[Json | None, ...]] = set()
    for (public_id, version), (row, _) in items.found['data element'].items():
        value = tuple(row.get(tag) for tag in _LISTED[kind])
        if any(isinstance(text, (dict, list)) for text in value):
            raise BuildError(f'data element {public_id}@{version}: its {kind} is not text')
        carried.add(value)
    return {value for value in carried if any(value)}


def _schemes_of(items: _Items) -> set[tuple[Json, Json]]:
    """The schemes the data elements are classified in, by id and version."""
    entries = (
        cast('dict[str, dict[str, Json]]', entry)
        for row, _ in items.found['data element'].values()
        for entry in cast('list[Json]', row.get(_SCHEMES[0], []))
        if isinstance(entry, dict) and _SCHEMES[1] in entry
    )
    return {(entry[_SCHEMES[1]][_PART_KEY[0]], entry[_SCHEMES[1]][_PART_KEY[1]]) for entry in entries}


def _check_lists(items: _Items) -> None:
    carried = {kind: _carried(items, kind) for kind in _LISTED}
    for kind, values in carried.items():
        if any(value[0] == 'none' for value in values):
            raise BuildError(
                f"{kind}: a data element carries 'none', the word by which a filter asks for those without"
            )
    counts = {kind: len(values) for kind, values in carried.items()}
    for kind, count in (counts | {'classification scheme': len(_schemes_of(items))}).items():
        if count > MAX_LISTED:
            raise BuildError(f'{kind}: the data elements carry {count} values, more than {MAX_LISTED}')


def _permissible_values(items: _Items) -> Iterator[bytes]:
    for pair in sorted(items.found['value domain'], key=_order):
        reference: Json = {_PART_KEY[0]: pair[0], _PART_KEY[1]: pair[1]}
        for value in _values_of(items.found['value domain'][pair][0]):
            yield json_line({'value_domain': reference, **value})


def _limits(items: _Items, readings: Readings) -> dict[str, int]:
    """The limits counted: of value meanings, per reading or token; `compound` also, and `other-source` only, once per
    concept item of each distinct object class, property and representation."""
    concepts = [concept for reading in readings.values() for concept in reading.concepts]
    structured = [
        limit
        for role in _CONCEPT_ROLES
        for pair, (item, _) in items.found[role].items()
        for concept in _concepts_of(role, pair, item, role)
        for limit in limits_of(cast('str', concept[_CODE]).strip(), concept)
    ]
    return {
        'unequal-lists': sum(1 for reading in readings.values() if reading.unequal),
        'no-origin': sum(1 for concept in concepts if 'no-origin' in concept.limits),
        'compound': sum(1 for concept in concepts if 'compound' in concept.limits) + structured.count('compound'),
        'other-source': structured.count('other-source'),
    }


def build(source: Path, state_dir: Path) -> None:
    """Build the content state of the export `source` into `state_dir`, which must not exist or be empty."""
    check_target(state_dir)
    version, items, members, record = _read(source)
    if not items.rows:
        raise BuildError(f'{source.name}: holds no data element')
    _check_versions(items)
    _check_lists(items)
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
        | {_VALUES_FILE: sum(len(_values_of(item)) for item, _ in items.found['value domain'].values())},
        'concept_usage': len(usage),
        'limits': _limits(items, readings),
    }
    export = {'members': members, 'counted_by_builder': counts}
    with publishing(state_dir) as temporary:
        files = {name: write_lines(temporary / name, _lines(kind, items, readings)) for kind, name in _FILES.items()}
        files[_VALUES_FILE] = write_lines(temporary / _VALUES_FILE, _permissible_values(items))
        files[_USAGE_FILE] = write_lines(temporary / _USAGE_FILE, usage)
        files['export.json'] = write_lines(temporary / 'export.json', [json_line(export)])
        manifest = {'format': FORMAT, 'registry': 'cadsr', 'version': version, 'source': record, 'files': files}
        _ = write_lines(temporary / 'manifest.json', [json_line(manifest)])
