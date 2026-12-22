"""Build a caDSR registry content state from the public caDSR XML export (`releasedCDEsXML-OD.zip`).

`build(source, state_dir)` writes a format-1 state (`FORMAT`, part 1 of issue #30) into a new directory:

- `data_elements.jsonl`, `data_element_concepts.jsonl`, `value_domains.jsonl`, `object_classes.jsonl`,
  `properties.jsonl`, `representations.jsonl`, `conceptual_domains.jsonl` (those of data element concepts and of
  value domains) and `classification_schemes.jsonl`: one line per distinct item, keyed by its public id and version,
  sorted by the id as a number and the version as its numbers;
- `export.json`: the members' names, unpacked sizes and SHA-256, and the builder's own counts;
- `manifest.json`: its format, the registry and version, the source zip's name, size and SHA-256, and the SHA-256
  of each file above.

The version is the day the member names carry (`cde_xml_<yyyymmdd><hhmmss>_<n>.xml`), as `yyyy-mm-dd`.

Each item is converted with the export's own element names as keys, renaming nothing. A leaf is its text, as the XML
parser reports it; an element holding no value (empty, blank, or holding only such elements) is absent. An element
whose children are all `<its tag>_ITEM` is an array in the export's order; any other is an object. A part (a data
element concept, a value domain, an object class, a property, a conceptual domain, a representation, a classification
scheme) is written once, and where it stands its parent holds `{"PublicId", "Version"}`. Every copy of a part, and
every row of a repeated data element, must equal the first after conversion. A value domain's `PermissibleValues` are
converted and compared but not yet written (issue #31). Derivation components stay inline.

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
}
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
_LATER = {'value domain': 'PermissibleValues'}  # converted and compared, written by issue #31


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
        names = _ROW_KEY if kind == 'data element' else _PART_KEY
        pair = _key(kind, item, names, place)
        self._parts(kind, item, place)
        first = self.found[kind].setdefault(pair, (item, place))
        if first[0] != item:
            raise BuildError(f'{kind} {pair[0]}@{pair[1]} differs between {first[1]} and {place}')
        return pair

    def _reference(self, kind: str, item: Json, place: str) -> dict[str, Json]:
        public_id, version = self.add(kind, item, place)
        return {_PART_KEY[0]: public_id, _PART_KEY[1]: version}

    def _parts(self, kind: str, item: dict[str, Json], place: str) -> None:
        """Replace each part `item` holds by its reference, the classification schemes of a data element included."""
        for tag, part in _PARTS.get(kind, {}).items():
            if tag in item:
                item[tag] = self._reference(part, item[tag], place)
        for entry in item.get(_SCHEMES[0], []) if kind == 'data element' else []:
            if isinstance(entry, dict) and _SCHEMES[1] in entry:
                entry[_SCHEMES[1]] = self._reference('classification scheme', entry[_SCHEMES[1]], place)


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


def _label(value: Json | None) -> str:
    if not isinstance(value, dict):
        return '?'
    return f'{value.get(_ROW_KEY[0], "?")}@{value.get(_ROW_KEY[1], "?")}'


def _version(names: list[str]) -> str:
    """The day the member names carry, as `yyyy-mm-dd`; refuse a name of another form or a second day."""
    if not names:
        raise BuildError('the export holds no members')
    days: dict[str, str] = {}
    for name in names:
        matched = _MEMBER.fullmatch(name)
        if matched is None:
            raise BuildError(f'{name}: not a member name of the export (cde_xml_<yyyymmdd><hhmmss>_<n>.xml)')
        _ = days.setdefault(f'{matched["year"]}-{matched["month"]}-{matched["day"]}', name)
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


def _lines(kind: str, items: _Items) -> Iterator[bytes]:
    later = _LATER.get(kind)
    for pair in sorted(items.found[kind], key=_order):
        item = items.found[kind][pair][0]
        yield json_line({tag: value for tag, value in item.items() if tag != later})


def build(source: Path, state_dir: Path) -> None:
    """Build the content state of the export `source` into `state_dir`, which must not exist or be empty."""
    check_target(state_dir)
    version, items, members, record = _read(source)
    counts = {
        'rows': items.rows.total(),
        'distinct_pairs': len(items.rows),
        'repeated_pairs': sum(1 for count in items.rows.values() if count > 1),
        'items': {name: len(items.found[kind]) for kind, name in _FILES.items()},
    }
    export = {'members': members, 'counted_by_builder': counts}
    with publishing(state_dir) as temporary:
        files = {name: write_lines(temporary / name, _lines(kind, items)) for kind, name in _FILES.items()}
        files['export.json'] = write_lines(temporary / 'export.json', [json_line(export)])
        manifest = {'format': FORMAT, 'registry': 'cadsr', 'version': version, 'source': record, 'files': files}
        _ = write_lines(temporary / 'manifest.json', [json_line(manifest)])
