"""Synthetic relationships for the tests of A5 (#38): the committed fixture with invented classes added to its OWL,
built through the builder. None of them exists in NCIt.

- `HUB` (C40) has every kind of row in both directions, with codes and kind numbers of two to four digits, which order
  differently as numbers and as text. It holds the restriction R2 to `NEAR` (C41) four times, at different places:
  once in its definition, twice in one `subClassOf` intersection and once as a `subClassOf` of its own; its
  definition is written last, so has the highest element number. `NEAR` holds R2 to `HUB` twice. `HUB` is also its
  own association (A10), which is a row in each direction.
- `GONE` (C42) is retired and deprecated; `ABSENT` (C500) is a code the state holds no concept for.
- `CROWD` (C50) has 340 relationships, more than three pages: with each of the first 60 of its 120 `MEMBERS` a role R2
  and an association A2 outgoing; from each of the first 100 a role R10 and from all 120 an association A2 incoming.
  All members are also its children, so it has a list of another route (A4) longer than a page.

With `worst`, classes are added so that each of `check_a5`'s worst cases is a different concept, each tie and each
way of miscounting choosing another one:

- `TWICE` (C95) states the same restriction, R2 to one of the `TARGETS`, as two `subClassOf` elements;
- `SOURCES` (C900000 to C900201), 202 classes, the subjects of the incoming rows below;
- `ROLEY` (C70) is the target of 202 roles, 101 R3 and 101 R20; `ROLEY_RIVAL` (C420), lower as text, of 202 too;
- `OUTY` (C60) holds 202 roles, 101 R4 and 101 R12, each pair to one target; `OUTY_RIVAL` (C410), lower as text,
  holds 202 roles to 202 targets;
- `BOTHWAYS` (C80) holds 1300 associations, fewer than the fixture's C176985 (1324), and is the target of 100 more:
  the most rows over both directions;
- `ABSENT`, no concept, is the target of 404 more roles and 404 more associations, the most incoming rows of all.

With `deep`, a class whose page boundaries fall between roles that differ only in their `nesting`:

- `DEEP` (C90) holds the role R2 to `NEAR` 250 times: 150 as members of its definition's intersection, then 100 as
  members of a `unionOf` it is a `subClassOf`. Its first page ends inside the intersection, its second inside the
  union.
- `NESTED` (C91) holds the role R2 to `NEAR` four times in its definition, twice in each of two unions that are
  members of the intersection, so the four rows' nestings have two steps and share the first in pairs.

With `crossed`, rows the builder refuses to write are added to the built files (and the manifest sealed again): the
association `R777` and the role `A777`, each from `HUB` to `NEAR`, codes of the right form in the other table, and
both declared in `kinds.jsonl`.

The expected rows below are worked out from this description, not read from the built state.
"""

import json
from typing import TYPE_CHECKING
from typing import Final
from typing import NamedTuple

from oncospec.ncit import build
from tests.ncit_support import role
from tests.store_support import FIXTURE
from tests.store_support import FIXTURE_VERSION
from tests.store_support import HISTORY
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import VERSION_INFO
from tests.store_support import load_current
from tests.store_support import replace_file

if TYPE_CHECKING:
    from pathlib import Path

    from oncospec.store import State
    from tests.store_support import Database

_NS: Final = 'http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#'

HUB: Final = 'C40'
NEAR: Final = 'C41'
GONE: Final = 'C42'
NEAR_TYPES: Final = ('Zeta Type', 'Alpha Type', 'Zeta Type')
"""`NEAR`'s semantic types: two, one twice, in no alphabetical order (#159)."""
CROWD: Final = 'C50'
MIDDLE: Final = 'C200'
ABSENT: Final = 'C500'
FAR: Final = 'C1000'
MEMBERS: Final = [f'C{number}' for number in range(2000, 2120)]


OUTY: Final = 'C60'
ROLEY: Final = 'C70'
BOTHWAYS: Final = 'C80'
OUTY_RIVAL: Final = 'C410'
ROLEY_RIVAL: Final = 'C420'
SOURCES: Final = [f'C{number}' for number in range(900000, 900202)]
TARGETS: Final = [f'C{number}' for number in range(910000, 911300)]
"""Codes the state holds no concept for."""
DEEP: Final = 'C90'
NESTED: Final = 'C91'
TWICE: Final = 'C95'
_DEFINED_MEMBERS: Final = 150
_UNION_MEMBERS: Final = 100


class Row(NamedTuple):
    """An expected relationship; `place` is None for an association."""

    direction: str
    type: str
    kind: str
    other: str
    place: dict[str, object] | None


def _place(top: str, expression: int, *members: int, operator: str = 'intersectionOf') -> dict[str, object]:
    nesting = [{'operator': operator, 'member': member} for member in members]
    return {'in': top, 'expression': expression, 'nesting': nesting}


def _role(direction: str, kind: str, other: str, place: dict[str, object]) -> Row:
    return Row(direction, 'role', kind, other, place)


def _link(direction: str, kind: str, other: str) -> Row:
    return Row(direction, 'association', kind, other, None)


HUB_OUTGOING: Final = [
    _role('outgoing', 'R2', NEAR, _place('equivalentClass', 6, 0)),
    _role('outgoing', 'R2', NEAR, _place('subClassOf', 0, 0)),
    _role('outgoing', 'R2', NEAR, _place('subClassOf', 0, 1)),
    _role('outgoing', 'R2', NEAR, _place('subClassOf', 1)),
    _role('outgoing', 'R2', MIDDLE, _place('subClassOf', 5)),
    _role('outgoing', 'R2', ABSENT, _place('subClassOf', 4)),
    _role('outgoing', 'R2', FAR, _place('subClassOf', 3)),
    _role('outgoing', 'R10', NEAR, _place('subClassOf', 2)),
    _link('outgoing', 'A2', NEAR),
    _link('outgoing', 'A2', GONE),
    _link('outgoing', 'A2', MIDDLE),
    _link('outgoing', 'A2', ABSENT),
    _link('outgoing', 'A2', FAR),
    _link('outgoing', 'A10', HUB),
    _link('outgoing', 'A10', NEAR),
]
HUB_INCOMING: Final = [
    _role('incoming', 'R2', NEAR, _place('equivalentClass', 1, 0)),
    _role('incoming', 'R2', NEAR, _place('subClassOf', 0)),
    _role('incoming', 'R2', MIDDLE, _place('subClassOf', 0)),
    _role('incoming', 'R2', FAR, _place('subClassOf', 0)),
    _role('incoming', 'R10', MIDDLE, _place('subClassOf', 1)),
    _link('incoming', 'A2', MIDDLE),
    _link('incoming', 'A2', FAR),
    _link('incoming', 'A10', HUB),
    _link('incoming', 'A10', NEAR),
]
HUB_ROWS: Final = HUB_OUTGOING + HUB_INCOMING
"""`HUB`'s 24 rows in A5's order."""

CROWD_ROWS: Final = [
    *((('outgoing', 'role', 'R2', code)) for code in MEMBERS[:60]),
    *((('outgoing', 'association', 'A2', code)) for code in MEMBERS[:60]),
    *((('incoming', 'role', 'R10', code)) for code in MEMBERS[:100]),
    *((('incoming', 'association', 'A2', code)) for code in MEMBERS),
]
"""`CROWD`'s 340 rows in A5's order, as (direction, type, kind, other)."""


def _as_nesting_text(count: int) -> list[int]:
    """Member numbers in A5's order, that of the nesting's JSON text: `10}` sorts before `1}`."""
    return sorted(range(count), key=lambda member: f'{member}}}')


DEEP_ROWS: Final = [
    *(
        _role('outgoing', 'R2', NEAR, _place('equivalentClass', 0, member))
        for member in _as_nesting_text(_DEFINED_MEMBERS)
    ),
    *(
        _role('outgoing', 'R2', NEAR, _place('subClassOf', 1, member, operator='unionOf'))
        for member in _as_nesting_text(_UNION_MEMBERS)
    ),
]
"""`DEEP`'s 250 rows in A5's order."""


def _nested(outer: int, inner: int) -> Row:
    nesting = [{'operator': 'intersectionOf', 'member': outer}, {'operator': 'unionOf', 'member': inner}]
    return _role('outgoing', 'R2', NEAR, {'in': 'equivalentClass', 'expression': 0, 'nesting': nesting})


NESTED_ROWS: Final = [_nested(0, 0), _nested(0, 1), _nested(1, 0), _nested(1, 1)]
"""`NESTED`'s rows in A5's order."""


def _restriction(role: str, target: str) -> str:
    return (
        f'<owl:Restriction><owl:onProperty rdf:resource="{_NS}{role}"/>'
        f'<owl:someValuesFrom rdf:resource="{_NS}{target}"/></owl:Restriction>'
    )


def _intersection(*members: str) -> str:
    return (
        f'<owl:Class><owl:intersectionOf rdf:parseType="Collection">{"".join(members)}</owl:intersectionOf></owl:Class>'
    )


def _union(*members: str) -> str:
    return f'<owl:Class><owl:unionOf rdf:parseType="Collection">{"".join(members)}</owl:unionOf></owl:Class>'


def _sub(expression: str) -> str:
    return f'        <rdfs:subClassOf>{expression}</rdfs:subClassOf>\n'


def _defined(*members: str) -> str:
    return f'        <owl:equivalentClass>{_intersection(*members)}</owl:equivalentClass>\n'


def _links(association: str, *targets: str) -> str:
    return ''.join(f'        <{association} rdf:resource="{_NS}{target}"/>\n' for target in targets)


def _class(code: str, lines: str = '') -> str:
    return (
        f'    <owl:Class rdf:about="{_NS}{code}">\n        <P108>Synthetic {code}</P108>\n{lines}'
        f'        <NHC0>{code}</NHC0>\n    </owl:Class>\n'
    )


def _hub() -> str:
    # The targets and the kinds are written out of order, so neither the file's order nor the text's is the answer's.
    lines = _links('A10', NEAR, HUB) + _links('A2', FAR, ABSENT, MIDDLE, GONE, NEAR)
    lines += _sub(_intersection(_restriction('R2', NEAR), _restriction('R2', NEAR)))
    lines += ''.join(
        _sub(_restriction(role, target))
        for role, target in (('R2', NEAR), ('R10', NEAR), ('R2', FAR), ('R2', ABSENT), ('R2', MIDDLE))
    )
    return _class(HUB, lines + _defined(_restriction('R2', NEAR)))


def _others() -> str:
    held = _sub(_restriction('R2', HUB))
    near = held + _defined(_restriction('R2', HUB)) + _links('A10', HUB)
    near += ''.join(f'        <P106>{kind}</P106>\n' for kind in NEAR_TYPES)
    middle = held + _sub(_restriction('R10', HUB)) + _links('A2', HUB)
    deprecated = '<owl:deprecated rdf:datatype="http://www.w3.org/2001/XMLSchema#boolean">true</owl:deprecated>'
    return (
        _class(NEAR, near)
        + _class(GONE, f'        <P310>Retired_Concept</P310>\n        {deprecated}\n')
        + _class(MIDDLE, middle)
        + _class(FAR, held + _links('A2', HUB))
    )


def _crowd() -> str:
    crowd = ''.join(_sub(_restriction('R2', code)) for code in MEMBERS[:60]) + _links('A2', *MEMBERS[:60])
    members = ''
    for index, code in enumerate(MEMBERS):
        lines = f'        <rdfs:subClassOf rdf:resource="{_NS}{CROWD}"/>\n' + _links('A2', CROWD)
        lines += _sub(_restriction('R10', CROWD)) if index < 100 else ''
        members += _class(code, lines)
    return _class(CROWD, crowd) + members


def _worst() -> str:
    outy = ''.join(_sub(_restriction(role, code)) for role in ('R12', 'R4') for code in TARGETS[:101])
    rival = ''.join(_sub(_restriction('R2', code)) for code in TARGETS[:202])
    sources = ''
    for index, code in enumerate(SOURCES):
        lines = _links('A3', ABSENT) + _links('A4', ABSENT)
        lines += _links('A5', BOTHWAYS) if index < 100 else ''
        lines += ''.join(
            _sub(_restriction(role, target))
            for role, target in (
                ('R2', ROLEY_RIVAL),
                ('R3' if index < 101 else 'R20', ROLEY),
                ('R5', ABSENT),
                ('R6', ABSENT),
            )
        )
        sources += _class(code, lines)
    twice = _sub(_restriction('R2', TARGETS[0])) * 2
    return (
        _class(OUTY, outy)
        + _class(TWICE, twice)
        + _class(OUTY_RIVAL, rival)
        + _class(ROLEY)
        + _class(ROLEY_RIVAL)
        + _class(BOTHWAYS, _links('A2', *TARGETS))
        + sources
    )


def _deep() -> str:
    held = _restriction('R2', NEAR)
    deep = _class(DEEP, _defined(*[held] * _DEFINED_MEMBERS) + _sub(_union(*[held] * _UNION_MEMBERS)))
    return deep + _class(NESTED, _defined(_union(held, held), _union(held, held)))


def _declared_roles() -> str:
    """The declarations of the synthetic roles, which the release does not declare; the associations are its own."""
    return ''.join(role(f'R{number}', f'Synthetic_R{number}') for number in (2, 3, 4, 5, 6, 10, 12, 20))


def _add_rows(directory: Path, name: str, row: dict[str, object]) -> None:
    line = (json.dumps(row, ensure_ascii=False, separators=(',', ':')) + '\n').encode()
    replace_file(directory, name, (directory / name).read_bytes() + line)


def build_relationships_state(
    directory: Path, *, version: str = FIXTURE_VERSION, crossed: bool = False, worst: bool = False, deep: bool = False
) -> Path:
    """Build the fixture with the synthetic classes, under `version`, into the state directory `directory`; with
    `crossed`, add the two rows of the other table; with `worst`, the classes of `check_a5`'s worst cases; with
    `deep`, `DEEP` and `NESTED`."""
    text = FIXTURE.read_text(encoding='utf-8')
    added = (HUB, NEAR, GONE, CROWD, MIDDLE, ABSENT, FAR, *MEMBERS)
    added += (OUTY, ROLEY, BOTHWAYS, OUTY_RIVAL, ROLEY_RIVAL, TWICE, *SOURCES, *TARGETS) if worst else ()
    added += (DEEP, NESTED) if deep else ()
    for code in added:
        assert f'#{code}"' not in text, f'the fixture already names {code}'
    assert VERSION_INFO in text
    text = text.replace(VERSION_INFO, VERSION_INFO.replace(FIXTURE_VERSION, version))
    source = directory.parent / f'{directory.name}.owl'
    classes = (
        _declared_roles() + _hub() + _others() + _crowd() + (_worst() if worst else '') + (_deep() if deep else '')
    )
    _ = source.write_text(text.replace('</rdf:RDF>', classes + '</rdf:RDF>'), encoding='utf-8')
    build(source, directory, history=HISTORY if version == FIXTURE_VERSION else None)
    if crossed:
        _add_rows(directory, 'associations.jsonl', {'code': HUB, 'association': 'R777', 'target': NEAR})
        place = _place('subClassOf', 9)
        _add_rows(directory, 'roles.jsonl', {'code': HUB, 'role': 'A777', 'target': NEAR, **place})
        # Declared too, so that a `kind` naming either is not refused as undeclared (A5).
        _add_rows(directory, 'kinds.jsonl', {'code': 'R777', 'type': 'association'})
        _add_rows(directory, 'kinds.jsonl', {'code': 'A777', 'type': 'role'})
    return directory


CROSSED_ROLE: Final = _role('outgoing', 'A777', NEAR, _place('subClassOf', 9))
CROSSED_ASSOCIATION: Final = _link('outgoing', 'R777', NEAR)


def load_relationships(  # noqa: PLR0913 - one flag for each optional part of the state
    database: Database,
    directory: Path,
    *,
    second: bool = False,
    crossed: bool = False,
    worst: bool = False,
    deep: bool = False,
) -> State:
    """Build the synthetic relationships into `directory / 'relationships'`, load them and make them current; with
    `second`, load them as version `SYNTHETIC_VERSION` too, not current. The current state."""
    first = build_relationships_state(directory / 'relationships', crossed=crossed, worst=worst, deep=deep)
    others = [build_relationships_state(directory / 'second', version=SYNTHETIC_VERSION)] if second else []
    return load_current(database, first, *others)
