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

With `crossed`, rows the builder refuses to write are added to the built files (and the manifest sealed again): the
association `R777` and the role `A777`, each from `HUB` to `NEAR`, codes of the right form in the other table.

The expected rows below are worked out from this description, not read from the built state.
"""

import json
from typing import TYPE_CHECKING
from typing import Final
from typing import NamedTuple

from oncospec.ncit import build
from tests.store_support import FIXTURE
from tests.store_support import FIXTURE_VERSION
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
CROWD: Final = 'C50'
MIDDLE: Final = 'C200'
ABSENT: Final = 'C500'
FAR: Final = 'C1000'
MEMBERS: Final = [f'C{number}' for number in range(2000, 2120)]


class Row(NamedTuple):
    """An expected relationship; `place` is None for an association."""

    direction: str
    type: str
    kind: str
    other: str
    place: dict[str, object] | None


def _place(top: str, expression: int, *members: int) -> dict[str, object]:
    nesting = [{'operator': 'intersectionOf', 'member': member} for member in members]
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


def _restriction(role: str, target: str) -> str:
    return (
        f'<owl:Restriction><owl:onProperty rdf:resource="{_NS}{role}"/>'
        f'<owl:someValuesFrom rdf:resource="{_NS}{target}"/></owl:Restriction>'
    )


def _intersection(*members: str) -> str:
    return (
        f'<owl:Class><owl:intersectionOf rdf:parseType="Collection">{"".join(members)}</owl:intersectionOf></owl:Class>'
    )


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


def _add_rows(directory: Path, name: str, row: dict[str, object]) -> None:
    line = (json.dumps(row, ensure_ascii=False, separators=(',', ':')) + '\n').encode()
    replace_file(directory, name, (directory / name).read_bytes() + line)


def build_relationships_state(directory: Path, *, version: str = FIXTURE_VERSION, crossed: bool = False) -> Path:
    """Build the fixture with the synthetic classes, under `version`, into the state directory `directory`; with
    `crossed`, add the two rows of the other table."""
    text = FIXTURE.read_text(encoding='utf-8')
    for code in (HUB, NEAR, GONE, CROWD, MIDDLE, ABSENT, FAR, *MEMBERS):
        assert f'#{code}"' not in text, f'the fixture already names {code}'
    assert VERSION_INFO in text
    text = text.replace(VERSION_INFO, VERSION_INFO.replace(FIXTURE_VERSION, version))
    source = directory.parent / f'{directory.name}.owl'
    _ = source.write_text(text.replace('</rdf:RDF>', _hub() + _others() + _crowd() + '</rdf:RDF>'), encoding='utf-8')
    build(source, directory)
    if crossed:
        _add_rows(directory, 'associations.jsonl', {'code': HUB, 'association': 'R777', 'target': NEAR})
        place = _place('subClassOf', 9)
        _add_rows(directory, 'roles.jsonl', {'code': HUB, 'role': 'A777', 'target': NEAR, **place})
    return directory


CROSSED_ROLE: Final = _role('outgoing', 'A777', NEAR, _place('subClassOf', 9))
CROSSED_ASSOCIATION: Final = _link('outgoing', 'R777', NEAR)


def load_relationships(database: Database, directory: Path, *, second: bool = False, crossed: bool = False) -> State:
    """Build the synthetic relationships into `directory / 'relationships'`, load them and make them current; with
    `second`, load them as version `SYNTHETIC_VERSION` too, not current. The current state."""
    first = build_relationships_state(directory / 'relationships', crossed=crossed)
    others = [build_relationships_state(directory / 'second', version=SYNTHETIC_VERSION)] if second else []
    return load_current(database, first, *others)
