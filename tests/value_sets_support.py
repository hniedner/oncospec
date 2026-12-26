"""Synthetic value sets for the tests of A9 (#45): the committed fixture with invented classes added to its OWL, built
through the builder. None of them exists in NCIt. A member is the subject of an `A8` association to its value set.

- `MAIN` (C800000, `P372` `Yes`) has 207 direct members, more than two pages, with codes of one to six digits, which
  order differently as numbers and as text: C9, C10 (retired and deprecated), `ABSENT_MEMBER` (C50, a code the state
  holds no concept for), C100 to C199, C1000 to C1099, C10000 to C10002 and `NESTED`. It is itself a member of
  `UNFLAGGED`, has 101 children (`SUBCLASSES`, none a member) and is the target of an `A2` association.
- `UNFLAGGED` (C800001, `P372` `No`) has three members: C9, C10 and `MAIN`.
- `NESTED` (C800002, no `P372`) has two members of its own. C9 has a child that is a member of nothing.
- `EMPTY` (C800003, `P372` `Yes`) has no member.
- `UNPUBLISHED` (C800004, `P372` `No`) has none, and `PLAIN` (C800005, no `P372`) is only the target of an `A2`
  association: neither is a value set.
- `RETIRED` (C800006, deprecated, no `P372`) has one member, C9.
- `FULL` (C800007, no `P372`) has exactly one page of members, C100 to C199.
- `ABSENT_SET` (C800500), a code the state holds no concept for, is the `A8` target of C9.

The builder writes an association only from a class's own property, so it cannot write the row of `ABSENT_MEMBER`: that
row is added to the built file and the manifest sealed again.

With `scaled`, two further value sets: `SMALL` (C810000) with `SMALL_SIZE` members and `LARGE` (C810001) with four
times as many, both longer than a page.

The expected lists below are worked out from this description, not read from the built state.
"""

import json
from typing import TYPE_CHECKING
from typing import Final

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
_DEPRECATED: Final = '<owl:deprecated rdf:datatype="http://www.w3.org/2001/XMLSchema#boolean">true</owl:deprecated>'
_GONE_LINES: Final = f'        <P310>Retired_Concept</P310>\n        {_DEPRECATED}\n'

MAIN: Final = 'C800000'
UNFLAGGED: Final = 'C800001'
NESTED: Final = 'C800002'
EMPTY: Final = 'C800003'
UNPUBLISHED: Final = 'C800004'
PLAIN: Final = 'C800005'
RETIRED: Final = 'C800006'
FULL: Final = 'C800007'
ABSENT_SET: Final = 'C800500'
ABSENT_MEMBER: Final = 'C50'
GONE: Final = 'C10'
SMALL: Final = 'C810000'
LARGE: Final = 'C810001'
SMALL_SIZE: Final = 120

NESTED_MEMBERS: Final = ['C800101', 'C800102']
CHILD_OF_MEMBER: Final = 'C800100'
_OTHER_SOURCE: Final = 'C800103'
SUBCLASSES: Final = [f'C{number}' for number in range(800200, 800301)]
FULL_MEMBERS: Final = [f'C{number}' for number in range(100, 200)]
_DECLARED_MEMBERS: Final = [
    'C9',
    GONE,
    *FULL_MEMBERS,
    *(f'C{number}' for number in range(1000, 1100)),
    *(f'C{number}' for number in range(10000, 10003)),
    NESTED,
]
MAIN_MEMBERS: Final = ['C9', GONE, ABSENT_MEMBER, *_DECLARED_MEMBERS[2:]]
"""`MAIN`'s 207 members, by code number."""
UNFLAGGED_MEMBERS: Final = ['C9', GONE, MAIN]
SCALED_MEMBERS: Final = {
    SMALL: [f'C{number}' for number in range(820000, 820000 + SMALL_SIZE)],
    LARGE: [f'C{number}' for number in range(830000, 830000 + 4 * SMALL_SIZE)],
}


def _link(association: str, target: str) -> str:
    return f'        <{association} rdf:resource="{_NS}{target}"/>\n'


def _flag(value: str) -> str:
    return f'        <P372>{value}</P372>\n'


def _class(code: str, lines: str = '') -> str:
    return (
        f'    <owl:Class rdf:about="{_NS}{code}">\n        <P108>Synthetic {code}</P108>\n{lines}'
        f'        <NHC0>{code}</NHC0>\n    </owl:Class>\n'
    )


def _child(code: str, parent: str) -> str:
    return _class(code, f'        <rdfs:subClassOf rdf:resource="{_NS}{parent}"/>\n')


def _sets() -> dict[str, str]:
    """The value sets and their near misses, each with its own lines."""
    return {
        MAIN: _flag('Yes') + _link('A8', UNFLAGGED),
        UNFLAGGED: _flag('No'),
        NESTED: _link('A8', MAIN),
        EMPTY: _flag('Yes'),
        UNPUBLISHED: _flag('No'),
        PLAIN: '',
        RETIRED: _GONE_LINES,
        FULL: '',
    }


def _members() -> dict[str, str]:
    """Every member's lines: the `A8` links to the value sets it is in."""
    lines = dict.fromkeys(_DECLARED_MEMBERS[:-1], '')
    for targets, members in (
        ((MAIN,), _DECLARED_MEMBERS[:-1]),
        ((FULL,), FULL_MEMBERS),
        ((UNFLAGGED,), ['C9', GONE]),
        ((RETIRED, ABSENT_SET), ['C9']),
        ((NESTED,), NESTED_MEMBERS),
    ):
        for code in members:
            lines[code] = lines.get(code, '') + ''.join(_link('A8', target) for target in targets)
    lines[GONE] += _GONE_LINES
    return lines


def _classes() -> str:
    classes = ''.join(_class(code, lines) for code, lines in (_sets() | _members()).items())
    classes += _child(CHILD_OF_MEMBER, 'C9')
    classes += ''.join(_child(code, MAIN) for code in SUBCLASSES)
    return classes + _class(_OTHER_SOURCE, _link('A2', MAIN) + _link('A2', PLAIN))


def _scaled() -> str:
    return ''.join(
        _class(value_set) + ''.join(_class(code, _link('A8', value_set)) for code in members)
        for value_set, members in SCALED_MEMBERS.items()
    )


def build_value_sets_state(directory: Path, *, version: str = FIXTURE_VERSION, scaled: bool = False) -> Path:
    """Build the fixture with the synthetic classes, under `version`, into the state directory `directory`; with
    `scaled`, `SMALL` and `LARGE` too."""
    text = FIXTURE.read_text(encoding='utf-8')
    added = [*_sets(), *_members(), ABSENT_SET, ABSENT_MEMBER, CHILD_OF_MEMBER, _OTHER_SOURCE, *SUBCLASSES]
    added += [code for value_set, members in SCALED_MEMBERS.items() for code in (value_set, *members)] if scaled else []
    for code in added:
        assert f'#{code}"' not in text, f'the fixture already names {code}'
    assert VERSION_INFO in text
    text = text.replace(VERSION_INFO, VERSION_INFO.replace(FIXTURE_VERSION, version))
    source = directory.parent / f'{directory.name}.owl'
    classes = _classes() + (_scaled() if scaled else '')
    _ = source.write_text(text.replace('</rdf:RDF>', classes + '</rdf:RDF>'), encoding='utf-8')
    build(source, directory, history=None)
    row = {'code': ABSENT_MEMBER, 'association': 'A8', 'target': MAIN}
    line = (json.dumps(row, separators=(',', ':')) + '\n').encode()
    replace_file(directory, 'associations.jsonl', (directory / 'associations.jsonl').read_bytes() + line)
    return directory


def load_value_sets(database: Database, directory: Path, *, second: bool = False, scaled: bool = False) -> State:
    """Build the synthetic value sets into `directory / 'value_sets'`, load them and make them current; with `second`,
    load them as version `SYNTHETIC_VERSION` too, not current. The current state."""
    first = build_value_sets_state(directory / 'value_sets', scaled=scaled)
    others = [build_value_sets_state(directory / 'second', version=SYNTHETIC_VERSION)] if second else []
    return load_current(database, first, *others)
