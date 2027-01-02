# pyright: reportAny=false, reportExplicitAny=false
"""D6's content comparison for the registry (#33): the loaded caDSR state against the export it was built from.

Usage: python -m scripts.compare_registry <export.zip> <cases.txt> <report.json> [--drawn N]

Against the registry state `cadsr@<the day of the member names>` loaded, in table layout 7, in the database the
libpq variables name; the run stops if there is none. The export is read once, with this script's own streaming
parser; nothing of `oncospec.cadsr` is used. A failure is:

- identity: the zip's size or SHA-256 is not the source the loaded manifest names, or the members (name, size,
  SHA-256, in the zip's order) are not those of the state's `export.json`;
- content no state can hold, in any row: an attribute (but the row's `num`), text beside child elements or after
  one, and in a member another root than `DataElementsList` or an element other than a row among the rows;
- keys: a (public id, version) of an item of any kind that the export holds and the store lacks, or the reverse;
- counts: one of the export's own counts (rows, distinct and repeated pairs, items per file, permissible values over
  the distinct value domains, concept usage lines, the limits) that is not the builder's
  (`counted_by_builder`), or not the row count of its table;
- derived content: a concept usage line of the store that the export's own derivation lacks, or the reverse (both
  read per data element); a value meaning whose `parsed_by_builder` is not this script's reading of its three lists;
- the sample, field by field: a leaf of a sampled data element's export row that the store's item, reassembled from
  its tables, lacks or holds with another text, or the reverse; a repeat of a sampled pair whose leaves differ;
- coverage: a limit case of issue #33 (`LIMITS`) that no sampled data element shows, or a listed pair the export
  lacks.

The sample is the pairs `<cases.txt>` lists (one `<public id>@<version>` first on a line; `#` starts a comment), and
the `N` pairs (default 500) whose SHA-256 of `<public id>@<version>` is lowest: fixed by rule before any run.

A leaf is a (path, text) pair for an element without children whose text is not blank, the text as the XML parser
reports it, untrimmed; an element whose children are all `<its tag>_ITEM` is a list, its items numbered from 0 among
those that hold a leaf, and any other element is an object, its children named by tag. Sibling order in an object is
not compared (the store's jsonb does not keep it, and the export gives it no meaning); the order of a list is.
In the store, a part held as `{"PublicId", "Version"}` under its tag is replaced by its row, a value domain gets its
permissible values in `position` order, each with its value meaning's fields, and `value_domain` and
`parsed_by_builder` are left out. Nothing the store holds is overwritten in that: a tag the row already holds (a
value domain's `PermissibleValues`, a permissible value's value meaning field but the meaning's key) is kept as
`<tag>#<where>`, and so differs. A store value that is not text, and an empty list or object, is a leaf of a path
the export cannot have (`<path>#<type>`, `<path>#empty`).

Concept usage is derived by D4's rules. A standalone code is `C` followed by digits and nothing else, after the text
is trimmed; a compound code holds a `:` (`C45255::22`). A structured concept (of an object class, property or
representation) gives its code (`PREFERRED_NAME`) trimmed, its `ORIGIN`, `EVS_SOURCE`, `PRIMARY_FLAG_IND` and
`DISPLAY_ORDER` where they hold text, `ncit` true only for a standalone code of the origin NCI Thesaurus or CTCAE,
the limit
`other-source` for such a code whose `EVS_SOURCE` is none or another than `NCI_CONCEPT_CODE`, and the limit `compound`
for a compound code. A value meaning's codes are split on commas and
trimmed, an origin or display order paired with a code by place only when its list has the codes' length
(`registry_reader.placed_origins` says when origins of another length are paired all the same), `ncit` true
only for a standalone code labelled NCI Thesaurus or CTCAE, and the limits `no-origin`, `compound` and `unequal-lists`.
Limits are compared as sets. The count of `compound` takes each distinct value meaning's compound tokens and each
distinct object class's, property's and representation's compound codes, each concept once; that of `other-source` the
latter alone.

The report holds keys, paths, tags and counts, never the export's text, so it can be committed whatever the export
holds. At most `SHOWN` differences of one kind are named; all are counted. Exit 1 if there is a failure.
"""

import argparse
import asyncio
from collections import Counter
from dataclasses import dataclass
from dataclasses import field
import hashlib
import heapq
import json
from pathlib import Path
import re
import sys
import time
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast
from typing import final
import zipfile

import asyncpg
from defusedxml import ElementTree

from oncospec import store
from scripts.registry_reader import placed_origins
from scripts.reports import finish

if TYPE_CHECKING:
    from collections.abc import Iterator
    from collections.abc import Sequence
    from typing import IO
    from xml.etree.ElementTree import Element

type Pair = tuple[str, str]
type Leaf = tuple[str, str]

SHOWN: Final = 20
LIMITS: Final = (
    'repeated-pair',
    'no-primary',
    'unequal-lists',
    'no-origin-list',
    'compound-code',
    'repeated-valid-value',
    'derivation',
    'Superceded',
    'Superseded',
)
"""The limit cases of issue #33 that the sample must show. Not the CUI form labelled NCI Thesaurus: the export's
only codes of that form whose origin by place is NCI Thesaurus are in three MedDRA code elements, which this sample does
not ask for; their concept usage is compared with the rest."""

_MEMBER = re.compile(r'cde_xml_(\d{4})(\d{2})(\d{2})\d{6}_\d+\.xml')
_NCIT = 'NCI Thesaurus'
_REFERRING = (_NCIT, 'CTCAE')
_ROW = 'DataElement'
_KEY = ('PublicId', 'Version')
_TABLES = (
    'data_elements',
    'data_element_concepts',
    'value_domains',
    'object_classes',
    'properties',
    'representations',
    'conceptual_domains',
    'classification_schemes',
    'value_meanings',
)
# The tag a part stands under, with its table.
_PARTS = {
    'DATAELEMENTCONCEPT': 'data_element_concepts',
    'VALUEDOMAIN': 'value_domains',
    'ObjectClass': 'object_classes',
    'Property': 'properties',
    'ConceptualDomain': 'conceptual_domains',
    'Representation': 'representations',
    'ClassificationScheme': 'classification_schemes',
}
_HOLDERS = (  # the parts that hold structured concepts: role, path from the row
    ('object class', 'DATAELEMENTCONCEPT/ObjectClass'),
    ('property', 'DATAELEMENTCONCEPT/Property'),
    ('representation', 'VALUEDOMAIN/Representation'),
)
_HELD_BY = frozenset({'object_classes', 'properties', 'representations'})  # the tables of those parts
_STRUCTURED = {
    'origin': 'ORIGIN',
    'evs_source': 'EVS_SOURCE',
    'primary': 'PRIMARY_FLAG_IND',
    'display_order': 'DISPLAY_ORDER',
}
_LISTS = ('MEANINGCONCEPTS', 'MEANINGCONCEPTORIGIN', 'MEANINGCONCEPTDISPLAYORDER')
_VALUES = 'VALUEDOMAIN/PermissibleValues/PermissibleValues_ITEM'


def _text(element: Element, tag: str) -> str | None:
    """The text of `element`'s child `tag`, or None where it is absent or blank."""
    child = element.find(tag)
    text = child.text if child is not None else None
    return text if text is not None and text.strip() else None


def _holds(element: Element) -> bool:
    return any((leaf.text or '').strip() for leaf in element.iter() if len(leaf) == 0)


def _leaves(element: Element, path: str = '') -> list[Leaf]:
    """The leaves of `element`, each path from it (the module docstring)."""
    children = list(element)
    if not children:
        return [(path, element.text)] if element.text is not None and element.text.strip() else []
    if all(child.tag == f'{element.tag}_ITEM' for child in children):
        items = [held for child in children if (held := _leaves(child))]
        return [(f'{path}/{place}{inner}', text) for place, held in enumerate(items) for inner, text in held]
    return [leaf for child in children for leaf in _leaves(child, f'{path}/{child.tag}')]


def _document_leaves(value: object, path: str = '') -> list[Leaf]:
    """The leaves of a store document, named as `_leaves` names them; a value that is not text, and an empty list or
    object, is a leaf at a path no export element has."""
    if isinstance(value, dict | list) and not value:
        return [(f'{path}#empty', '')]
    if isinstance(value, dict):
        held = cast('dict[str, object]', value)
        return [leaf for key, inner in held.items() for leaf in _document_leaves(inner, f'{path}/{key}')]
    if isinstance(value, list):
        listed = cast('list[object]', value)
        return [leaf for place, inner in enumerate(listed) for leaf in _document_leaves(inner, f'{path}/{place}')]
    return [(path, value) if isinstance(value, str) else (f'{path}#{type(value).__name__}', json.dumps(value))]


def _unheld(row: Element) -> list[str]:
    """What the row holds that no state can: an attribute but the row's `num`, text beside elements or after one."""
    found: set[str] = set()
    for element in row.iter():
        attributes = set(element.attrib) - ({'num'} if element is row else set[str]())
        beside = len(element) > 0 and bool((element.text or '').strip())
        after = element is not row and bool((element.tail or '').strip())
        kinds = (('an attribute', bool(attributes)), ('text beside elements', beside), ('text after an element', after))
        found.update(kind for kind, holds in kinds if holds)
    return sorted(found)


def _joined(held: dict[str, Any], added: dict[str, Any], where: str) -> dict[str, Any]:
    """`held` with the fields of `added`; a tag both hold (but a value meaning's key) is kept as `<tag>#<where>`."""
    clash = (held.keys() & added.keys()) - {'VMPUBLICID', 'VMVERSION'}
    return {f'{tag}#{where}' if tag in clash else tag: value for tag, value in held.items()} | added


def _label(pair: Pair) -> str:
    return f'{pair[0]}@{pair[1]}'


def _key(element: Element, names: tuple[str, str] = _KEY) -> Pair:
    return element.findtext(names[0]) or '', element.findtext(names[1]) or ''


def _digest(document: object) -> bytes:
    """A digest of the document with its limits as a set: equal for equal content, whatever the key order."""
    text = json.dumps(_unordered_limits(document), sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.blake2b(text.encode('utf-8'), digest_size=16).digest()


def _unordered_limits(value: object) -> object:
    if isinstance(value, dict):
        held = cast('dict[str, object]', value)
        return {
            key: sorted(cast('list[str]', inner)) if key == 'limits' else _unordered_limits(inner)
            for key, inner in held.items()
        }
    if isinstance(value, list):
        return [_unordered_limits(inner) for inner in cast('list[object]', value)]
    return value


def _split(text: str | None) -> list[str]:
    return [] if text is None else [token.strip() for token in text.split(',')]


_STANDALONE = re.compile(r'C[0-9]+')


def _standalone(code: str) -> bool:
    """D4: a trimmed code that is `C` followed by digits and nothing else."""
    return _STANDALONE.fullmatch(code) is not None


def _compound(code: str) -> bool:
    """D4: a code with a qualifier (`C45255::22`)."""
    return ':' in code


def _concepts(holder: Element) -> Iterator[tuple[Element, str]]:
    """Each structured concept of an object class, property or representation that holds a code, with it trimmed."""
    for concept in holder.iterfind('ConceptDetails/ConceptDetails_ITEM'):
        if (code := _text(concept, 'PREFERRED_NAME')) is not None:
            yield concept, code.strip()


@dataclass(frozen=True)
class _Lists:
    """A permissible value's three concept lists, split on commas."""

    codes: list[str]
    origins: list[str]
    orders: list[str]

    @classmethod
    def of(cls, value: Element) -> _Lists:
        return cls(*(_split(_text(value, tag)) for tag in _LISTS))

    @property
    def unequal(self) -> bool:
        return any(len(each) != len(self.codes) for each in (self.origins, self.orders))

    def placed(self, each: list[str]) -> list[str]:
        """`each` where it has the codes' length (so pairs with them by place), else no entry for any code."""
        return each if len(each) == len(self.codes) else [''] * len(self.codes)

    def concepts(self) -> list[dict[str, Any]]:
        """The codes, each with the origin and display order at its place and its own limits."""
        found: list[dict[str, Any]] = []
        for code, origin, order in zip(
            self.codes, placed_origins(self.codes, self.origins), self.placed(self.orders), strict=True
        ):
            limits = ['no-origin'] * (not origin) + ['compound'] * _compound(code)
            entries = (('origin', origin), ('display_order', order), ('limits', limits))
            found.append({'code': code} | {name: entry for name, entry in entries if entry})
        return found

    def parsed(self) -> dict[str, Any]:
        """The reading `parsed_by_builder` must equal."""
        return {'concepts': self.concepts()} | ({'limits': ['unequal-lists']} if self.unequal else {})


def _other_source(concept: Element, code: str) -> bool:
    """Whether a structured concept is a reference to NCIt (D4) whose source is none or another."""
    ncit = _text(concept, 'ORIGIN') in _REFERRING and _standalone(code)
    return ncit and _text(concept, 'EVS_SOURCE') != 'NCI_CONCEPT_CODE'


def _structured(concept: Element, code: str, role: str, item: Pair, element: Pair) -> dict[str, Any]:
    line: dict[str, Any] = {'code': code, 'role': role, 'item': list(item), 'data_element': list(element)}
    line |= {name: text for name, tag in _STRUCTURED.items() if (text := _text(concept, tag)) is not None}
    line['ncit'] = _text(concept, 'ORIGIN') in _REFERRING and _standalone(code)
    limits = ['compound'] * _compound(code) + ['other-source'] * _other_source(concept, code)
    return line | ({'limits': limits} if limits else {})


def _meant(concept: dict[str, Any], lists: _Lists, item: Pair, element: Pair) -> dict[str, Any]:
    line: dict[str, Any] = {'role': 'value meaning', 'item': list(item), 'data_element': list(element)}
    limits = [*concept.get('limits', []), *(['unequal-lists'] if lists.unequal else [])]
    line |= {name: held for name, held in concept.items() if name != 'limits'}
    line['ncit'] = concept.get('origin') in _REFERRING and _standalone(concept['code'])
    return line | ({'limits': limits} if limits else {})


def _uses(row: Element, pair: Pair) -> Iterator[bytes]:
    """The digest of each concept usage line the data element `row` gives."""
    for role, path in _HOLDERS:
        holder = row.find(path)
        for concept, code in _concepts(holder) if holder is not None else ():
            yield _digest(_structured(concept, code, role, _key(cast('Element', holder)), pair))
    for value in row.iterfind(_VALUES):
        lists = _Lists.of(value)
        meaning = _key(value, ('VMPUBLICID', 'VMVERSION'))
        yield from (_digest(_meant(concept, lists, meaning, pair)) for concept in lists.concepts())


def _list_shows(lists: _Lists) -> set[str]:
    """The limits a permissible value's concept lists show."""
    if not lists.codes:
        return set()
    shows = {'unequal-lists'} if lists.unequal else set[str]()
    shows |= {'compound-code'} if any(_compound(code) for code in lists.codes) else set[str]()
    return shows | (set() if lists.origins else {'no-origin-list'})


def _shows(row: Element) -> set[str]:
    """The limit cases of `LIMITS` the row shows, but for a repeated pair, which only the whole export shows."""
    status = _text(row, 'REGISTRATIONSTATUS')
    shows = {status} if status in {'Superceded', 'Superseded'} else set[str]()
    if row.find('DATAELEMENTDERIVATION/ComponentDataElementList/ComponentDataElementList_ITEM') is not None:
        shows.add('derivation')
    for _, path in _HOLDERS:
        concepts = row.findall(f'{path}/ConceptDetails/ConceptDetails_ITEM')
        if concepts and all(_text(concept, 'PRIMARY_FLAG_IND') != 'Yes' for concept in concepts):
            shows.add('no-primary')
    values = row.findall(_VALUES)
    valid = Counter(text for value in values if (text := _text(value, 'VALIDVALUE')) is not None)
    shows |= {'repeated-valid-value'} if any(count > 1 for count in valid.values()) else set[str]()
    return shows.union(*(_list_shows(_Lists.of(value)) for value in values))


def _part_elements(row: Element) -> Iterator[tuple[str, Element]]:
    """Each part the row holds, with its table."""
    concept, domain = row.find('DATAELEMENTCONCEPT'), row.find('VALUEDOMAIN')
    holders = ((row, 'DATAELEMENTCONCEPT'), (row, 'VALUEDOMAIN'), (concept, 'ObjectClass'), (concept, 'Property'))
    holders += ((concept, 'ConceptualDomain'), (domain, 'ConceptualDomain'), (domain, 'Representation'))
    for holder, tag in holders:
        part = holder.find(tag) if holder is not None else None
        if part is not None and _holds(part):
            yield _PARTS[tag], part
    for part in row.iterfind('CLASSIFICATIONSLIST/CLASSIFICATIONSLIST_ITEM/ClassificationScheme'):
        if _holds(part):
            yield 'classification_schemes', part


@dataclass
class _Sampled:
    leaves: Counter[Leaf]
    shows: set[str]


@dataclass
class _Export:
    """The export as this script reads it, row by row."""

    cases: list[Pair]
    size: int  # of the drawn sample
    rows: Counter[Pair] = field(default_factory=Counter[Pair])
    keys: dict[str, set[Pair]] = field(default_factory=lambda: {table: set[Pair]() for table in _TABLES})
    values: int = 0  # the permissible values of the distinct value domains
    readings: dict[Pair, bytes | None] = field(default_factory=dict[Pair, bytes | None])
    limits: Counter[str] = field(
        default_factory=lambda: Counter(dict.fromkeys(('unequal-lists', 'no-origin', 'compound', 'other-source'), 0))
    )
    usage: dict[Pair, set[bytes]] = field(default_factory=dict[Pair, set[bytes]])
    sampled: dict[Pair, _Sampled] = field(default_factory=dict[Pair, _Sampled])
    drawn: list[tuple[int, Pair]] = field(default_factory=list[tuple[int, Pair]])  # a heap, by the negated rank
    failures: list[str] = field(default_factory=list[str])
    version: str = ''
    source: dict[str, object] = field(default_factory=dict[str, object])  # the zip's size and SHA-256
    members: list[dict[str, object]] = field(default_factory=list[dict[str, object]])

    def row(self, row: Element) -> None:
        pair = _key(row, ('PUBLICID', 'VERSION'))
        self.rows[pair] += 1
        if unheld := _unheld(row):
            self.failures.append(f'data element {_label(pair)}: holds {", ".join(unheld)}, which no state can hold')
        if self.rows[pair] > 1:
            self._repeat(pair, row)
            return
        self.keys['data_elements'].add(pair)
        for table, part in _part_elements(row):
            self._part(table, part)
        self.usage[pair] = set(_uses(row, pair))
        if self._draw(pair) or pair in self.cases:
            self.sampled[pair] = _Sampled(Counter(_leaves(row)), _shows(row))

    def _repeat(self, pair: Pair, row: Element) -> None:
        """A repeat of a sampled pair must have the leaves of its first row."""
        if pair not in self.sampled:
            return
        first, repeat = self.sampled[pair].leaves, Counter(_leaves(row))
        paths = sorted({path for path, _ in (first - repeat) + (repeat - first)})
        where = ', '.join(paths[:SHOWN]) + (f' and {len(paths) - SHOWN} more' if len(paths) > SHOWN else '')
        self.failures.extend([f'data element {_label(pair)}: a repeat of the row differs at {where}'] * bool(paths))

    def _part(self, table: str, part: Element) -> None:
        pair = _key(part)
        if pair in self.keys[table]:
            return
        self.keys[table].add(pair)
        if table in _HELD_BY:  # these limits count once per distinct item's concept
            held = list(_concepts(part))
            self.limits['compound'] += sum(_compound(code) for _, code in held)
            self.limits['other-source'] += sum(_other_source(concept, code) for concept, code in held)
        if table == 'value_domains':
            for value in part.iterfind('PermissibleValues/PermissibleValues_ITEM'):
                self._value(value)

    def _value(self, value: Element) -> None:
        if not _holds(value):
            return
        self.values += 1
        meaning = _key(value, ('VMPUBLICID', 'VMVERSION'))
        if meaning in self.keys['value_meanings']:
            return
        self.keys['value_meanings'].add(meaning)
        lists = _Lists.of(value)
        self.readings[meaning] = _digest(lists.parsed()) if lists.codes else None
        self.limits['unequal-lists'] += lists.unequal if lists.codes else 0
        for concept in lists.concepts():
            self.limits.update(concept.get('limits', []))

    def _draw(self, pair: Pair) -> bool:
        """Whether `pair` is, so far, among the `size` pairs of lowest rank; a pair it displaces leaves the sample."""
        rank = int.from_bytes(hashlib.sha256(_label(pair).encode('utf-8')).digest())
        if len(self.drawn) < self.size:
            heapq.heappush(self.drawn, (-rank, pair))
            return True
        if not self.drawn or -self.drawn[0][0] < rank:
            return False
        _, out = heapq.heapreplace(self.drawn, (-rank, pair))
        if out not in self.cases:
            del self.sampled[out]
        return True

    def counted(self) -> dict[str, Any]:
        """The counts in the shape of the builder's `counted_by_builder`."""
        items = {f'{table}.jsonl': len(self.keys[table]) for table in _TABLES}
        return {
            'rows': self.rows.total(),
            'distinct_pairs': len(self.rows),
            'repeated_pairs': sum(1 for count in self.rows.values() if count > 1),
            'items': items | {'permissible_values.jsonl': self.values},
            'concept_usage': sum(len(lines) for lines in self.usage.values()),
            'limits': dict(self.limits),
        }


@final
class _Hashed:
    """A member's stream, hashed and counted as it is read."""

    def __init__(self, handle: IO[bytes]) -> None:
        self.handle: IO[bytes] = handle
        self.digest = hashlib.sha256()
        self.size: int = 0

    def read(self, size: int = -1) -> bytes:
        data = self.handle.read(size)
        self.digest.update(data)
        self.size += len(data)
        return data


_PAIR = re.compile(r'([0-9]+)@([0-9]+(?:\.[0-9]+)*)')


def _cases(path: Path) -> list[Pair]:
    pairs: list[Pair] = []
    for line in path.read_text(encoding='utf-8').splitlines():
        fields = line.split()
        if not fields or fields[0].startswith('#'):
            continue
        matched = _PAIR.fullmatch(fields[0])
        if matched is None:
            raise SystemExit(f'{path}: not <public id>@<version>: {fields[0]}')
        pairs.append((matched[1], matched[2]))
    return pairs


def _version(path: Path, names: list[str]) -> str:
    days = {matched.expand(r'\1-\2-\3') if (matched := _MEMBER.fullmatch(name)) else '' for name in names}
    if len(days) != 1 or '' in days:
        raise SystemExit(f'{path}: the member names do not name one day (cde_xml_<yyyymmdd><hhmmss>_<n>.xml)')
    return days.pop()


def _member(handle: _Hashed, name: str, export: _Export) -> None:
    """Read the rows of one member, each released once read; another root, or another element among the rows, is a
    failure."""
    depth, root = 0, None
    for event, element in cast('Iterator[tuple[str, Element]]', ElementTree.iterparse(handle, events=('start', 'end'))):
        depth += 1 if event == 'start' else -1
        root = element if root is None else root
        if event == 'end' and depth == 1:
            _ended(element, name, export)
            root.remove(element)
    if root is not None and root.tag != 'DataElementsList':
        export.failures.append(f'{name}: the root is a {root.tag}, not a DataElementsList')


def _ended(element: Element, name: str, export: _Export) -> None:
    if element.tag == _ROW:
        export.row(element)
    else:
        export.failures.append(f'{name}: a {element.tag} among the rows')


def _read_export(path: Path, cases: list[Pair], size: int) -> _Export:
    export = _Export(cases, size)
    with path.open('rb') as file:
        export.source = {'sha256': hashlib.file_digest(file, 'sha256').hexdigest(), 'bytes': file.tell()}
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        export.version = _version(path, [info.filename for info in infos])
        for info in infos:
            with archive.open(info) as handle:
                hashed = _Hashed(handle)  # iterparse reads the member to its end
                _member(hashed, info.filename, export)
            export.members.append({'name': info.filename, 'bytes': hashed.size, 'sha256': hashed.digest.hexdigest()})
    return export


def _order(pair: Pair) -> tuple[int, tuple[int, ...]]:
    """The id as a number, then the version as its numbers, as the builder orders pairs."""
    return int(pair[0]), tuple(int(number) for number in pair[1].split('.'))


def _named(pairs: set[Pair]) -> str:
    ordered = [_label(pair) for pair in sorted(pairs, key=_order)]
    more = f' and {len(ordered) - SHOWN} more' if len(ordered) > SHOWN else ''
    return ', '.join(ordered[:SHOWN]) + more


_EXPORT = 'select document::text from {schema}.export'
_VALUES_SQL = """
select v.document::text, m.document::text from {schema}.permissible_values v
left join {schema}.value_meanings m on (m.public_id, m.version) = (v.value_meaning_id, v.value_meaning_version)
where v.value_domain_id = $1 and v.value_domain_version = $2 order by v.position
"""


class _Store:
    """The loaded registry state, read for the comparison."""

    def __init__(self, connection: asyncpg.Connection, state: store.State) -> None:
        self.connection: asyncpg.Connection = connection
        self.state: store.State = state
        self.schema: str = f'"{state.schema}"'

    async def text(self, query: str, *arguments: object) -> dict[str, Any] | None:
        found = await self.connection.fetchval(query.format(schema=self.schema), *arguments)
        return json.loads(found) if found is not None else None

    async def record(self, query: str, *arguments: object) -> dict[str, Any]:
        """A record every loaded state holds: its manifest, its `export.json`."""
        return json.loads(await self.connection.fetchval(query.format(schema=self.schema), *arguments))

    async def document(self, table: str, pair: Pair) -> dict[str, Any] | None:
        query = f'select document::text from {{schema}}.{table} where public_id = $1 and version = $2'  # noqa: S608
        return await self.text(query, *pair)

    async def assembled(self, value: object) -> object:
        """`value` with every part it refers to replaced by the part's row, itself assembled."""
        if isinstance(value, list):
            return [await self.assembled(inner) for inner in cast('list[object]', value)]
        if not isinstance(value, dict):
            return value
        held = cast('dict[str, object]', value)
        return {key: await self.assembled(await self._part(key, inner)) for key, inner in held.items()}

    async def _part(self, tag: str, value: object) -> object:
        table = _PARTS.get(tag)
        if table is None or not isinstance(value, dict):
            return value
        reference = cast('dict[str, str]', value)
        if set(reference) != set(_KEY):
            return reference
        pair = (reference[_KEY[0]], reference[_KEY[1]])
        part = await self.document(table, pair)
        if part is None:
            return reference
        if table == 'value_domains' and (values := await self._values(pair)):
            return _joined(part, {'PermissibleValues': values}, 'value-domain')
        return part

    async def _values(self, pair: Pair) -> list[dict[str, Any]]:
        """A value domain's permissible values in `position` order, each with its value meaning's fields."""
        rows = await self.connection.fetch(_VALUES_SQL.format(schema=self.schema), *pair)
        values: list[dict[str, Any]] = []
        for value, meaning in cast('list[tuple[str, str | None]]', [tuple(row) for row in rows]):
            held = {
                tag: text for tag, text in cast('dict[str, Any]', json.loads(value)).items() if tag != 'value_domain'
            }
            fields = cast('dict[str, Any]', json.loads(meaning)) if meaning is not None else {}
            meant = {tag: text for tag, text in fields.items() if tag != 'parsed_by_builder'}
            values.append(_joined(held, meant, 'permissible-value'))
        return values

    async def keys(self, table: str) -> set[Pair]:
        rows = await self.connection.fetch(f'select public_id, version from {self.schema}.{table}')  # noqa: S608
        return {(row[0], row[1]) for row in rows}

    async def count(self, table: str) -> int:
        return cast('int', await self.connection.fetchval(f'select count(*) from {self.schema}.{table}'))  # noqa: S608

    async def usage(self) -> dict[Pair, set[bytes]]:
        found: dict[Pair, set[bytes]] = {}
        query = f'select data_element_id, data_element_version, document::text from {self.schema}.concept_usage'  # noqa: S608
        async with self.connection.transaction():
            async for row in self.connection.cursor(query, prefetch=10_000):
                found.setdefault((row[0], row[1]), set[bytes]()).add(_digest(json.loads(row[2])))
        return found

    async def readings(self) -> dict[Pair, bytes | None]:
        query = f"select public_id, version, (document->'parsed_by_builder')::text from {self.schema}.value_meanings"  # noqa: S608
        rows = await self.connection.fetch(query)
        return {(row[0], row[1]): _digest(json.loads(row[2])) if row[2] is not None else None for row in rows}


async def _identity(found: _Store, export: _Export) -> list[str]:
    manifest = await found.record(
        'select manifest::text from oncospec.states where source = $1 and version = $2',
        found.state.source,
        found.state.version,
    )
    source = manifest['source']
    failures = [
        f'source: the loaded state was built from a zip whose {name} is {source.get(name)}, not {held}'
        for name, held in export.source.items()
        if source.get(name) != held
    ]
    recorded = (await found.record(_EXPORT))['members']
    for place, member in enumerate(export.members):
        if place >= len(recorded) or recorded[place] != member:
            failures.append(f'export.json: member {member["name"]} is not recorded as the zip holds it')
    if len(recorded) > len(export.members):
        failures.append(f'export.json: records {len(recorded)} members, the zip holds {len(export.members)}')
    return failures


def _flat(counts: dict[str, Any], prefix: str = '') -> dict[str, object]:
    flat: dict[str, object] = {}
    for name, value in counts.items():
        flat |= (
            _flat(cast('dict[str, Any]', value), f'{prefix}{name}.')
            if isinstance(value, dict)
            else {f'{prefix}{name}': value}
        )
    return flat


async def _counts(found: _Store, export: _Export) -> list[str]:
    ours = _flat(export.counted())
    builder = _flat((await found.record(_EXPORT))['counted_by_builder'])
    failures = [
        f'count {name}: the builder counted {builder.get(name)}, the export holds {ours.get(name)}'
        for name in sorted(ours.keys() | builder.keys())
        if ours.get(name) != builder.get(name)
    ]
    expected = {table: ours[f'items.{table}.jsonl'] for table in (*_TABLES, 'permissible_values')}
    for table, count in (expected | {'concept_usage': ours['concept_usage']}).items():
        rows = await found.count(table)
        if rows != count:
            failures.append(f'count {table}: the table holds {rows} rows, the export {count}')
    return failures


async def _keys(found: _Store, export: _Export) -> list[str]:
    failures: list[str] = []
    for table in _TABLES:
        ours, theirs = export.keys[table], await found.keys(table)
        if ours - theirs:
            failures.append(f'{table}: {len(ours - theirs)} missing from the store: {_named(ours - theirs)}')
        if theirs - ours:
            failures.append(f'{table}: {len(theirs - ours)} in the store, not in the export: {_named(theirs - ours)}')
    return failures


async def _derived(found: _Store, export: _Export) -> list[str]:
    failures: list[str] = []
    usage = await found.usage()
    pairs = export.usage.keys() | usage.keys()
    differ = {pair for pair in pairs if export.usage.get(pair, set()) != usage.get(pair, set())}
    if differ:
        missing = sum(len(export.usage.get(pair, set()) - usage.get(pair, set())) for pair in differ)
        extra = sum(len(usage.get(pair, set()) - export.usage.get(pair, set())) for pair in differ)
        lines = f'{missing} lines missing from the store, {extra} in the store, not in the export'
        failures.append(f'concept_usage: differs for {len(differ)} data elements ({lines}): {_named(differ)}')
    readings = await found.readings()
    meanings = export.readings.keys() | readings.keys()
    wrong = {pair for pair in meanings if export.readings.get(pair) != readings.get(pair)}
    if wrong:
        failures.append(
            f"value_meanings: parsed_by_builder is not the export's reading for {len(wrong)}: {_named(wrong)}"
        )
    return failures


def _leaf_differences(pair: Pair, ours: Counter[Leaf], theirs: Counter[Leaf]) -> list[str]:
    missing, extra = {path for path, _ in ours - theirs}, {path for path, _ in theirs - ours}
    wording = {
        (True, True): 'has another text in the store',
        (True, False): 'is missing from the store',
        (False, True): 'is in the store, not in the export',
    }
    found = [
        f'data element {_label(pair)}: {path} {wording[path in missing, path in extra]}'
        for path in sorted(missing | extra)
    ]
    more = [f'data element {_label(pair)}: {len(found) - SHOWN} more paths differ'] if len(found) > SHOWN else []
    return found[:SHOWN] + more


async def _sample(found: _Store, export: _Export) -> list[str]:
    failures: list[str] = []
    for pair in sorted(export.sampled, key=_order):
        document = await found.document('data_elements', pair)
        if document is None:
            failures.append(f'data element {_label(pair)}: sampled, not in the store')
            continue
        theirs = Counter(_document_leaves(await found.assembled(document)))
        failures.extend(_leaf_differences(pair, export.sampled[pair].leaves, theirs))
    return failures


def _coverage(export: _Export) -> tuple[dict[str, list[str]], list[str]]:
    """The sampled pairs that show each limit; a failure for each limit none shows and each listed pair the export
    lacks."""
    shown: dict[str, list[str]] = {limit: [] for limit in LIMITS}
    for pair in sorted(export.sampled, key=_order):
        repeated = {'repeated-pair'} if export.rows[pair] > 1 else set[str]()
        for limit in export.sampled[pair].shows | repeated:
            shown[limit].append(_label(pair))
    failures = [
        f'coverage: no sampled data element shows the limit {limit}' for limit, held in shown.items() if not held
    ]
    absent = [pair for pair in export.cases if pair not in export.rows]
    return shown, failures + [f'cases: {_label(pair)} is listed, but not in the export' for pair in absent]


async def run(options: argparse.Namespace) -> dict[str, Any]:
    started = time.monotonic()
    export = _read_export(cast('Path', options.export), _cases(cast('Path', options.cases)), options.drawn)
    read = time.monotonic()
    connection = await asyncpg.connect()
    try:
        state = await store.resolve(connection, 'cadsr', export.version, kind='registry')
        if state is None or state.layout != store.REGISTRY_LAYOUT:
            layout = store.REGISTRY_LAYOUT
            raise SystemExit(f'cadsr@{export.version} is not loaded in this database in table layout {layout}')
        found = _Store(connection, state)
        failures = [*await _identity(found, export), *await _keys(found, export), *await _counts(found, export)]
        failures += [*await _derived(found, export), *export.failures, *await _sample(found, export)]
    finally:
        await connection.close()
    shown, uncovered = _coverage(export)
    drawn = [_label(pair) for _, pair in sorted(export.drawn, reverse=True)]
    return {
        'export': {**export.source, 'version': export.version, 'members': len(export.members)},
        'state': {'source': state.source, 'version': state.version, 'layout': state.layout},
        'counts': export.counted(),
        'sample': [_label(pair) for pair in sorted(export.sampled, key=_order)],
        'drawn': drawn,
        'coverage': shown,
        'seconds': {'export': round(read - started, 1), 'store': round(time.monotonic() - read, 1)},
        'failures': failures + uncovered,
    }


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description="D6's comparison of the loaded registry state with its export.")
    _ = parser.add_argument('export', type=Path)
    _ = parser.add_argument('cases', type=Path)
    _ = parser.add_argument('report', type=Path)
    _ = parser.add_argument('--drawn', type=int, default=500)
    options = parser.parse_args(argv)
    return finish(cast('Path', options.report), asyncio.run(run(options)))


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
