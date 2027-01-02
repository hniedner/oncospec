"""caDSR's XML export, read by itself, and what the registry routes should answer from it (#165).

Nothing of `oncospec` is used: which tag a member of an answer comes from is written here again, from the names of the
contract (spec/openapi.yaml). The export is read twice, one row at a time: once to index it (which part each data
element names, and so where each is used) and to choose the sample, once to keep the rows of the sample.

The sample is fixed by rule: the `drawn` data elements of the lowest SHA-256 of `<public id>@<version>`, and one data
element for each limit case, of those that show it the one of the lowest SHA-256 (of a longest or largest: of that
size). The limit cases are named in `Export.limits`.
"""

from __future__ import annotations

from collections import Counter
from collections import defaultdict
import dataclasses
from decimal import Decimal
import hashlib
import heapq
import re
from typing import TYPE_CHECKING
from typing import Final
from typing import cast
from xml.etree.ElementTree import tostring
import zipfile

from defusedxml import ElementTree

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from collections.abc import Mapping
    from pathlib import Path
    from xml.etree.ElementTree import Element

type Pair = tuple[str, str]
type Shape = dict[str, str | tuple[str | None, Shape]]
type Check = Callable[[str], dict[str, object]]
"""What the NCIt release says of a code: an answer's `check`."""

ROW: Final = 'DataElement'
PAGE: Final = 100
_NCIT: Final = 'NCI Thesaurus'
_REFERRING: Final = (_NCIT, 'CTCAE')
_STANDALONE: Final = re.compile(r'C[0-9]+')
_MEMBER: Final = re.compile(r'cde_xml_(\d{4})(\d{2})(\d{2})\d{6}_\d+\.xml')


def _tags(written: str) -> Shape:
    """Members and the tags they come from, written `member=Tag`."""
    return {name: tag for name, _, tag in (pair.partition('=') for pair in written.split())}


_CONTEXT: Final = _tags('name=ContextName version=ContextVersion')
_REFERENCE: Final = _tags('id=PublicId version=Version longName=LongName')
_NAMED: Final[Shape] = {**_REFERENCE, 'preferredName': 'PreferredName', 'context': (None, _CONTEXT)}
_DESCRIBED: Final[Shape] = {
    **_NAMED,
    **_tags('definition=PreferredDefinition workflowStatus=WorkflowStatus origin=Origin'),
    'conceptualDomain': ('ConceptualDomain', _NAMED),
}
_VERSION: Final = _tags(
    'version=VERSION longName=LONGNAME workflowStatus=WORKFLOWSTATUS registrationStatus=REGISTRATIONSTATUS'
)
SUMMARY: Final[Shape] = {
    'id': 'PUBLICID',
    **_VERSION,
    **_tags('preferredName=PREFERREDNAME definition=PREFERREDDEFINITION'),
    'context': (None, _tags('name=CONTEXTNAME version=CONTEXTVERSION')),
    'dataElementConcept': ('DATAELEMENTCONCEPT', _REFERENCE),
    'valueDomain': ('VALUEDOMAIN', _REFERENCE),
}
_DOCUMENT: Final = _tags(
    'name=Name type=DocumentType text=DocumentText language=Language displayOrder=DisplayOrder url=URL'
)
_ITEM: Final = _tags(
    'id=CsiPublicId version=CsiVersion name=ClassificationSchemeItemName type=ClassificationSchemeItemType'
)
_ALTERNATE: Final[Shape] = {
    **_tags('name=AlternateName type=AlternateNameType language=Language'),
    'context': (None, _CONTEXT),
}
_COMPONENT: Final[Shape] = {
    **_REFERENCE,
    **_tags('preferredName=PreferredName definition=PreferredDefinition workflowStatus=WorkflowStatus'),
    'context': (None, _tags('name=ContextName')),
    'displayOrder': 'DisplayOrder',
}
_DERIVATION: Final[Shape] = {
    **_tags('type=DerivationType typeDescription=DerivationTypeDescription methods=Methods rule=Rule'),
    'concatenationCharacter': 'ConcatenationCharacter',
    'components': ('ComponentDataElementList', _COMPONENT),
}
FULL: Final[Shape] = {
    **SUMMARY,
    **_tags('registrationAuthorityId=RAI origin=ORIGIN'),
    'referenceDocuments': ('REFERENCEDOCUMENTSLIST', _DOCUMENT),
    'classifications': (
        'CLASSIFICATIONSLIST',
        {'scheme': ('ClassificationScheme', _tags('id=PublicId version=Version')), 'item': (None, _ITEM)},
    ),
    'alternateNames': ('ALTERNATENAMELIST', _ALTERNATE),
    'derivation': ('DATAELEMENTDERIVATION', _DERIVATION),
}
_VALUE_DOMAIN: Final[Shape] = {
    **_DESCRIBED,
    **_tags('type=ValueDomainType datatype=Datatype unitOfMeasure=UnitOfMeasure displayFormat=DisplayFormat'),
    **_tags('minimumLength=MinimumLength maximumLength=MaximumLength decimalPlace=DecimalPlace'),
    **_tags('minimumValue=MinimumValue maximumValue=MaximumValue referenceTerminology=ReferenceTerminology'),
    'referenceTerminologyDataValueSource': 'ReferenceTerminologyDataValueSource',
    'representation': ('Representation', _NAMED),
}
_CONCEPT: Final = _tags(
    'name=LONG_NAME order=DISPLAY_ORDER source=EVS_SOURCE definitionSource=DEFINITION_SOURCE conceptId=CON_ID'
)
_CONCEPT_OTHERS: Final = ('PREFERRED_NAME', 'ORIGIN', 'PRIMARY_FLAG_IND')
_VALUE: Final = _tags('value=VALIDVALUE beginDate=PVBEGINDATE endDate=PVENDDATE')
_MEANING: Final = _tags('id=VMPUBLICID version=VMVERSION name=VALUEMEANING description=MEANINGDESCRIPTION')
_LISTS: Final = ('MEANINGCONCEPTS', 'MEANINGCONCEPTORIGIN', 'MEANINGCONCEPTDISPLAYORDER')


@dataclasses.dataclass(frozen=True, slots=True)
class Part:
    """One kind of part of B3: the member of an answer that holds it, the member that names it, its fields."""

    key: str
    title: str
    shape: Shape


PARTS: Final = {
    'value-domains': Part('valueDomain', 'longName', _VALUE_DOMAIN),
    'data-element-concepts': Part(
        'dataElementConcept',
        'longName',
        {**_DESCRIBED, 'objectClass': ('ObjectClass', _REFERENCE), 'property': ('Property', _REFERENCE)},
    ),
    'object-classes': Part('objectClass', 'longName', _NAMED),
    'properties': Part('property', 'longName', _NAMED),
    'value-meanings': Part('valueMeaning', 'name', _MEANING),
}
_WITH_CONCEPTS: Final = {'object-classes': 'object class', 'properties': 'property'}
_SCHEME: Final[Shape] = {
    **_tags('id=PublicId version=Version name=PreferredName'),
    'context': (None, _CONTEXT),
}
_SCHEMES_OF_ROW: Final = 'CLASSIFICATIONSLIST/CLASSIFICATIONSLIST_ITEM/ClassificationScheme'
# B7: each list by the member of its answer, with the path of its route.
LISTS: Final = {
    'contexts': '/registry/contexts',
    'workflowStatuses': '/registry/workflow-statuses',
    'registrationStatuses': '/registry/registration-statuses',
    'classificationSchemes': '/registry/classification-schemes',
}


def text(element: Element, tag: str) -> str | None:
    """The text of `element`'s child `tag`, untrimmed; None where it is absent or blank."""
    child = element.find(tag)
    found = None if child is None else child.text
    return found if found is not None and found.strip() else None


def holds(element: Element) -> bool:
    return any((leaf.text or '').strip() for leaf in element.iter() if len(leaf) == 0)


def _is_list(element: Element) -> bool:
    return len(element) > 0 and all(child.tag == f'{element.tag}_ITEM' for child in element)


def shaped(element: Element | None, shape: Shape) -> object:
    """The element, or each item of a list, with `shape`'s members; what the export lacks is left out, and None is what
    holds nothing."""
    if element is None:
        return None
    if _is_list(element):
        return [held for child in element if (held := shaped(child, shape))] or None
    members = {name: _member(element, source) for name, source in shape.items()}
    return {name: value for name, value in members.items() if value} or None


def _member(element: Element, source: str | tuple[str | None, Shape]) -> object:
    if isinstance(source, str):
        return text(element, source)
    tag, shape = source
    return shaped(element if tag is None else element.find(tag), shape)


def members(element: Element | None, shape: Shape) -> dict[str, object]:
    """`shaped` of one element, empty where it holds nothing."""
    return cast('dict[str, object]', shaped(element, shape) or {})


def key(element: Element, tags: Pair = ('PublicId', 'Version')) -> Pair:
    return element.findtext(tags[0]) or '', element.findtext(tags[1]) or ''


def label(pair: Pair) -> str:
    return f'{pair[0]}@{pair[1]}'


def rank(pair: Pair) -> bytes:
    return hashlib.sha256(label(pair).encode('utf-8')).digest()


def order(pair: Pair) -> tuple[int, Decimal, str]:
    """D37: by public id as a number, then by the decimal number the version is, then by its text."""
    return int(pair[0]), Decimal(pair[1]), pair[1]


def values_of(row: Element) -> list[Element]:
    """The permissible values of the data element's value domain that hold something, in the export's order."""
    return [value for value in row.iterfind('VALUEDOMAIN/PermissibleValues/PermissibleValues_ITEM') if holds(value)]


def meaning_key(value: Element) -> Pair:
    return key(value, ('VMPUBLICID', 'VMVERSION'))


def part_of(row: Element, kind: str) -> Element | None:
    """The data element's part of `kind` (not a value meaning), where its row holds one."""
    paths = {
        'value-domains': 'VALUEDOMAIN',
        'data-element-concepts': 'DATAELEMENTCONCEPT',
        'object-classes': 'DATAELEMENTCONCEPT/ObjectClass',
        'properties': 'DATAELEMENTCONCEPT/Property',
    }
    part = row.find(paths[kind])
    return part if part is not None and holds(part) else None


# What the concepts say.


def _split(value: Element, tag: str) -> list[str]:
    found = text(value, tag)
    return [] if found is None else [token.strip() for token in found.split(',')]


@dataclasses.dataclass(frozen=True, slots=True)
class Meant:
    """A permissible value's three lists: codes, origins and display orders."""

    codes: list[str]
    origins: list[str]
    orders: list[str]

    @classmethod
    def of(cls, value: Element) -> Meant:
        return cls(*(_split(value, tag) for tag in _LISTS))

    @property
    def unequal(self) -> bool:
        return bool(self.codes) and any(len(each) != len(self.codes) for each in (self.origins, self.orders))

    def placed(self, each: list[str]) -> list[str]:
        """`each` where it pairs with the codes by place, else nothing for any code."""
        return each if len(each) == len(self.codes) else [''] * len(self.codes)


def placed_origins(codes: list[str], origins: list[str]) -> list[str]:
    """Each code's origin, '' for none: by place, or, of lists of unequal length, NCI Thesaurus for the codes of NCIt's
    form where every origin written is that and they are as many (D52)."""
    if len(origins) == len(codes):
        return origins
    formed = [re.fullmatch(r'C[1-9]\d*(:.*)?', code, re.DOTALL) is not None for code in codes]
    if origins == [_NCIT] * sum(formed):
        return [_NCIT if each else '' for each in formed]
    return [''] * len(codes)


def is_reference(code: str, origin: str | None) -> bool:
    """D4, D36, D52: a reference to NCIt."""
    return origin in _REFERRING and _STANDALONE.fullmatch(code) is not None


def _compound(code: str) -> bool:
    return ':' in code


def _present(fields: Mapping[str, object]) -> dict[str, object]:
    return {name: value for name, value in fields.items() if value not in (None, '', [])}


def _meant_concept(code: str, origin: str, display: str, check: Check) -> dict[str, object]:
    limits = ['no-origin'] * (not origin) + ['compound'] * _compound(code)
    fields = {'system': origin or 'unknown', 'code': code, 'role': 'value meaning', 'order': display, 'limits': limits}
    return _present(fields | {'check': check(code) if is_reference(code, origin) else None})


def meaning(value: Element, check: Check) -> dict[str, object]:
    """The value meaning a permissible value holds."""
    lists = Meant.of(value)
    paired = zip(lists.codes, placed_origins(lists.codes, lists.origins), lists.placed(lists.orders), strict=True)
    besides = {
        'limits': ['unequal-lists'] * lists.unequal,
        'origins': text(value, 'MEANINGCONCEPTORIGIN') if lists.unequal else None,
        'concepts': [_meant_concept(code, origin, display, check) for code, origin, display in paired],
    }
    return members(value, _MEANING) | _present(besides)


def permissible_value(value: Element, check: Check) -> dict[str, object]:
    return members(value, _VALUE) | {'meaning': meaning(value, check)}


def _concept_items(holder: Element | None) -> list[Element]:
    return [] if holder is None else holder.findall('ConceptDetails/ConceptDetails_ITEM')


def _structured_limits(code: str, origin: str | None, source: str | None) -> list[str]:
    other = is_reference(code.strip(), origin) and source != 'NCI_CONCEPT_CODE'
    return ['compound'] * _compound(code.strip()) + ['other-source'] * other


def _structured(concept: Element, role: str, check: Check) -> dict[str, object]:
    code, origin = text(concept, 'PREFERRED_NAME') or '', text(concept, 'ORIGIN')
    fields = {
        'system': origin or 'unknown',
        'code': code,
        'role': role,
        **members(concept, _CONCEPT),
        'primary': {'Yes': True, 'No': False}.get(text(concept, 'PRIMARY_FLAG_IND') or ''),
        'limits': _structured_limits(code, origin, text(concept, 'EVS_SOURCE')),
        'check': check(code.strip()) if is_reference(code.strip(), origin) else None,
    }
    return _present(fields)


def part(element: Element, kind: str, check: Check) -> dict[str, object]:
    """What B3 should hold of the part `element` of `kind`; of a value meaning, `element` is a permissible value."""
    if kind == 'value-meanings':
        return meaning(element, check)
    held = members(element, PARTS[kind].shape)
    if kind == 'value-domains':
        return _value_domain(element, held, check)
    if role := _WITH_CONCEPTS.get(kind):
        held |= _present({'concepts': [_structured(each, role, check) for each in _concept_items(element)]})
    return held


def _value_domain(element: Element, held: dict[str, object], check: Check) -> dict[str, object]:
    concepts = [_structured(each, 'representation', check) for each in _concept_items(element.find('Representation'))]
    if concepts:
        held['representation'] = cast('dict[str, object]', held.get('representation', {})) | {'concepts': concepts}
    values = element.findall('PermissibleValues/PermissibleValues_ITEM')
    return held | {'valueCount': sum(holds(value) for value in values)}


def data_element(row: Element, shape: Shape) -> dict[str, object]:
    return members(row, shape)


# Which fields of a row the routes serve.


def _paths(shape: Shape, prefix: str) -> Iterator[str]:
    for source in shape.values():
        if isinstance(source, str):
            yield f'{prefix}/{source}'
        else:
            tag, inner = source
            yield from _paths(inner, prefix if tag is None else f'{prefix}/{tag}')


def served_paths() -> dict[str, set[str]]:
    """For each route, the paths of a row (list items not named) whose text its answer holds."""
    concept = [*(source for source in _CONCEPT.values() if isinstance(source, str)), *_CONCEPT_OTHERS]
    held_by = ('DATAELEMENTCONCEPT/ObjectClass', 'DATAELEMENTCONCEPT/Property', 'VALUEDOMAIN/Representation')
    part_paths = set(_paths(_VALUE_DOMAIN, '/VALUEDOMAIN'))
    part_paths |= set(_paths(PARTS['data-element-concepts'].shape, '/DATAELEMENTCONCEPT'))
    part_paths |= set(_paths(_NAMED, '/DATAELEMENTCONCEPT/ObjectClass'))
    part_paths |= set(_paths(_NAMED, '/DATAELEMENTCONCEPT/Property'))
    part_paths |= {f'/{holder}/ConceptDetails/{tag}' for holder in held_by for tag in concept}
    values = '/VALUEDOMAIN/PermissibleValues'
    value_paths = {*_paths(_VALUE, values), *_paths(_MEANING, values), *(f'{values}/{tag}' for tag in _LISTS)}
    listed = set(_paths(_SCHEME, '/CLASSIFICATIONSLIST/ClassificationScheme'))
    listed |= {'/CONTEXTNAME', '/CONTEXTVERSION', '/WORKFLOWSTATUS', '/REGISTRATIONSTATUS'}
    return {'B2 full': set(_paths(FULL, '')), 'B3': part_paths, 'B4': value_paths, 'B7': listed}


def coverage(export: Export) -> dict[str, object]:
    """How far B2 full, B3, B4 and B7 together cover the fields of the export's rows."""
    served = served_paths()
    every = set[str]().union(*served.values())
    held = export.fields
    return {
        'fields': len(held),
        'served': len(held.keys() & every),
        'textsOfAllRows': held.total(),
        'textsServed': sum(count for path, count in held.items() if path in every),
        'byRoute': {route: len(held.keys() & paths) for route, paths in served.items()},
        'servedByNoRoute': {path: held[path] for path in sorted(held.keys() - every)},
        'servedOnlyWhereTheListsPair': dict(export.unpaired),
        'writtenTwiceDifferently': dict(export.conflicts),
    }


# The index of the export, and the sample.


@dataclasses.dataclass(slots=True)
class Export:
    """The export: what names what, the sample and the rows of the sample."""

    version: str = ''
    rows: int = 0
    repeated: int = 0
    versions: dict[str, set[str]] = dataclasses.field(default_factory=lambda: defaultdict(set[str]))
    # The entry of each item in a `used-by` list, by the kind of the list's items.
    entries: dict[str, dict[Pair, dict[str, object]]] = dataclasses.field(
        default_factory=lambda: {'data elements': {}, 'data element concepts': {}, 'value domains': {}}
    )
    users: dict[str, dict[Pair, set[Pair]]] = dataclasses.field(
        default_factory=lambda: {kind: defaultdict(set[Pair]) for kind in PARTS}
    )
    titles: dict[str, dict[Pair, str | None]] = dataclasses.field(default_factory=lambda: {kind: {} for kind in PARTS})
    values: dict[Pair, int] = dataclasses.field(default_factory=dict[Pair, int])
    fields: Counter[str] = dataclasses.field(default_factory=Counter[str])
    unpaired: Counter[str] = dataclasses.field(default_factory=Counter[str])
    conflicts: Counter[str] = dataclasses.field(default_factory=Counter[str])
    digests: dict[tuple[str, Pair], bytes] = dataclasses.field(default_factory=dict[tuple[str, Pair], bytes])
    limits: dict[str, Pair] = dataclasses.field(default_factory=dict[str, 'Pair'])
    scores: dict[str, tuple[int, bytes]] = dataclasses.field(default_factory=dict[str, tuple[int, bytes]])
    # For each path of an element: each set of children one of them holds, with the lowest data element that has it.
    shapes: dict[str, dict[frozenset[str], tuple[bytes, Pair]]] = dataclasses.field(
        default_factory=lambda: defaultdict(dict)
    )
    # B7: for each list, how many data elements carry each entry; the entries; and how many carry none.
    carried: dict[str, Counter[str]] = dataclasses.field(default_factory=lambda: {name: Counter() for name in LISTS})
    named: dict[tuple[str, str], dict[str, object]] = dataclasses.field(
        default_factory=dict[tuple[str, str], dict[str, object]]
    )
    without: Counter[str] = dataclasses.field(default_factory=Counter[str])
    heap: list[tuple[int, Pair]] = dataclasses.field(default_factory=list[tuple[int, 'Pair']])
    drawn: list[Pair] = dataclasses.field(default_factory=list['Pair'])
    sample: dict[Pair, Element] = dataclasses.field(default_factory=dict[Pair, 'Element'])

    def used(self, kind: str, item: Pair) -> list[dict[str, object]]:
        """The `used-by` list of the part: the entries of the items that use it, in D37's order."""
        entries = {
            'value-domains': 'data elements',
            'data-element-concepts': 'data elements',
            'object-classes': 'data element concepts',
            'properties': 'data element concepts',
            'value-meanings': 'value domains',
        }[kind]
        return [self.entries[entries][user] for user in sorted(self.users[kind].get(item, ()), key=order)]

    def listed(self, name: str) -> list[dict[str, object]]:
        """A list of B7, whole and in the contract's order."""
        counted = self.carried[name]
        return sorted(({**self.named[name, each], 'count': count} for each, count in counted.items()), key=_in_list)

    def versions_of(self, public_id: str) -> list[str]:
        return sorted(self.versions[public_id], key=lambda version: (Decimal(version), version))

    def chosen(self) -> list[Pair]:
        """The data elements of the sample: those drawn, those of the limit cases, and every version of the id with the
        most."""
        most = self.limits.get('most-versions')
        versions = [] if most is None else [(most[0], version) for version in self.versions[most[0]]]
        return sorted({*self.drawn, *self.limits.values(), *versions}, key=order)


def _in_list(entry: dict[str, object]) -> tuple[bool, str, int, Decimal, str]:
    """By value or name in code point order, then id as a number, then version as the decimal number it is and by its
    text; what has no name, or no version that is a number, comes last."""
    name = cast('str | None', entry.get('value', entry.get('name')))
    version = cast('str', entry.get('version', ''))
    number = Decimal(version) if re.fullmatch(r'[0-9]+(\.[0-9]+)?', version) else Decimal('Infinity')
    return name is None, name or '', int(cast('str', entry.get('id', '0'))), number, version


def _carry(export: Export, name: str, entries: list[dict[str, object]]) -> None:
    """Count one data element for each of its entries of the list `name`, once each; a scheme is known by its id and
    version."""
    held = dict[str, dict[str, object]]()
    for entry in filter(None, entries):
        identity = (entry.get('id'), entry.get('version')) if name == 'classificationSchemes' else entry
        held[repr(identity)] = entry
    for each, entry in held.items():
        _ = export.named.setdefault((name, each), entry)
        export.carried[name][each] += 1
    export.without[name] += not held


def _index_lists(export: Export, row: Element) -> None:
    _carry(export, 'contexts', [members(row, _tags('name=CONTEXTNAME version=CONTEXTVERSION'))])
    _carry(export, 'workflowStatuses', [members(row, _tags('value=WORKFLOWSTATUS'))])
    _carry(export, 'registrationStatuses', [members(row, _tags('value=REGISTRATIONSTATUS'))])
    schemes = row.findall(_SCHEMES_OF_ROW)
    for scheme in schemes:
        content = repr([text(scheme, tag) for tag in ('PreferredName', 'ContextName', 'ContextVersion')])
        _digested(export, 'classification-schemes', key(scheme), content.encode('utf-8'))
    _carry(export, 'classificationSchemes', [members(scheme, _SCHEME) for scheme in schemes])


def _offer(export: Export, case: str, pair: Pair, score: int = 0) -> None:
    """Keep `pair` for the case if its score is higher, or the same and its rank lower."""
    offered = (-score, rank(pair))
    if case not in export.scores or offered < export.scores[case]:
        export.scores[case] = offered
        export.limits[case] = pair


def _draw(export: Export, pair: Pair, drawn: int) -> None:
    entry = (-int.from_bytes(rank(pair)), pair)
    if len(export.heap) < drawn:
        heapq.heappush(export.heap, entry)
    else:
        _ = heapq.heappushpop(export.heap, entry)


def _walk(export: Export, element: Element, path: str, at: tuple[bytes, Pair]) -> None:
    """Count the element's fields and note which children each element of the path holds."""
    if _is_list(element):
        for item in element:
            _walk(export, item, path, at)
        return
    if len(element) == 0:
        export.fields.update([path] if (element.text or '').strip() else [])
        return
    held = [child for child in element if holds(child)]
    seen = export.shapes[path]
    tags = frozenset(child.tag for child in held)
    seen[tags] = min(seen.get(tags, at), at)
    for child in held:
        _walk(export, child, f'{path}/{child.tag}', at)


def _digested(export: Export, kind: str, item: Pair, content: bytes) -> None:
    """Note an item written otherwise than where it was first read."""
    digest = hashlib.blake2b(content, digest_size=16).digest()
    first = export.digests.setdefault((kind, item), digest)
    export.conflicts.update([kind] if first != digest else [])


def _index_row(export: Export, row: Element, pair: Pair) -> None:
    public_id, version = pair
    export.versions[public_id].add(version)
    entry = {name: value for name, value in members(row, _VERSION).items() if name != 'version'}
    export.entries['data elements'][pair] = {'id': public_id, 'version': version, **entry}
    for kind in ('value-domains', 'data-element-concepts', 'object-classes', 'properties'):
        if (found := part_of(row, kind)) is not None:
            _index_part(export, kind, found, pair)


def _index_part(export: Export, kind: str, element: Element, pair: Pair) -> None:
    item = key(element)
    if kind in {'value-domains', 'data-element-concepts'}:
        export.users[kind][item].add(pair)
    _digested(export, kind, item, tostring(element).rstrip())
    if item in export.titles[kind]:
        return
    export.titles[kind][item] = text(element, 'LongName')
    if kind == 'value-domains':
        _index_domain(export, element, item)
    if kind == 'data-element-concepts':
        _index_concept(export, element, item)


def _entry(element: Element, item: Pair) -> dict[str, object]:
    fields = members(element, {'longName': 'LongName', 'workflowStatus': 'WorkflowStatus'})
    return {'id': item[0], 'version': item[1], **fields}


def _index_concept(export: Export, element: Element, item: Pair) -> None:
    export.entries['data element concepts'][item] = _entry(element, item)
    for kind, tag in (('object-classes', 'ObjectClass'), ('properties', 'Property')):
        if (named := element.find(tag)) is not None and holds(named):
            export.users[kind][key(named)].add(item)


def _index_domain(export: Export, element: Element, item: Pair) -> None:
    export.entries['value domains'][item] = _entry(element, item)
    values = [each for each in element.findall('PermissibleValues/PermissibleValues_ITEM') if holds(each)]
    export.values[item] = len(values)
    for value in values:
        _index_meaning(export, value, item)


def _index_meaning(export: Export, value: Element, domain: Pair) -> None:
    item = meaning_key(value)
    export.users['value-meanings'][item].add(domain)
    content = [text(value, tag) for tag in ('VALUEMEANING', 'MEANINGDESCRIPTION', *_LISTS)]
    _digested(export, 'value-meanings', item, repr(content).encode('utf-8'))
    if item not in export.titles['value-meanings']:
        export.titles['value-meanings'][item] = text(value, 'VALUEMEANING')
        _count_unpaired(export, Meant.of(value))


def _count_unpaired(export: Export, lists: Meant) -> None:
    """What the lists of one meaning write that no answer can hold at a concept's place."""
    if not lists.codes:
        export.unpaired.update(['lists of origins or orders without codes'] * bool(lists.origins or lists.orders))
    elif lists.orders and len(lists.orders) != len(lists.codes):
        export.unpaired['lists of display orders of another length than the codes'] += 1


def _row_cases(export: Export, row: Element, pair: Pair) -> None:
    _offer(export, 'largest-row', pair, len(tostring(row)))
    for value in row.iterfind('VALUEDOMAIN/PermissibleValues/PermissibleValues_ITEM'):
        _value_cases(export, Meant.of(value), pair)
    for path, role in (
        ('DATAELEMENTCONCEPT/ObjectClass', 'object class'),
        ('DATAELEMENTCONCEPT/Property', 'property'),
        ('VALUEDOMAIN/Representation', 'representation'),
    ):
        concepts = _concept_items(row.find(path))
        if concepts:
            _offer(export, f'most-concepts: {role}', pair, len(concepts))
        for concept in concepts:
            _concept_cases(export, concept, pair)


def _code_cases(export: Export, where: str, code: str, pair: Pair) -> None:
    if _compound(code):
        _offer(export, f'compound-code: {where}', pair)
    elif _STANDALONE.fullmatch(code) is None:
        _offer(export, f'free-text-code: {where}', pair)


def _value_cases(export: Export, lists: Meant, pair: Pair) -> None:
    if not lists.codes:
        return
    _offer(export, 'most-concepts: value meaning', pair, len(lists.codes))
    if lists.unequal:
        _offer(export, 'unequal-lists', pair)
    for code, origin in zip(lists.codes, placed_origins(lists.codes, lists.origins), strict=True):
        _code_cases(export, 'value meaning', code, pair)
        if _STANDALONE.fullmatch(code) and origin not in {'', *_REFERRING}:
            _offer(export, 'code-of-another-source: value meaning', pair)


def _concept_cases(export: Export, concept: Element, pair: Pair) -> None:
    code = (text(concept, 'PREFERRED_NAME') or '').strip()
    _code_cases(export, 'structured', code, pair)
    if 'other-source' in _structured_limits(code, text(concept, 'ORIGIN'), text(concept, 'EVS_SOURCE')):
        _offer(export, 'code-of-another-source: structured', pair)


def _rows(path: Path) -> Iterator[Element]:
    """Each row of the export's members, in their order, released once the next is asked for. No entity is expanded
    (defusedxml refuses them)."""
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            with archive.open(info) as handle:
                yield from _member_rows(ElementTree.iterparse(handle, events=('start', 'end')), info.filename)


def _member_rows(events: object, name: str) -> Iterator[Element]:
    depth, root = 0, None
    for event, element in cast('Iterator[tuple[str, Element]]', events):
        depth += 1 if event == 'start' else -1
        root = element if root is None else root
        if event == 'end' and depth == 1:
            if element.tag != ROW:
                raise SystemExit(f'{name}: a {element.tag} among the rows')
            yield element
            root.remove(element)


def _version(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        matched = [_MEMBER.fullmatch(name) for name in archive.namelist()]
    days = {found.expand(r'\1-\2-\3') if found else '' for found in matched}
    if len(days) != 1 or '' in days:
        raise SystemExit(f'{path}: the member names do not name one day')
    return days.pop()


def _index(export: Export, path: Path, drawn: int) -> None:
    seen = set[Pair]()
    repeated = set[Pair]()
    for row in _rows(path):
        export.rows += 1
        pair = key(row, ('PUBLICID', 'VERSION'))
        if pair in seen:
            repeated.add(pair)
            _offer(export, 'repeated-row', pair)
            continue
        seen.add(pair)
        _draw(export, pair, drawn)
        _walk(export, row, '', (rank(pair), pair))
        _row_cases(export, row, pair)
        _index_row(export, row, pair)
        _index_lists(export, row)
    export.repeated = len(repeated)
    export.drawn = sorted((pair for _, pair in export.heap), key=rank)


def _missing_cases(export: Export) -> None:
    """For each field or list that some element lacks and another holds: the lowest data element that lacks it."""
    for path, seen in export.shapes.items():
        for tag in sorted(frozenset[str]().union(*seen)):
            lacking = [at for tags, at in seen.items() if tag not in tags]
            if lacking:
                export.limits[f'missing: {path}/{tag}'] = min(lacking)[1]


def _holders(export: Export, kind: str, item: Pair) -> set[Pair]:
    """The data elements whose rows hold the part."""
    if kind in {'value-domains', 'data-element-concepts'}:
        return export.users[kind][item]
    through = 'value-domains' if kind == 'value-meanings' else 'data-element-concepts'
    return set[Pair]().union(*(export.users[through][user] for user in export.users[kind][item]))


def _longest_cases(export: Export) -> None:
    for kind in PARTS:
        used = export.users[kind]
        if used:
            item = max(sorted(used, key=order), key=lambda each: len(used[each]))
            export.limits[f'longest-used-by: {kind}'] = min(_holders(export, kind, item), key=rank)
    if export.values:
        domain = max(sorted(export.values, key=order), key=export.values.__getitem__)
        export.limits['longest-value-list'] = min(export.users['value-domains'][domain], key=rank)
    if export.versions:
        most = max(sorted(export.versions, key=int), key=lambda each: len(export.versions[each]))
        export.limits['most-versions'] = (most, export.versions_of(most)[0])


def read(path: Path, drawn: int = 500) -> Export:
    """The export indexed, its sample chosen and the sample's rows kept."""
    export = Export(version=_version(path))
    _index(export, path, drawn)
    _missing_cases(export)
    _longest_cases(export)
    wanted = set(export.chosen())
    for row in _rows(path):
        pair = key(row, ('PUBLICID', 'VERSION'))
        if pair in wanted:
            _ = export.sample.setdefault(pair, row)
    return export
