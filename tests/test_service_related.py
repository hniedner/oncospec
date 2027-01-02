# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of B14, the data elements related to one of the current caDSR export and their counts (#171):
`GET /registry/data-elements/{id}@{v}/related?terminology=&objectClass=&property=&valueDomain=&retired=&cursor=` and
`.../related-counts?terminology=&retired=`, through the service over the fixture export of 1 July 2026 and over small
exports and synthetic NCIt releases of this module's own. The rules all registry routes share are in
test_service_registry_rules.py.

`Reading` is a second reading of the requirement, in plain Python over the export's XML and the parent rows of the
built release. It shares no code with the service: the words, ties, shares, membership, order and counts the routes are
compared with come from it, and it is itself checked against literals worked out by hand. It does not see the export
builder's own mistakes where the builder leaves the XML as the service reads it; it reads the XML.
"""

from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property
import json
import re
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import TypedDict
from typing import Unpack
from typing import cast
from urllib.parse import quote

from defusedxml import ElementTree
import pytest
import schemathesis

from oncospec import store
from tests.ncit_support import DEPRECATED
from tests.ncit_support import STATUS_LIST
from tests.ncit_support import build_document
from tests.ncit_support import declaration
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import parent
from tests.service_support import BAD_CURSORS
from tests.service_support import CONTRACT
from tests.service_support import OUTSIDE_THE_CONTRACTS_FORM
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import contract
from tests.service_support import cursor_holding
from tests.service_support import cursor_of
from tests.service_support import load_fixture_state
from tests.service_support import load_registry_state
from tests.service_support import parts_of
from tests.service_support import rows_read
from tests.service_support import walk
from tests.service_support import with_query
from tests.store_support import CADSR_FIXTURE
from tests.store_support import FIXTURE_VERSION
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import load_current
from tests.test_build_cadsr import member
from tests.test_build_cadsr import part
from tests.test_service_permissible_values import activate
from tests.test_service_permissible_values import linked
from tests.test_service_permissible_values import location
from tests.test_service_permissible_values import value
from tests.test_service_registry import license_for
from tests.test_service_registry import load_export
from tests.test_service_registry import running_service
from tests.test_service_registry_parts import concepts_of
from tests.test_service_registry_parts import plain

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from collections.abc import Sequence
    from pathlib import Path
    from xml.etree.ElementTree import Element

    from fastapi.testclient import TestClient

    from tests.service_support import Reader
    from tests.store_support import Database

PAGE: Final = 100
NCIT: Final = 'NCI Thesaurus'
RETIRED: Final = 'RETIRED ARCHIVED'
OWN_DAY: Final = '2026-07-02'
LIMIT: Final = 'oncospec.service.related.COMMON_MEANING'


def related_path(ref: str, query: str = '') -> str:
    return f'/registry/data-elements/{ref}/related' + (f'?{query}' if query else '')


def counts_path(ref: str, query: str = '') -> str:
    return f'/registry/data-elements/{ref}/related-counts' + (f'?{query}' if query else '')


# --- the second reading ----------------------------------------------------------------------------------------------

COMPONENT_WORDS: Final = (
    'same-concepts',
    'same-primary-concept',
    'narrower',
    'broader',
    'no-primary-concept',
    'not-related',
)
"""In the contract's order, the closer first."""
VALUE_WORDS: Final = (
    'same-value-domain',
    'same-meanings',
    'all-meanings-and-more',
    'part-of-meanings',
    'half-or-more',
    'same-words',
    'some-in-common',
    'same-kind-of-entry',
    'not-related',
)
"""In the order of the requirement's table; where `not-related` stands among the counts is not said."""
RANKS: Final = {
    'same-concepts': 0,
    'same-primary-concept': 1,
    'narrower': 2,
    'broader': 3,
    'no-primary-concept': 4,
    'not-related': 4,
}
RELATED_WORDS: Final = frozenset({'same-concepts', 'same-primary-concept', 'narrower', 'broader'})
GROUPS: Final = {
    'same-value-domain': 0,
    'same-meanings': 0,
    'all-meanings-and-more': 1,
    'part-of-meanings': 1,
    'half-or-more': 1,
    'same-kind-of-entry': 1,
    'some-in-common': 2,
    'same-words': 3,
    'not-related': 4,
}
TIES: Final = ('other-version', 'same-data-element-concept', 'same-concepts-divided-differently')

type Ref = tuple[str, str]
type Meaning = frozenset[str] | Ref
type Entry = dict[str, Any]


def _held(element: Element | None, **tags: str) -> dict[str, str]:
    """The texts of `element` under the answer's names; what holds nothing is left out."""
    found: dict[str, str] = {}
    for name, tag in tags.items():
        text = None if element is None else element.findtext(tag)
        if text is not None and text.strip():
            found[name] = text
    return found


def _named(element: Element | None) -> dict[str, str]:
    return _held(element, id='PublicId', version='Version', longName='LongName')


def _trimmed_codes(details: list[Element]) -> frozenset[str]:
    return frozenset(code for each in details if (code := (each.findtext('PREFERRED_NAME') or '').strip()))


@dataclass(frozen=True)
class Component:
    """An object class or a property of an element; `head` is empty where its data element concept has none."""

    head: dict[str, str]
    codes: frozenset[str]
    primary: str | None
    ncit: bool
    concepts: list[dict[str, Any]]


def _component(element: Element | None, role: str) -> Component:
    details = [] if element is None else element.findall('ConceptDetails/ConceptDetails_ITEM')
    marked = [each for each in details if each.findtext('PRIMARY_FLAG_IND') == 'Yes']
    primary = (marked[0].findtext('PREFERRED_NAME') or '').strip() if marked else None
    ncit = (
        bool(marked)
        and marked[0].findtext('ORIGIN') in {NCIT, 'CTCAE'}
        and re.fullmatch(r'C\d+', primary or '') is not None
    )
    listed = element.find('ConceptDetails') if element is not None else None
    concepts = [] if listed is None else concepts_of(role)(listed)
    return Component(_named(element), _trimmed_codes(details), primary or None, ncit, concepts)


def _type_of(datatype: str | None) -> str | None:
    if datatype is None:
        return None
    upper = datatype.upper()
    if any(word in upper for word in ('DATE', 'TIME', 'ISO21090TS', 'HL7TS')):
        return 'date'
    numbers = ('NUMBER', 'INT', 'REAL', 'DOUBLE', 'FLOAT', 'DECIMAL', 'LONG', 'SHORT')
    numeric = upper.endswith('NUMERIC') and not upper.endswith('ALPHANUMERIC')
    return 'number' if any(word in upper for word in numbers) or numeric else 'text'


def _meaning(value_item: Element) -> Meaning:
    listed = (value_item.findtext('MEANINGCONCEPTS') or '').split(',')
    codes = frozenset(code.strip() for code in listed if code.strip())
    return codes or (value_item.findtext('VMPUBLICID') or '', value_item.findtext('VMVERSION') or '')


@dataclass(frozen=True)
class Domain:
    head: dict[str, str]
    said: dict[str, str]
    """`type`, `datatype` and `unitOfMeasure` as the export writes them."""
    count: int
    meanings: frozenset[Meaning]
    words: frozenset[str]
    representation: frozenset[str]


def _domain(element: Element | None) -> Domain:
    if element is None:
        return Domain({}, {}, 0, frozenset(), frozenset(), frozenset())
    values = element.findall('PermissibleValues/PermissibleValues_ITEM')
    written = (each.findtext('VALIDVALUE') or '' for each in values)
    return Domain(
        _named(element),
        _held(
            element,
            type='ValueDomainType',
            datatype='Datatype',
            unitOfMeasure='UnitOfMeasure',
            referenceTerminology='ReferenceTerminology',
        ),
        len(values),
        frozenset(map(_meaning, values)),
        frozenset(text.strip().lower() for text in written if text.strip()),
        _trimmed_codes(element.findall('Representation/ConceptDetails/ConceptDetails_ITEM')),
    )


@dataclass(frozen=True)
class Item:
    ref: Ref
    said: dict[str, str]
    """`longName`, `workflowStatus` and `registrationStatus`."""
    concept: Ref
    object_class: Component
    prop: Component
    domain: Domain

    @property
    def retired(self) -> bool:
        return self.said.get('workflowStatus') == RETIRED

    @property
    def joint(self) -> frozenset[str]:
        return self.object_class.codes | self.prop.codes


def _item(row: Element) -> Item:
    concept = row.find('DATAELEMENTCONCEPT')
    assert concept is not None
    return Item(
        (row.findtext('PUBLICID') or '', row.findtext('VERSION') or ''),
        _held(row, longName='LONGNAME', workflowStatus='WORKFLOWSTATUS', registrationStatus='REGISTRATIONSTATUS'),
        (concept.findtext('PublicId') or '', concept.findtext('Version') or ''),
        _component(concept.find('ObjectClass'), 'object class'),
        _component(concept.find('Property'), 'property'),
        _domain(row.find('VALUEDOMAIN')),
    )


def ref_text(ref: Ref) -> str:
    return '@'.join(ref)


def _place(item: Item) -> tuple[bool, str, int, Decimal, str]:
    """Long name by code point (none last), public id as a number, the version as a decimal number, its text."""
    name = item.said.get('longName')
    return name is None, name or '', int(item.ref[0]), Decimal(item.ref[1]), item.ref[1]


class Reading:
    """The export's `rows` against the release's parent edges (`parents`, child to parents; None: no release), with a
    meaning rare where at most `common` elements hold it."""

    def __init__(self, rows: Sequence[Element], parents: dict[str, set[str]] | None, common: int = 1000) -> None:
        self.parents: Final = parents
        self.common: Final = common
        self.items: Final[dict[str, Item]] = {}
        for row in rows:
            item = _item(row)
            _ = self.items.setdefault(ref_text(item.ref), item)

    def levels(self, below: str, above: str) -> int | None:
        """The fewest parent edges from `below` up to `above`, at least one."""
        found, level, seen = {below}, 0, set[str]()
        while found and self.parents is not None:
            level += 1
            found = {up for code in found for up in self.parents.get(code, set())} - seen
            seen |= found
            if above in found:
                return level
        return None

    def word(self, this: Component, other: Component) -> tuple[str, int | None]:
        """The word and the steps of `other`'s component, seen from `this`."""
        if this.codes and this.codes == other.codes:
            return 'same-concepts', None
        if this.primary is None or other.primary is None:
            return 'no-primary-concept', None
        if this.primary == other.primary:
            return 'same-primary-concept', None
        return self._in_hierarchy(this, other)

    def _in_hierarchy(self, this: Component, other: Component) -> tuple[str, int | None]:
        if not (this.ncit and other.ncit and this.primary and other.primary):
            return 'not-related', None
        if steps := self.levels(other.primary, this.primary):
            return 'narrower', steps
        steps = self.levels(this.primary, other.primary)
        return ('broader', steps) if steps else ('not-related', None)

    def value_word(self, this: Item, other: Item) -> str:
        mine, theirs = this.domain, other.domain
        if not (mine.head and theirs.head):
            return 'not-related'
        if (mine.head['id'], mine.head['version']) == (theirs.head['id'], theirs.head['version']):
            return 'same-value-domain'
        if bool(mine.count) != bool(theirs.count):
            return 'not-related'
        if not mine.count:
            return 'same-kind-of-entry' if self._same_entry(mine, theirs) else 'not-related'
        shared = mine.meanings & theirs.meanings
        holds = (
            ('same-meanings', mine.meanings == theirs.meanings),
            ('all-meanings-and-more', mine.meanings < theirs.meanings),
            ('part-of-meanings', theirs.meanings < mine.meanings),
            ('half-or-more', 2 * len(shared) >= len(mine.meanings | theirs.meanings)),
            ('same-words', 2 * len(mine.words & theirs.words) >= len(mine.words | theirs.words) > 0),
            ('some-in-common', bool(shared)),
        )
        return next((word for word, true in holds if true), 'not-related')

    @staticmethod
    def _same_entry(mine: Domain, theirs: Domain) -> bool:
        kind, unit = _type_of(mine.said.get('datatype')), mine.said.get('unitOfMeasure')
        if kind is None or kind != _type_of(theirs.said.get('datatype')) or unit != theirs.said.get('unitOfMeasure'):
            return False
        return unit is not None or bool(mine.representation and mine.representation == theirs.representation)

    @cached_property
    def holders(self) -> dict[Meaning, int]:
        """How many elements that are not retired hold each meaning."""
        found: dict[Meaning, int] = {}
        for item in self.items.values():
            for meaning in () if item.retired else item.domain.meanings:
                found[meaning] = found.get(meaning, 0) + 1
        return found

    def ties(self, this: Item, other: Item) -> list[str]:
        divided = (this.object_class.codes, this.prop.codes) != (other.object_class.codes, other.prop.codes)
        holds = (
            this.ref[0] == other.ref[0],
            this.concept == other.concept,
            bool(this.joint) and this.joint == other.joint and divided,
        )
        return [tie for tie, true in zip(TIES, holds, strict=True) if true]

    def listed(self, this: Item, other: Item) -> bool:
        object_class, _ = self.word(this.object_class, other.object_class)
        prop, _ = self.word(this.prop, other.prop)
        shared = this.domain.meanings & other.domain.meanings
        by_values = (
            bool(shared)
            and 2 * len(shared) >= len(this.domain.meanings | other.domain.meanings)
            and any(self.holders.get(meaning, 0) <= self.common for meaning in shared)
        )
        return this.ref != other.ref and bool(
            self.ties(this, other)
            or (object_class in RELATED_WORDS and prop in RELATED_WORDS)
            or 'same-concepts' in (object_class, prop)
            or by_values
        )

    def _component_entry(self, this: Component, other: Component) -> Entry:
        word, steps = self.word(this, other)
        if not other.head:
            return {'word': word}
        held: Entry = {**other.head, 'word': word}
        if steps is not None:
            held['steps'] = steps
        if other.concepts:
            held['concepts'] = other.concepts
        return held

    def entry(self, this: Item, other: Item) -> Entry:
        mine, theirs = this.domain, other.domain
        domain: Entry = {
            **theirs.head,
            'word': self.value_word(this, other),
            **theirs.said,
            **({'valueCount': theirs.count} if theirs.head else {}),
        }
        if mine.count and theirs.count:
            for name, one, two in (('meanings', mine.meanings, theirs.meanings), ('written', mine.words, theirs.words)):
                domain[name] = {'common': len(one & two), 'together': len(one | two)}
        held: Entry = {'id': other.ref[0], 'version': other.ref[1], **other.said}
        if ties := self.ties(this, other):
            held['ties'] = ties
        return held | {
            'objectClass': self._component_entry(this.object_class, other.object_class),
            'property': self._component_entry(this.prop, other.prop),
            'valueDomain': domain,
        }

    def _order(self, this: Item, other: Item) -> tuple[object, ...]:
        object_class, up = self.word(this.object_class, other.object_class)
        prop, along = self.word(this.prop, other.prop)
        ties = self.ties(this, other)
        return (
            TIES.index(ties[0]) if ties else len(TIES),
            RANKS[object_class] + RANKS[prop],
            RANKS[object_class],
            GROUPS[self.value_word(this, other)],
            (up or 0) + (along or 0),
            *_place(other),
        )

    def related(self, ref: str, *, retired: bool = False) -> list[Entry]:
        this = self.items[ref]
        others = [other for other in self.items.values() if (retired or not other.retired) and self.listed(this, other)]
        return [self.entry(this, other) for other in sorted(others, key=lambda other: self._order(this, other))]

    def counts(self, ref: str, *, retired: bool = False) -> list[Entry]:
        found: dict[tuple[str, str, str], int] = {}
        for entry in self.related(ref, retired=retired):
            words = (entry['objectClass']['word'], entry['property']['word'], entry['valueDomain']['word'])
            found[words] = found.get(words, 0) + 1
        return [
            {'objectClass': one, 'property': two, 'valueDomain': three, 'count': count}
            for (one, two, three), count in sorted(found.items(), key=lambda item: _words_order(item[0]))
        ]


def _words_order(words: tuple[str, str, str]) -> tuple[int, int, int]:
    return COMPONENT_WORDS.index(words[0]), COMPONENT_WORDS.index(words[1]), VALUE_WORDS.index(words[2])


def parents_of(state_dir: Path) -> dict[str, set[str]]:
    """The parent rows of a built NCIt state: each code with its parents."""
    found: dict[str, set[str]] = {}
    for line in (state_dir / 'parents.jsonl').read_text(encoding='utf-8').splitlines():
        row = json.loads(line)
        found.setdefault(row['code'], set()).add(row['parent'])
    return found


def fixture_rows() -> list[Element]:
    return [row for path in sorted(CADSR_FIXTURE.glob('*.xml')) for row in ElementTree.fromstring(path.read_bytes())]


def rows_of(rows: Sequence[str]) -> list[Element]:
    return list(ElementTree.fromstring(member(*rows).encode()))


# --- exports of this module's own ------------------------------------------------------------------------------------


class Row(TypedDict, total=False):
    """What a data element row may state besides its components and value domain."""

    concept: str
    """A data element concept shared by every row naming it; else the row's is its own."""
    version: str
    name: str | None
    status: str


class Export:
    """Writes data element rows whose parts keep one id for one content. A component is written as its concept codes:
    `*` marks the primary one, `~` a code of another origin, `^` one labelled CTCAE, `_` a blank the export
    writes beside the code."""

    def __init__(self) -> None:
        self.ids: dict[str, str] = {}
        self.rows: list[str] = []

    def _id(self, key: str) -> str:
        return self.ids.setdefault(key, str(50_000 + len(self.ids)))

    def _concepts(self, codes: str) -> str:
        items = ''
        for place, token in enumerate(codes.split()):
            origin = 'NCI Metathesaurus' if '~' in token else 'CTCAE' if '^' in token else NCIT
            flag = 'Yes' if '*' in token else 'No'
            code = token.rstrip('*~^').replace('_', ' ')
            items += (
                f'<ConceptDetails_ITEM><PREFERRED_NAME>{code}</PREFERRED_NAME><ORIGIN>{origin}</ORIGIN>'
                f'<EVS_SOURCE>NCI_CONCEPT_CODE</EVS_SOURCE><PRIMARY_FLAG_IND>{flag}</PRIMARY_FLAG_IND>'
                f'<DISPLAY_ORDER>{place}</DISPLAY_ORDER></ConceptDetails_ITEM>\n'
            )
        return f'<ConceptDetails>\n{items}</ConceptDetails>\n'

    def _component(self, tag: str, codes: str | None) -> str:
        if codes is None:
            return ''
        public_id = self._id(f'{tag} {codes}')
        return part(tag, public_id, f'{tag} {codes}', self._concepts(codes))

    def add(self, public_id: int, components: tuple[str | None, str | None], domain: str, **row: Unpack[Row]) -> None:
        """One data element with the object class and property `components` and the value domain of XML `domain`."""
        object_class, prop = components
        version, name = row.get('version', '1'), row.get('name', 'element')
        status, concept = row.get('status', 'RELEASED'), row.get('concept')
        shared = concept or f'{public_id}@{version}'
        concept_id = self._id(f'concept {shared}')
        parts = self._component('ObjectClass', object_class) + self._component('Property', prop)
        long_name = '' if name is None else f'<LONGNAME>{name}</LONGNAME>\n'
        self.rows.append(
            f'<DataElement num="1">\n<PUBLICID>{public_id}</PUBLICID>\n<VERSION>{version}</VERSION>\n{long_name}'
            + f'<WORKFLOWSTATUS>{status}</WORKFLOWSTATUS>\n<REGISTRATIONSTATUS>Standard</REGISTRATIONSTATUS>\n'
            + part('DATAELEMENTCONCEPT', concept_id, f'concept {concept_id}', parts)
            + f'{domain}</DataElement>\n'
        )

    def domain(  # noqa: PLR0913 (one for each part of a value domain that a test sets)
        self,
        key: str,
        values: Sequence[tuple[int, str]] = (),
        *,
        datatype: str | None = None,
        unit: str | None = None,
        representation: str | None = None,
        reference: str | None = None,
    ) -> str:
        """A value domain named `key`: with `values` (value meaning number and written text) a list, with `reference`
        one whose values the named terminology holds, else a free entry."""
        kind = 'Enumerated' if values else 'Enumerated by Reference' if reference else 'Non-enumerated'
        inner = f'<ValueDomainType>{kind}</ValueDomainType>\n'
        inner += '' if reference is None else f'<ReferenceTerminology>{reference}</ReferenceTerminology>\n'
        inner += '' if datatype is None else f'<Datatype>{datatype}</Datatype>\n'
        inner += '' if unit is None else f'<UnitOfMeasure>{unit}</UnitOfMeasure>\n'
        if representation is not None:
            concepts = self._concepts(representation)
            inner += part('Representation', self._id(f'representation {representation}'), 'r', concepts)
        if values:
            listed = ''.join(value(number, text, (MEANINGS.get(number, ''),)) for number, text in values)
            inner += f'<PermissibleValues>\n{listed}</PermissibleValues>\n'
        return part('VALUEDOMAIN', self._id(f'domain {key}'), f'domain {key}', inner)


MEANINGS: Final = {
    **{number: f'C9006{number:02}' for number in (1, 2, 5, 6, 7, 8, 9)},
    4: 'C900604, C900699',
    14: 'C900699,C900604',
    21: 'C900601',
    22: ' C900602 ',
}
"""Each value meaning number's concept codes; a number not here has none, so is a meaning of its own."""


def numbered(*numbers: int, words: Sequence[str] = ()) -> list[tuple[int, str]]:
    """Values of the meanings `numbers`, written `words`, else words no other list writes."""
    return [(number, words[place] if words else f'w{number}-{numbers}') for place, number in enumerate(numbers)]


ASKED_WORDS: Final = ('red', 'green', 'blue', ' Ärger ')
OC: Final = 'C900110* C900500'
PR: Final = 'C900210*'
FAR_OC: Final = 'C900700*'
FAR_PR: Final = 'C900701*'


FREE: Final = ('C900400*', 'C900401*')


FREE_ENTRIES: Final[tuple[tuple[int, str, str | None, str | None, str | None], ...]] = (
    (200, 'number', 'NUMBER', 'mg', None),
    *(
        (241 + place, 'number', datatype, 'mg', None)
        for place, datatype in enumerate(
            ('Integer', 'xsd:int', 'REAL', 'DOUBLE', 'Float', 'DECIMAL', 'long', 'xsd:unsignedShort', 'xsd:NUMERIC')
        )
    ),
    (201, 'number', 'NUMBER', 'mg', 'C900451*'),
    (202, 'number', 'NUMBER', 'kg', None),
    (203, 'number', 'NUMBER', None, None),
    (204, 'number', 'CHARACTER', 'mg', None),
    (207, 'number', None, 'mg', None),
    (210, 'date', 'DATE', 'mg', None),
    *(
        (251 + place, 'date', datatype, 'mg', None)
        for place, datatype in enumerate(('DATETIME', 'time', 'ISO21090TSv1.0', 'HL7TSv3', 'xsd:date'))
    ),
    (220, 'text', 'CHARACTER', 'mg', None),
    *(
        (261 + place, 'text', datatype, 'mg', None)
        for place, datatype in enumerate(('ISO21090STv1.0', 'ALPHA', 'string'))
    ),
    (230, 'rep', 'NUMBER', None, 'C900450*'),
    (231, 'rep', 'Integer', None, 'C900450*'),
    (232, 'rep', 'NUMBER', None, 'C900451*'),
    (233, 'rep', 'NUMBER', None, None),
    (234, 'rep', 'xsd:int', None, None),
    (235, 'rep', 'NUMBER', 'mg', 'C900450*'),
    (236, 'none', None, 'mg', None),
    (237, 'none', None, 'mg', 'C900450*'),
)
"""Id, data element concept, datatype, unit and representation."""


def _add_free_entries(export: Export, listed: str) -> None:
    """Free entries: each kind asked about shares a data element concept with its others. 205 is a list, 206 has the
    domain of 200."""
    for public_id, group, datatype, unit, rep in FREE_ENTRIES:
        held = export.domain(f'free {datatype} {unit} {rep}', datatype=datatype, unit=unit, representation=rep)
        export.add(public_id, FREE, held, concept=group)
    export.add(205, FREE, listed, concept='number')
    export.add(206, FREE, export.domain('free NUMBER mg None', datatype='NUMBER', unit='mg'), concept='number')


def wide_export() -> list[str]:
    """The rows of the export that holds each word, tie and reason. 100@1 is asked about for lists and components,
    200@1, 210@1, 220@1 and 230@1 for free entries."""
    export = Export()
    listed = export.domain('V1', numbered(1, 2, 3, 4, words=ASKED_WORDS))
    other = export.domain('V10', numbered(71, 72))
    same = (OC, PR)
    export.add(100, same, listed, concept='asked')

    # Value domains, each listed by the data element concept shared with 100@1.
    domains = {
        101: listed,
        102: export.domain('V2', numbered(21, 22, 3, 14)),
        103: export.domain('V3', numbered(1, 2, 3, 4, 5)),
        104: export.domain('V4', numbered(1, 2)),
        105: export.domain('V4b', numbered(1)),
        106: export.domain('V5', numbered(1, 2, 3, 6)),
        107: export.domain('V6', numbered(1, 2, 3, 6, 7)),
        108: export.domain('V7', numbered(1, 2, 3, 6, 7, 8)),
        109: export.domain('V8', numbered(1, 31, 32, 33, 34, words=('RED', ' green', 'Blue', 'x', 'y'))),
        110: export.domain('V9', numbered(41, 42, 43, 44, words=('red', 'green', 'x', 'y'))),
        111: other,
        112: export.domain('F1', datatype='NUMBER', unit='mg'),
        113: export.domain('V11', numbered(51, 52, 53, 54, words=('RED', 'GREEN\u00a0', '\u2003BLUE', 'ärger'))),
        114: export.domain('V12', numbered(1, 2, 3, 4, words=('', ' ', '', ' '))),
        115: export.domain('V13', numbered(1, 2, words=('', ' '))),
        116: export.domain('V14', numbered(81, 82), datatype='NUMBER', unit='mg'),  # 112's type and unit, but a list
    }
    for public_id, held in domains.items():
        export.add(public_id, same, held, concept='asked')

    # Object classes and properties, each with a data element concept of its own.
    components: dict[int, tuple[str | None, str | None]] = {
        121: ('C900500 C900110*', PR),
        122: ('C900110 C900500', PR),
        123: ('C900111', PR),
        124: ('C900110* C900501', PR),
        125: ('C900111*', PR),
        126: ('C900113*', PR),
        127: ('C900112*', PR),
        128: ('C900100*', PR),
        129: ('C900090*', PR),
        130: ('C900120*', PR),
        131: ('C900130*', PR),
        132: ('C900999*', PR),
        133: ('C900111*~', PR),
        134: (None, PR),
        135: (None, PR),
        136: ('_C900110_* C900500_', PR),
        141: (OC, 'C900211*'),
        142: (OC, 'C900200*'),
        143: (OC, 'C900220*'),
        144: (OC, None),
        145: (OC, 'C900210* C900501'),
        151: ('C900111*', 'C900210* C900501'),
        152: ('C900110* C900501', 'C900200*'),
        161: ('C900111*', 'C900220*'),
        162: ('C900111', 'C900210* C900501'),
        163: ('C900120*', 'C900220*'),
        164: ('C900111*~', 'C900211*'),
        165: ('C900111*', 'C900211*~'),
        171: ('C900110*', 'C900500 C900210*'),
        172: ('C900210*', OC),
    }
    for public_id, pair in components.items():
        export.add(public_id, pair, other)
    export.add(100, (FAR_OC, FAR_PR), other, version='2')

    # Unrelated components: only the value domains can list these.
    for public_id, key in {181: 101, 182: 104, 183: 105, 184: 107, 185: 108, 186: 113, 187: 103}.items():
        export.add(public_id, (FAR_OC, FAR_PR), domains[key])

    # The same free domain is no reason.
    free = export.domain('F9', datatype='CHARACTER')
    export.add(190, ('C900800*', 'C900801*'), free)
    export.add(191, ('C900810*', 'C900811*'), free)

    # Retired ones, listed only with `retired=include`.
    export.add(195, same, listed, status=RETIRED)
    export.add(196, same, other, status=RETIRED)

    # Ties in every other respect: the order is left to the long name, the id and the version.
    for public_id, version, name in (
        (300, '10', 'Same'),
        (300, '2.31', 'Same'),
        (300, '2.4', 'Same'),
        (300, '2', 'Same'),
        (10, '1', 'Same'),
        (9, '1', 'Same'),
        (8, '1', None),
        (11, '1', 'alpha'),
        (12, '1', 'Zeta'),
    ):
        export.add(public_id, same, other, version=version, name=name)

    _add_free_entries(export, listed)
    return export.rows


# --- synthetic releases ----------------------------------------------------------------------------------------------

HIERARCHY: Final[dict[str, tuple[str, ...]]] = {
    'C900090': (),
    'C900100': ('C900090',),
    'C900110': ('C900100',),
    'C900111': ('C900110',),
    'C900112': ('C900111', 'C900110'),
    'C900113': ('C900111',),
    'C900120': ('C900100',),
    'C900130': (),
    'C900200': (),
    'C900210': ('C900200',),
    'C900211': ('C900210',),
    'C900220': ('C900200',),
}
"""`C900130` is retired and has no parent; `C900999` is absent."""


def release_text(version: str, hierarchy: dict[str, tuple[str, ...]]) -> str:
    declarations = (
        declaration('owl:AnnotationProperty', 'P108', 'Preferred_Name')
        + declaration('owl:AnnotationProperty', 'P310', 'Concept_Status')
        + STATUS_LIST
    )
    concepts = ''.join(
        klass(code, f'<P108>{code}</P108>', DEPRECATED if code == 'C900130' else '', *map(parent, above))
        for code, above in hierarchy.items()
    )
    return document(declarations + concepts, version=version)


def built_release(directory: Path, version: str, hierarchy: dict[str, tuple[str, ...]]) -> Path:
    directory.mkdir()
    return build_document(directory, release_text(version, hierarchy))


MOVED: Final = HIERARCHY | {'C900111': ('C900120',)}
"""The second release: C900111, and so C900113, no longer below C900110."""


def load_releases(database: Database, directory: Path) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """26.09d, current, and `SYNTHETIC_VERSION` with `MOVED`; the parent rows of each."""
    first = built_release(directory / 'release', FIXTURE_VERSION, HIERARCHY)
    second = built_release(directory / 'other', SYNTHETIC_VERSION, MOVED)
    _ = load_current(database, first, second)
    return parents_of(first), parents_of(second)


@dataclass(frozen=True)
class Served:
    """A running service and the second reading of what it serves."""

    client: TestClient
    reading: Reading


@pytest.fixture
def wide(database: Database, reader: Reader, tmp_path: Path) -> Iterator[Served]:
    """The service over the wide export and two synthetic releases, 26.09d current."""
    del reader
    parents, _ = load_releases(database, tmp_path)
    rows = wide_export()
    load_export(database, tmp_path / 'export', *rows)
    with running_service() as client:
        yield Served(client, Reading(rows_of(rows), parents))


# --- reading the routes ----------------------------------------------------------------------------------------------


def listed_by(client: TestClient, ref: str, query: str = '') -> list[Entry]:
    """Every entry of the list, all pages walked."""
    url = related_path(ref, query)
    return walk(client, url, 'related', answered(client, url)['total'])


def _unchecked(field: object) -> object:
    if not isinstance(field, dict) or 'concepts' not in field:
        return cast('object', field)
    fields = cast('dict[str, object]', field)
    listed = cast('list[dict[str, object]]', fields['concepts'])
    held = [{name: each for name, each in concept.items() if name != 'check'} for concept in listed]
    return {**fields, 'concepts': held}


def cleaned(entries: list[Entry]) -> list[Entry]:
    """The entries as the second reading writes them: it reads the XML alone, not what a release says of a code."""
    return plain([{name: _unchecked(field) for name, field in entry.items()} for entry in entries])


def assert_same_as_reading(client: TestClient, reading: Reading, ref: str, *, retired: bool) -> None:
    query = 'retired=include' if retired else ''
    expected = reading.related(ref, retired=retired)

    entries = listed_by(client, ref, query)
    counted = answered(client, counts_path(ref, query))

    assert [(each['id'], each['version']) for each in entries] == [(e['id'], e['version']) for e in expected], ref
    assert cleaned(entries) == expected, ref
    assert answered(client, related_path(ref, query))['total'] == len(expected), ref
    assert counted['total'] == len(expected), ref
    words = [(row['objectClass'], row['property'], row['valueDomain']) for row in counted['counts']]
    wanted = reading.counts(ref, retired=retired)
    assert sorted(counted['counts'], key=json.dumps) == sorted(wanted, key=json.dumps), ref
    # Where `not-related` stands among the value domain words is not said: the others are in order.
    ordered = [each for each in words if each[2] != 'not-related']
    assert ordered == sorted(ordered, key=_words_order), ref


# --- the second reading itself ---------------------------------------------------------------------------------------

# What was worked out by hand of 100@1: the words of object class, property and value domain, and the ties.
CONCEPT_TIE: Final = ('same-data-element-concept',)
DIVIDED: Final = ('same-concepts-divided-differently',)
SAME: Final = ('same-concepts', 'same-concepts')
BY_HAND: Final[dict[str, tuple[str, str, str, tuple[str, ...]]]] = {
    **{
        f'{number}@1': (*SAME, word, CONCEPT_TIE)
        for number, word in {
            101: 'same-value-domain',
            102: 'same-meanings',
            103: 'all-meanings-and-more',
            104: 'part-of-meanings',
            105: 'part-of-meanings',
            106: 'half-or-more',
            107: 'half-or-more',
            108: 'some-in-common',
            109: 'same-words',
            110: 'not-related',
            111: 'not-related',
            112: 'not-related',
            113: 'same-words',
            114: 'same-meanings',
            115: 'part-of-meanings',
            116: 'not-related',
        }.items()
    },
    **{
        f'{number}@1': (first, second, 'not-related', ())
        for number, (first, second) in {
            121: SAME,
            122: SAME,
            123: ('no-primary-concept', 'same-concepts'),
            124: ('same-primary-concept', 'same-concepts'),
            125: ('narrower', 'same-concepts'),
            126: ('narrower', 'same-concepts'),
            127: ('narrower', 'same-concepts'),
            128: ('broader', 'same-concepts'),
            129: ('broader', 'same-concepts'),
            130: ('not-related', 'same-concepts'),
            131: ('not-related', 'same-concepts'),
            132: ('not-related', 'same-concepts'),
            133: ('not-related', 'same-concepts'),
            134: ('no-primary-concept', 'same-concepts'),
            135: ('no-primary-concept', 'same-concepts'),
            136: SAME,
            141: ('same-concepts', 'narrower'),
            142: ('same-concepts', 'broader'),
            143: ('same-concepts', 'not-related'),
            144: ('same-concepts', 'no-primary-concept'),
            145: ('same-concepts', 'same-primary-concept'),
            151: ('narrower', 'same-primary-concept'),
            152: ('same-primary-concept', 'broader'),
        }.items()
    },
    '100@2': ('not-related', 'not-related', 'not-related', ('other-version',)),
    '171@1': ('same-primary-concept', 'same-primary-concept', 'not-related', DIVIDED),
    '172@1': ('not-related', 'not-related', 'not-related', DIVIDED),
    '181@1': ('not-related', 'not-related', 'same-value-domain', ()),
    '205@1': ('not-related', 'not-related', 'same-value-domain', ()),
    '182@1': ('not-related', 'not-related', 'part-of-meanings', ()),
    '184@1': ('not-related', 'not-related', 'half-or-more', ()),
    '187@1': ('not-related', 'not-related', 'all-meanings-and-more', ()),
    **dict.fromkeys(('8@1', '9@1', '10@1', '11@1', '12@1'), (*SAME, 'not-related', ())),
    **{f'300@{version}': (*SAME, 'not-related', ()) for version in ('2', '2.4', '2.31', '10')},
}
"""So 161 to 163 (one component alone related), 164 and 165 (as well: the other code is of another origin than NCIt),
183 and 185 (below half of the meanings), 186 (the same words alone), 190 and 191, every free entry's element but 205
(whose domain is 100@1's) and 195 and 196 (retired) are not listed."""
FREE_BY_HAND: Final[dict[str, dict[str, str]]] = {
    '200@1': {
        **{f'{number}@1': 'same-kind-of-entry' for number in (201, *range(241, 250))},
        **{f'{number}@1': 'not-related' for number in (202, 203, 204, 205, 207)},
        '206@1': 'same-value-domain',
    },
    '210@1': {f'{number}@1': 'same-kind-of-entry' for number in range(251, 256)},
    '220@1': {f'{number}@1': 'same-kind-of-entry' for number in range(261, 264)},
    '230@1': {
        '231@1': 'same-kind-of-entry',
        **{f'{number}@1': 'not-related' for number in (232, 233, 234, 235)},
    },
    '233@1': {f'{number}@1': 'not-related' for number in (230, 231, 232, 234, 235)},
    '236@1': {'237@1': 'not-related'},
}


def test_the_second_reading_gives_what_was_worked_out_by_hand() -> None:
    """A check of this module's oracle, not of the service: given the wide export's rows and hierarchy, when the
    second reading reads them, then it gives the words, ties, steps, shares and order written here."""
    reading = Reading(rows_of(wide_export()), {code: set(above) for code, above in HIERARCHY.items() if above})

    found = {f'{e["id"]}@{e["version"]}': e for e in reading.related('100@1')}

    assert {
        ref: (e['objectClass']['word'], e['property']['word'], e['valueDomain']['word'], tuple(e.get('ties', ())))
        for ref, e in found.items()
    } == BY_HAND
    steps = {ref: found[ref]['objectClass']['steps'] for ref in ('125@1', '126@1', '127@1', '128@1', '129@1')}
    assert steps == {'125@1': 1, '126@1': 2, '127@1': 1, '128@1': 1, '129@1': 2}
    assert found['134@1']['objectClass'] == {'word': 'no-primary-concept'}
    assert found['108@1']['valueDomain']['meanings'] == {'common': 3, 'together': 7}
    assert found['109@1']['valueDomain']['written'] == {'common': 3, 'together': 6}
    assert found['109@1']['valueDomain']['meanings'] == {'common': 1, 'together': 8}
    undivided = next(e for e in reading.related('134@1') if e['id'] == '135')
    assert 'ties' not in undivided  # both without an object class
    for ref, words in FREE_BY_HAND.items():
        said = {f'{e["id"]}@1': e['valueDomain']['word'] for e in reading.related(ref)}
        assert {other: said.get(other) for other in words} == words, ref
    order = list(found)
    assert order[0] == '100@2'
    assert order.index('108@1') < order.index('109@1') < order.index('111@1') < order.index('172@1')
    assert order.index('172@1') < order.index('121@1')
    ties_alone = [ref for ref in order if ref.split('@')[0] in {'8', '9', '10', '11', '12', '300'}]
    assert ties_alone == ['9@1', '10@1', '300@2', '300@2.31', '300@2.4', '300@10', '12@1', '11@1', '8@1']
    assert {f'{e["id"]}@{e["version"]}' for e in reading.related('100@1', retired=True)} - set(found) == {
        '195@1',
        '196@1',
    }


# --- the routes against the second reading ---------------------------------------------------------------------------


@pytest.mark.parametrize('retired', [False, True], ids=['without retired', 'retired=include'])
def test_every_element_of_the_wide_export_lists_and_counts_what_the_second_reading_gives(
    wide: Served, *, retired: bool
) -> None:
    """Given every word, tie and reason for being listed, when each element's list and counts are read, then entries,
    order, total and counts are the second reading's."""
    for ref in wide.reading.items:
        assert_same_as_reading(wide.client, wide.reading, ref, retired=retired)


@pytest.mark.parametrize('retired', [False, True], ids=['without retired', 'retired=include'])
def test_every_element_of_the_fixture_lists_and_counts_what_the_second_reading_gives(
    database: Database, reader: Reader, tmp_path: Path, *, retired: bool
) -> None:
    del reader
    _ = load_fixture_state(database, tmp_path)
    _ = load_registry_state(database, tmp_path)
    reading = Reading(fixture_rows(), parents_of(tmp_path / 'state'))
    assert len(reading.items) == 36

    with running_service() as client:
        for ref in reading.items:
            assert_same_as_reading(client, reading, ref, retired=retired)


def test_the_list_is_symmetric_over_every_pair_of_the_wide_export(wide: Served) -> None:
    """Given `retired=include`, then A lists B exactly if B lists A, whatever each lacks."""
    listed = {
        ref: {f'{e["id"]}@{e["version"]}' for e in listed_by(wide.client, ref, 'retired=include')}
        for ref in wide.reading.items
    }

    one_way = [(a, b) for a, others in listed.items() for b in others if a not in listed[b]]

    assert one_way == []
    assert listed['100@1'], 'the lists are empty'


@pytest.mark.parametrize('ref', ['134@1', '144@1', '123@1', '122@1'])
def test_an_element_without_a_component_or_a_primary_concept_is_listed_and_lists_back(wide: Served, ref: str) -> None:
    """Given an element whose concept lacks an object class or a property, or whose component marks no primary
    concept, then it has a list of its own, and each element on it lists it back."""
    entries = listed_by(wide.client, ref)

    assert '100@1' in {f'{e["id"]}@{e["version"]}' for e in entries}
    assert cleaned(entries) == wide.reading.related(ref)
    assert ref in {f'{e["id"]}@{e["version"]}' for e in listed_by(wide.client, '100@1')}


def test_an_element_without_a_value_domain_is_listed_by_what_else_ties_it_and_lists_back(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given two versions of one element, only the first with a value domain, and another element without one that has
    the same object class, then each lists and counts the other two, and the groups count them as well."""
    del reader
    export = Export()
    export.add(300, (OC, PR), export.domain('listed', numbered(1, 2)))
    export.add(300, (FAR_OC, FAR_PR), '', version='2')
    export.add(301, (OC, FAR_PR), '')
    load_export(database, tmp_path / 'export', *export.rows)
    reading = Reading(rows_of(export.rows), None)

    with running_service() as client:
        for ref in ('300@1', '300@2', '301@1'):
            assert_same_as_reading(client, reading, ref, retired=False)
            others = {'300@1', '300@2', '301@1'} - {ref}
            assert {f'{e["id"]}@{e["version"]}' for e in listed_by(client, ref)} == others, ref
            groups = answered(client, f'/registry/data-elements/{ref}/related-groups')
            assert (groups['total'], groups['valueDomain']['otherwise']) == (2, 2), ref


# --- the answer ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize('suffix', [related_path, counts_path], ids=['list', 'counts'])
def test_an_answer_names_the_export_its_licence_the_element_the_release_and_that_oncospec_worked_it_out(
    wide: Served, suffix: Callable[..., str]
) -> None:
    """Given a release current, when 100@1 is asked about, then the answer names the export and its licence, the
    element, `own` with the rule's name and version and a note naming the half and the 1,000, and the release whose
    hierarchy was read."""
    body = answered(wide.client, suffix('100@1'))

    assert body['state'] == {'registry': 'cadsr', 'version': OWN_DAY}
    assert body['license'] == license_for(OWN_DAY)
    assert body['dataElement'] == {'id': '100', 'version': '1', 'longName': 'element'}
    note = body['own'].pop('note')
    assert 'half' in note
    assert '1,000' in note or '1000' in note
    assert 'retired concept is compared as it is' in note
    assert body['own'] == {'rule': 'related data elements', 'version': '1'}
    hierarchy = body['hierarchyOf']
    assert set(hierarchy) == {'terminology', 'version', 'date', 'license'}
    assert (hierarchy['terminology'], hierarchy['version'], hierarchy['date']) == (
        'ncit',
        FIXTURE_VERSION,
        'September 28, 2026',
    )
    assert hierarchy['license']['spdx'] == 'CC-BY-4.0'
    assert FIXTURE_VERSION in hierarchy['license']['attribution']
    assert 'history' not in hierarchy['license']['attribution']  # nothing of the history file is in the answer
    assert 'noHierarchy' not in body


def test_an_entry_of_the_list_holds_each_of_its_fields(wide: Served) -> None:
    """Literals for 125@1 seen from 100@1: its ids are the export's, so they are taken from the second reading, and
    everything said about it is written out."""
    entry = next(e for e in listed_by(wide.client, '100@1') if e['id'] == '125')
    expected = wide.reading.entry(wide.reading.items['100@1'], wide.reading.items['125@1'])

    assert set(entry) == {
        'id',
        'version',
        'longName',
        'workflowStatus',
        'registrationStatus',
        'objectClass',
        'property',
        'valueDomain',
    }
    object_class = entry['objectClass']
    assert (object_class['word'], object_class['steps']) == ('narrower', 1)
    assert object_class['id'] == expected['objectClass']['id']
    assert cleaned(object_class['concepts']) == [
        {
            'system': NCIT,
            'code': 'C900111',
            'role': 'object class',
            'source': 'NCI_CONCEPT_CODE',
            'primary': True,
            'order': '0',
            'check': {'stage': 'active', 'name': 'C900111'},
        }
    ]
    assert entry['property']['word'] == 'same-concepts'
    assert 'steps' not in entry['property']
    domain = entry['valueDomain']
    assert (domain['word'], domain['type'], domain['valueCount']) == ('not-related', 'Enumerated', 2)
    assert domain['meanings'] == {'common': 0, 'together': 6}
    assert domain['written'] == {'common': 0, 'together': 6}
    assert 'datatype' not in domain
    assert 'unitOfMeasure' not in domain


# --- the 1,000 -------------------------------------------------------------------------------------------------------


def _common_rows() -> list[str]:
    """1@1 and 2@1 share a domain of one meaning (C900601), and unrelated components. Fillers hold that meaning
    among two others, so below half; with them five elements that are not retired hold it, and two retired ones do.
    3@1 has that meaning and one nothing else holds."""
    export = Export()

    def add(public_id: int, key: str, values: list[tuple[int, str]], status: str = 'RELEASED') -> None:
        codes = (f'C90{public_id:04}*', f'C91{public_id:04}*')
        export.add(public_id, codes, export.domain(key, values), status=status)

    add(1, 'one', numbered(1))
    add(2, 'two', numbered(21))
    add(3, 'three', numbered(1, 81))
    for public_id in (5, 6):
        add(public_id, f'filler {public_id}', numbered(1, 1000 + public_id, 2000 + public_id))
    for public_id in (8, 9):
        add(public_id, f'retired {public_id}', numbered(1, 1000 + public_id, 2000 + public_id), RETIRED)
    return export.rows


@pytest.mark.parametrize('case', [(5, ['2@1', '3@1']), (4, [])], ids=['at the limit', 'one over'])
def test_a_shared_meaning_lists_an_element_only_while_at_most_the_limit_of_elements_hold_it(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: tuple[int, list[str]]
) -> None:
    """Given a meaning five elements that are not retired hold (and two retired ones), when the limit is five, then
    the elements sharing half of their meanings through it are listed; when it is four, they are not."""
    del reader
    limit, listed = case
    load_export(database, tmp_path / 'export', *_common_rows())
    with running_service() as client:
        _ = answered(client, related_path('1@1'))
        monkeypatch.setattr(LIMIT, limit)

        found = [f'{e["id"]}@{e["version"]}' for e in listed_by(client, '1@1')]
        counted = answered(client, counts_path('1@1'))['total']

    assert sorted(found) == listed
    assert counted == len(listed)


def test_one_rare_meaning_among_the_shared_ones_is_enough(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given two elements sharing a meaning held by more than the limit and one held by them alone, then each lists
    the other."""
    del reader
    export = Export()
    both = numbered(1, 81)
    fillers = {public_id: numbered(1, 1000 + public_id, 2000 + public_id) for public_id in (5, 6, 7)}
    for public_id, values in {1: both, 2: both, **fillers}.items():
        codes = (f'C90{public_id:04}*', f'C91{public_id:04}*')
        export.add(public_id, codes, export.domain(f'domain {public_id}', values))
    load_export(database, tmp_path / 'export', *export.rows)

    with running_service() as client:
        _ = answered(client, related_path('1@1'))
        monkeypatch.setattr(LIMIT, 2)

        assert [e['id'] for e in listed_by(client, '1@1')] == ['2']
        assert [e['id'] for e in listed_by(client, '2@1')] == ['1']


# --- filters ---------------------------------------------------------------------------------------------------------

FILTERS: Final = (
    'objectClass=narrower',
    'property=broader',
    'valueDomain=same-words',
    'objectClass=narrower,broader',
    'objectClass=broader,narrower',
    'valueDomain=not-related,same-meanings,half-or-more',
    'objectClass=same-concepts&property=not-related',
    'objectClass=same-concepts&property=same-concepts&valueDomain=some-in-common,part-of-meanings',
    'objectClass=same-primary-concept&valueDomain=same-value-domain',
    f'objectClass={",".join(COMPONENT_WORDS)}&property={",".join(COMPONENT_WORDS)}&valueDomain={",".join(VALUE_WORDS)}',
)


def _passes(entry: Entry, query: str) -> bool:
    asked = dict(each.split('=') for each in query.split('&'))
    return all(entry[name]['word'] in words.split(',') for name, words in asked.items())


@pytest.mark.parametrize('query', FILTERS)
def test_filters_leave_the_entries_with_one_of_each_filters_words_in_the_lists_order(wide: Served, query: str) -> None:
    """Given filters alone and together, then the list and its total are those of the unfiltered list that have one of
    the words of each filter."""
    expected = [e for e in wide.reading.related('100@1') if _passes(e, query)]

    entries = listed_by(wide.client, '100@1', query)

    assert cleaned(entries) == expected
    assert answered(wide.client, related_path('100@1', query))['total'] == len(expected)


def test_words_that_occur_nowhere_leave_an_empty_list(wide: Served) -> None:
    body = answered(wide.client, related_path('100@1', 'objectClass=broader&property=broader'))

    assert (body['total'], body['related'], body['next'], body['nextCursor']) == (0, [], None, None)


@pytest.mark.parametrize('retired', ['', 'retired=include'], ids=['without retired', 'retired=include'])
def test_each_count_is_the_total_of_the_list_filtered_by_its_three_words(wide: Served, retired: str) -> None:
    """Given the counts of 100@1, then each combination's list has that total, and their sum is the unfiltered
    total."""
    body = answered(wide.client, counts_path('100@1', retired))

    assert body['counts']
    for row in body['counts']:
        query = '&'.join(f'{name}={row[name]}' for name in ('objectClass', 'property', 'valueDomain'))
        listed = answered(wide.client, related_path('100@1', f'{query}&{retired}' if retired else query))
        assert listed['total'] == row['count'], row
    assert sum(row['count'] for row in body['counts']) == body['total']
    assert body['total'] == answered(wide.client, related_path('100@1', retired))['total']


def test_retired_elements_are_listed_only_with_retired_include_and_a_retired_one_may_be_asked_about(
    wide: Served,
) -> None:
    without = {e['id'] for e in listed_by(wide.client, '100@1')}
    included = {e['id'] for e in listed_by(wide.client, '100@1', 'retired=include')}

    assert included - without == {'195', '196'}
    assert answered(wide.client, related_path('195@1'))['total'] > 0


BAD_FILTERS: Final = (
    'objectClass=',
    'objectClass=unknown',
    'objectClass=narrower,',
    'objectClass=,narrower',
    'objectClass=narrower,,broader',
    'objectClass=narrower,narrower',
    'objectClass=same-meanings',
    'property=half-or-more',
    'valueDomain=narrower',
    'valueDomain=Not-Related',
    'valueDomain=',
    'objectClass=narrower&objectClass=broader',
    'retired=',
    'retired=exclude',
    'retired=true',
    'retired=include,include',
    'retired=include&retired=include',
    'view=full',
)


@pytest.mark.parametrize('query', BAD_FILTERS)
def test_a_filter_word_that_is_unknown_empty_or_repeated_is_an_invalid_request(wide: Served, query: str) -> None:
    _ = assert_problem(wide.client.get(related_path('100@1', query)), '/problems/invalid-request')


@pytest.mark.parametrize(
    'query',
    ['objectClass=narrower', 'property=broader', 'valueDomain=same-words', 'retired=', 'retired=exclude', 'view=full'],
)
def test_the_counts_take_no_filter(wide: Served, query: str) -> None:
    _ = assert_problem(wide.client.get(counts_path('100@1', query)), '/problems/invalid-request')


# --- which NCIt release ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize('suffix', [related_path, counts_path], ids=['list', 'counts'])
def test_a_named_release_gives_its_own_narrower_and_broader(
    database: Database, reader: Reader, tmp_path: Path, suffix: Callable[..., str]
) -> None:
    """Given a second release in which C900111 is no longer below C900110, when it is named, then the words are read
    from its hierarchy and the answer names it; unnamed, from the current one, and `Content-Location` names that."""
    del reader
    parents, moved = load_releases(database, tmp_path)
    rows = wide_export()
    load_export(database, tmp_path / 'export', *rows)
    current, other = Reading(rows_of(rows), parents), Reading(rows_of(rows), moved)
    assert current.counts('100@1') != other.counts('100@1')

    with running_service() as client:
        unnamed = client.get(suffix('100@1'))
        named = client.get(suffix('100@1', f'terminology=ncit@{SYNTHETIC_VERSION}'))
        entries = listed_by(client, '100@1', f'terminology=ncit@{SYNTHETIC_VERSION}')
        counts = answered(client, counts_path('100@1', f'terminology=ncit@{SYNTHETIC_VERSION}'))

    assert (unnamed.status_code, named.status_code) == (200, 200), unnamed.text
    assert unnamed.json()['hierarchyOf']['version'] == FIXTURE_VERSION
    assert location(unnamed) == (suffix('100@1'), {'terminology': [f'ncit@{FIXTURE_VERSION}']})
    assert named.json()['hierarchyOf']['version'] == SYNTHETIC_VERSION
    assert location(named) is None
    assert cleaned(entries) == other.related('100@1')
    assert sorted(counts['counts'], key=json.dumps) == sorted(other.counts('100@1'), key=json.dumps)


def test_with_no_release_current_nothing_is_narrower_or_broader_and_the_answer_says_so(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given no NCIt release, then `noHierarchy` stands for `hierarchyOf`, no word is `narrower` or `broader`, the
    lists and counts are the second reading's without a hierarchy, and no `Content-Location` is named."""
    del reader
    rows = wide_export()
    load_export(database, tmp_path / 'export', *rows)
    reading = Reading(rows_of(rows), None)

    with running_service() as client:
        responses = [client.get(related_path('100@1')), client.get(counts_path('100@1'))]
        for ref in ('100@1', '151@1', '161@1'):
            assert_same_as_reading(client, reading, ref, retired=False)

    for response in responses:
        assert response.status_code == 200, response.text
        assert response.json()['noHierarchy']
        assert 'hierarchyOf' not in response.json()
        assert 'content-location' not in response.headers
    words = {row[name] for row in responses[1].json()['counts'] for name in ('objectClass', 'property')}
    assert words.isdisjoint({'narrower', 'broader'})
    checks = [
        concept.get('check')
        for entry in responses[0].json()['related']
        for part in ('objectClass', 'property')
        for concept in entry[part].get('concepts', [])
    ]
    assert checks
    assert set(checks) == {None}


# --- the concepts of a row -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('number', 'code', 'check'),
    [
        ('125', 'C900111', {'stage': 'active', 'name': 'C900111'}),
        ('131', 'C900130', {'stage': 'retired', 'name': 'C900130'}),
        ('132', 'C900999', {'stage': 'absent'}),
        ('133', 'C900111', None),
    ],
    ids=['active', 'retired', 'not in the release', 'another origin than NCIt'],
)
def test_a_rows_references_to_ncit_are_checked_against_the_release_of_the_hierarchy(
    wide: Served, number: str, code: str, check: dict[str, str] | None
) -> None:
    """Given a release current, when the list of 100@1 is read, then each reference to NCIt of a row's object class
    and property says what that release holds of it, and another reference says nothing."""
    entry = next(e for e in listed_by(wide.client, '100@1') if e['id'] == number)

    (concept,) = entry['objectClass']['concepts']
    assert (concept['code'], concept.get('check')) == (code, check)
    assert [each['check']['stage'] for each in entry['property']['concepts']] == ['active']


def test_reading_a_page_takes_as_many_statements_with_forty_rows_as_with_one(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given one element related to one and one related to forty, each row with a retired concept and one of its own,
    when their lists are read, then both take the same number of statements."""
    del reader
    _ = load_releases(database, tmp_path)
    export = Export()
    free = export.domain('free')
    for asked, first, count in ((1, 100, 1), (2, 200, 40)):
        codes = (f'C900130* C9008{asked:02}', f'C9009{asked:02}*')
        export.add(asked, codes, free)
        for number in range(first, first + count):
            export.add(number, (f'{codes[0]} C90{number:04}', codes[1]), free)
    load_export(database, tmp_path / 'export', *export.rows)
    taken: list[int] = []

    with running_service() as client:
        for ref, count in (('1@1', 1), ('2@1', 40)):
            with monkeypatch.context() as patch:
                handed = rows_read(patch)
                body = answered(client, related_path(ref))
                taken.append(len(handed))
            assert [e['objectClass']['concepts'][0]['check']['stage'] for e in body['related']] == ['retired'] * count

    assert taken[0] == taken[1], taken


def test_a_row_whose_values_another_terminology_holds_names_it(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a related element whose value domain is enumerated by reference, then its row says so and names the
    terminology as the export writes it."""
    del reader
    export = Export()
    export.add(300, (OC, PR), export.domain('free'))
    export.add(301, (OC, PR), export.domain('kept', reference='Invented Terms|C900999'))
    load_export(database, tmp_path / 'export', *export.rows)

    with running_service() as client:
        (entry,) = listed_by(client, '300@1')

    domain = entry['valueDomain']
    assert (domain['type'], domain['valueCount']) == ('Enumerated by Reference', 0)
    assert domain['referenceTerminology'] == 'Invented Terms|C900999'


# --- pages and cursors -----------------------------------------------------------------------------------------------


def many_rows() -> list[str]:
    """1@1 has 250 others of its data element concept (ids 1001 on), about half with its value domain, and 50 retired
    ones besides; 2@1 has exactly 100 (ids 3001 on), related to none of those."""
    export = Export()
    one = export.domain('one', numbered(1, 2))
    other = export.domain('other', numbered(71, 72))
    two = export.domain('two', numbered(5, 6))
    for asked, concept, first, count, codes, domains in (
        (1, 'a', 1001, 250, (OC, PR), (one, other)),
        (2, 'b', 3001, 100, (FAR_OC, FAR_PR), (two, two)),
    ):
        export.add(asked, codes, domains[0], concept=concept)
        for place in range(count):
            number = first + (place * 7) % count
            held = domains[0] if number % 2 else domains[1]
            export.add(number, codes, held, concept=concept, name=f'n{number % 9}')
    for number in range(2001, 2051):
        export.add(number, (OC, PR), one, concept='a', status=RETIRED)
    return export.rows


@pytest.fixture
def many(database: Database, reader: Reader, tmp_path: Path) -> Iterator[Served]:
    del reader
    parents, _ = load_releases(database, tmp_path)
    rows = many_rows()
    load_export(database, tmp_path / 'export', *rows)
    with running_service() as client:
        yield Served(client, Reading(rows_of(rows), parents))


WALKS: Final = {
    'no filter': '',
    'retired=include': 'retired=include',
    'a filter': 'valueDomain=same-value-domain',
    'a release named': f'terminology=ncit@{FIXTURE_VERSION}',
}


@pytest.mark.parametrize('walked', WALKS)
def test_next_and_next_cursor_walk_the_list_in_pages_of_a_hundred_stating_the_total(many: Served, walked: str) -> None:
    query = WALKS[walked]
    path = related_path('1@1', query)
    expected = many.reading.related('1@1', retired='include' in query)
    if 'valueDomain' in query:
        expected = [e for e in expected if _passes(e, query)]
    assert len(expected) > PAGE

    followed = walk(many.client, path, 'related', len(expected))
    pages = [answered(many.client, path)]
    while (cursor := pages[-1]['nextCursor']) is not None:
        assert len(pages) <= len(expected) // PAGE
        pages.append(answered(many.client, with_query(path, f'cursor={cursor}')))

    assert cleaned(followed) == expected
    assert [each for page in pages for each in page['related']] == followed
    full, rest = divmod(len(expected), PAGE)
    assert [len(page['related']) for page in pages] == [PAGE] * full + ([rest] if rest else [])
    assert {page['total'] for page in pages} == {len(expected)}
    assert pages[-1]['next'] is None


def test_a_list_of_exactly_a_page_names_no_next_one(many: Served) -> None:
    body = answered(many.client, related_path('2@1'))

    assert (body['total'], len(body['related']), body['next'], body['nextCursor']) == (PAGE, PAGE, None, None)


def test_a_page_that_ends_at_a_version_no_other_element_has_is_followed_right_after_it(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given 101 related elements alike but for their ids, the hundredth alone at version 2, then `next` of the first
    page leads to the one element after it."""
    del reader
    export = Export()
    listed = export.domain('one', numbered(1, 2))
    export.add(1, (OC, PR), listed, concept='a')
    for number in range(1001, 1102):
        export.add(number, (OC, PR), listed, concept='a', version='2' if number == 1100 else '1')
    load_export(database, tmp_path / 'export', *export.rows)

    with running_service() as client:
        first = answered(client, related_path('1@1'))
        second = answered(client, first['next'])

    assert (first['related'][-1]['id'], first['related'][-1]['version']) == ('1100', '2')
    assert [(each['id'], each['version']) for each in second['related']] == [('1101', '1')]


FILTERED: Final = (
    'objectClass=same-concepts,narrower&property=same-concepts,broader'
    '&valueDomain=same-value-domain,not-related&retired=include'
)
ASKED_FOR: Final[dict[str, tuple[str, dict[str, list[str]]]]] = {
    'no filter': ('', {}),
    'every filter and retired': (
        FILTERED,
        {
            'objectClass': ['same-concepts,narrower'],
            'property': ['same-concepts,broader'],
            'valueDomain': ['same-value-domain,not-related'],
            'retired': ['include'],
        },
    ),
}


@pytest.mark.parametrize('asked', ASKED_FOR)
def test_the_links_of_a_page_name_the_release_and_what_was_asked_and_lead_to_the_same_answers(
    many: Served, asked: str
) -> None:
    """Given a first and a second page read with no release named, then `next` and each `Content-Location` hold the
    release, what was asked and the page's cursor, nothing else, and reading an address gives the body it stands
    for."""
    query, said = ASKED_FOR[asked]
    path, bare = related_path('1@1', query), related_path('1@1')
    said = said | {'terminology': [f'ncit@{FIXTURE_VERSION}']}

    first = many.client.get(path)
    assert first.status_code == 200, first.text
    cursor = first.json()['nextCursor']
    second = many.client.get(with_query(path, f'cursor={cursor}'))
    assert second.status_code == 200, second.text

    assert linked(first.json()['next']) == (bare, said | {'cursor': [cursor]})
    assert location(first) == (bare, said)
    assert location(second) == (bare, said | {'cursor': [cursor]})
    assert answered(many.client, first.headers['content-location']) == first.json()
    assert answered(many.client, first.json()['next']) == second.json()
    assert answered(many.client, second.headers['content-location']) == second.json()


@pytest.mark.parametrize('query', ['', 'retired=include'], ids=['without retired', 'retired=include'])
def test_the_content_location_of_the_counts_names_the_release_and_leads_to_the_same_answer(
    many: Served, query: str
) -> None:
    response = many.client.get(counts_path('1@1', query))

    assert response.status_code == 200, response.text
    said = {'retired': ['include']} if query else {}
    assert location(response) == (counts_path('1@1'), said | {'terminology': [f'ncit@{FIXTURE_VERSION}']})
    assert answered(many.client, response.headers['content-location']) == response.json()


def test_filters_make_no_cursor_longer_than_the_contract_takes(many: Served) -> None:
    """Given filters that name every word but one, the longest there are, then the cursor is as long as without a
    filter, so that `next` is followed whatever was asked."""
    named = {
        'objectClass': [word for word in COMPONENT_WORDS if word != 'broader'],
        'property': [word for word in COMPONENT_WORDS if word != 'broader'],
        'valueDomain': [word for word in VALUE_WORDS if word != 'same-words'],
    }
    query = '&'.join([*(f'{name}={",".join(words)}' for name, words in named.items()), 'retired=include'])

    plain, filtered = (answered(many.client, related_path('1@1', asked)) for asked in ('', query))

    assert len(filtered['nextCursor']) == len(plain['nextCursor'])
    assert answered(many.client, filtered['next'])['related']


def refused_cursor(client: TestClient, url: str) -> None:
    body = assert_problem(client.get(url), '/problems/invalid-request')
    assert 'cursor' in body['detail']


OTHER_WALKS: Final = {
    'another element': ('1001@1', ''),
    'retired=include': ('1@1', 'retired=include'),
    'a filter': ('1@1', 'valueDomain=same-value-domain'),
    'another filter': ('1@1', 'property=same-concepts'),
}


@pytest.mark.parametrize('other', OTHER_WALKS)
def test_a_cursor_is_bound_to_the_element_the_filters_and_retired(many: Served, other: str) -> None:
    ref, query = OTHER_WALKS[other]
    cursor = cursor_of(many.client, related_path('1@1'))

    refused_cursor(many.client, with_query(related_path(ref, query), f'cursor={cursor}'))

    assert answered(many.client, related_path('1@1', f'cursor={cursor}'))['related']


def test_a_cursor_of_a_filtered_walk_is_refused_without_its_filter(many: Served) -> None:
    cursor = cursor_of(many.client, related_path('1@1', 'valueDomain=same-value-domain'))

    refused_cursor(many.client, related_path('1@1', f'cursor={cursor}'))


def test_a_cursor_keeps_its_release_and_is_refused_with_another(many: Served, database: Database) -> None:
    """As B4's: given a walk begun on the current release, when another is activated, then the walk stays on its own,
    and the other named on its cursor is refused."""
    path = related_path('1@1')
    cursor = cursor_of(many.client, path)

    activate(database, SYNTHETIC_VERSION)

    assert answered(many.client, f'{path}?cursor={cursor}')['hierarchyOf']['version'] == FIXTURE_VERSION
    refused_cursor(many.client, f'{path}?terminology=ncit@{SYNTHETIC_VERSION}&cursor={cursor}')


def test_a_walk_begun_with_no_release_stays_without_a_hierarchy(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    del reader
    load_export(database, tmp_path / 'export', *many_rows())
    path = related_path('1@1')

    with running_service() as client:
        first = answered(client, path)
        cursor = first['nextCursor']
        assert linked(first['next']) == (path, {'cursor': [cursor]})
        _ = load_current(database, built_release(tmp_path / 'release', FIXTURE_VERSION, HIERARCHY))

        second = answered(client, f'{path}?cursor={cursor}')
        refused_cursor(client, f'{path}?terminology=ncit@{FIXTURE_VERSION}&cursor={cursor}')

    told = 'to say what is narrower or broader'
    assert first['noHierarchy'] == f'no NCIt release is there {told}'
    assert second['noHierarchy'] == f'no NCIt release was there when this walk began {told}'
    assert 'hierarchyOf' not in second


def test_a_cursor_of_an_export_that_is_no_longer_current_is_refused(
    many: Served, database: Database, tmp_path: Path
) -> None:
    path = related_path('1@1')
    cursor = cursor_of(many.client, path)

    load_export(database, tmp_path / 'later', *many_rows(), day='2026-07-03')

    refused_cursor(many.client, f'{path}?cursor={cursor}')


@pytest.mark.parametrize('forged', BAD_CURSORS.values(), ids=BAD_CURSORS.keys())
def test_a_cursor_the_service_could_not_have_issued_is_refused(many: Served, forged: str) -> None:
    _ = answered(many.client, related_path('1@1'))

    refused_cursor(many.client, related_path('1@1', f'cursor={forged}'))


@pytest.mark.parametrize('rewrite', OUTSIDE_THE_CONTRACTS_FORM.values(), ids=OUTSIDE_THE_CONTRACTS_FORM.keys())
def test_an_issued_cursor_altered_is_refused(many: Served, rewrite: Callable[[str], str]) -> None:
    cursor = cursor_of(many.client, related_path('1@1'))

    refused_cursor(many.client, related_path('1@1', f'cursor={quote(rewrite(cursor), safe="%")}'))


def test_a_cursor_naming_an_element_that_is_not_in_the_list_is_refused(many: Served) -> None:
    """Given the cursors of the first and second pages of a list, which differ in the entry they name alone, when that
    is rewritten to an element the export holds and the list does not (a retired one), and to one it lacks, then 400.
    It takes the cursor to be a list of parts in base64, as the other lists'."""
    path = related_path('1@1')
    first = cursor_of(many.client, path)
    held, after = parts_of(first), parts_of(answered(many.client, f'{path}?cursor={first}')['nextCursor'])
    moved = [place for place, (one, other) in enumerate(zip(held, after, strict=True)) if one != other]
    assert moved, 'the two cursors do not differ'

    for named in ('2001', '999999999'):
        forged = list(held)
        for place in moved:
            one = forged[place]
            forged[place] = int(named) if isinstance(one, int) else named + ('@1' if '@' in str(one) else '')
        refused_cursor(many.client, f'{path}?cursor={cursor_holding(forged)}')


def test_a_cursor_naming_the_last_element_of_the_list_is_refused(many: Served) -> None:
    """Given a cursor that names the last element, after which nothing comes, then 400: none was issued."""
    pages = [answered(many.client, related_path('1@1'))]
    while pages[-1]['next'] is not None:
        pages.append(answered(many.client, pages[-1]['next']))
    last = pages[-1]['related'][-1]
    held = parts_of(cursor_of(many.client, related_path('1@1')))

    forged = cursor_holding([*held[:-1], f'{last["id"]}@{last["version"]}'])
    refused_cursor(many.client, related_path('1@1', f'cursor={forged}'))


@pytest.mark.parametrize('named', ['1001', '1001@x', 'x@1', '1001@1@1', '99999999999@1'])
def test_a_cursor_naming_what_has_no_form_of_an_element_is_refused(many: Served, named: str) -> None:
    held = parts_of(cursor_of(many.client, related_path('1@1')))

    refused_cursor(many.client, related_path('1@1', f'cursor={cursor_holding([*held[:-1], named])}'))


def test_a_cursor_of_another_list_with_the_same_parts_is_refused(many: Served) -> None:
    held = parts_of(cursor_of(many.client, related_path('1@1')))

    refused_cursor(many.client, related_path('1@1', f'cursor={cursor_holding(["used-by", *held[1:]])}'))


# --- cost (D26) ------------------------------------------------------------------------------------------------------


def _cost_rows(filler: int) -> list[str]:
    """1@1 has 250 related elements and 2@1 has 1000, all alike; `filler` elements are related to neither."""
    export = Export()
    for asked, first, count, meanings in ((1, 10_000, 250, (1, 2)), (2, 20_000, 1000, (5, 6))):
        domain = export.domain(f'group {asked}', numbered(*meanings))
        for number in (asked, *range(first, first + count)):
            codes = (f'C91{asked:04}*', f'C90{asked:04}*')
            export.add(number, codes, domain, concept=f'group {asked}')
    for number in range(400_000, 400_000 + filler):
        held = export.domain(f'own {number}', numbered(number))
        export.add(number, (f'C8{number}*', f'C7{number}*'), held)
    return export.rows


def test_the_rows_read_for_a_page_and_for_the_counts_grow_neither_with_the_related_nor_with_the_export(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given elements with N and 4N related ones in exports with N and 4N others, when a first page, a second page and
    the counts are read, then each reads the same number of rows."""
    del reader
    _ = load_releases(database, tmp_path)
    found: dict[tuple[str, int], tuple[int, int, int]] = {}

    for day, filler in (('2026-07-02', 250), ('2026-07-03', 1000)):
        load_export(database, tmp_path / day, *_cost_rows(filler), day=day)
        with running_service() as client:
            for ref in ('1@1', '2@1'):
                with monkeypatch.context() as patch:
                    handed = rows_read(patch)
                    first = answered(client, related_path(ref))
                    first_rows = sum(handed)
                    handed.clear()
                    second = answered(client, related_path(ref, f'cursor={first["nextCursor"]}'))
                    second_rows = sum(handed)
                    handed.clear()
                    counted = answered(client, counts_path(ref))
                    found[ref, filler] = first_rows, second_rows, sum(handed)
                assert (len(first['related']), len(second['related'])) == (PAGE, PAGE)
                assert counted['total'] == first['total'] >= 250

    assert len(set(found.values())) == 1, found


# --- the store and the contract --------------------------------------------------------------------------------------


def test_the_same_export_loaded_into_the_store_answers_without_the_terminology_being_loaded_first(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given the registry loaded before any NCIt release, when a release is loaded and activated afterwards, then the
    hierarchy words appear without the registry being loaded again."""
    del reader
    rows = wide_export()
    load_export(database, tmp_path / 'export', *rows)
    release = built_release(tmp_path / 'release', FIXTURE_VERSION, HIERARCHY)

    with running_service() as client:
        before = answered(client, related_path('100@1'))
        database.run(lambda connection: store.load(connection, release))
        activate(database, FIXTURE_VERSION)
        after = listed_by(client, '100@1')

    assert before['noHierarchy']
    assert cleaned(after) == Reading(rows_of(rows), parents_of(release)).related('100@1')


@pytest.mark.parametrize('suffix', [related_path, counts_path], ids=['list', 'counts'])
@pytest.mark.parametrize('current', [True, False], ids=['with a hierarchy', 'without'])
def test_an_answer_is_one_the_contract_allows(
    database: Database, reader: Reader, tmp_path: Path, suffix: Callable[..., str], *, current: bool
) -> None:
    del reader
    if current:
        _ = load_releases(database, tmp_path)
    load_export(database, tmp_path / 'export', *wide_export())
    route = suffix('{id}@{v}')

    with running_service() as client:
        responses = [client.get(suffix(ref)) for ref in ('100@1', '144@1', '200@1', '190@1')]

    assert [response.status_code for response in responses] == [200] * 4, responses[0].text
    assert route in contract()['paths'], f'the contract has no path {route}'
    schema = schemathesis.openapi.from_path(CONTRACT)  # pyright: ignore[reportUnknownMemberType]
    for response in responses:
        _ = schema[route]['GET'].validate_response(response)  # pyright: ignore[reportUnknownMemberType]


def test_a_component_labelled_ctcae_is_ncits_in_the_hierarchy_and_named_in_its_group(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given an object class labelled CTCAE, then it is narrower than and broader than concepts as one labelled NCI
    Thesaurus is, and a group of its primary concept names its concepts (D52)."""
    del reader
    parents, _ = load_releases(database, tmp_path)
    export = Export()
    domain = export.domain('listed', numbered(1, 2))
    export.add(100, ('C900111*', PR), domain)
    export.add(201, ('C900113*^', PR), domain)
    export.add(202, ('C900111*^ C900500^', PR), domain)
    load_export(database, tmp_path / 'export', *export.rows)
    reading = Reading(rows_of(export.rows), parents)

    with running_service() as client:
        for ref in ('100@1', '201@1'):
            assert_same_as_reading(client, reading, ref, retired=False)
        groups = answered(client, '/registry/data-elements/100@1/related-groups')['objectClass']

    assert [group['concept']['code'] for group in groups['narrower']['groups']] == ['C900113']
    assert groups['samePrimary']['groups'][0]['concepts'] == [
        {'code': 'C900111', 'name': 'C900111'},
        {'code': 'C900500'},
    ]
