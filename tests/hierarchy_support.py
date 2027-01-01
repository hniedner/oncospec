"""A synthetic hierarchy for the tests of A4's lists (#35, #36): the committed fixture with invented classes
added to its OWL, built through the builder. None of them exists in NCIt.

The fixture has at most two children per concept and no pair held by both kinds of edge, so these are added:

- `TOP` (C7), a root with 205 children: C20 to C30, C100 to C199, C1000 to C1089 and C10000 to C10003, so codes of
  two to five digits, which order differently as numbers and as text.
- `HUNDRED` (C9), a root that C100 to C199 are also `subClassOf`: exactly one page of 100 children.
- `MANY` (C6), a class with 101 parents, C20 and C100 to C199: its parents cross a page boundary.
- `FEW` (C8), a leaf with four parents, written in text order: C1000, C100 (by both kinds, the definition first),
  C30 (defining only) and `ABSENT` (C500), a code the state holds no concept for.

`BOTH` (C188), the hundredth child of `TOP`, is its child by both kinds (the definition written first); C21 is its
child by definition only; every other child by `subClassOf` only. C20 is retired and deprecated, C22 has two statuses,
C23 has no preferred name (P108) and C24 has an annotation valued `true` (P363) that is not `owl:deprecated`.

A cluster of its own (#36), where two paths of different lengths reach one concept: `STEP` (C21000, deprecated without
a status) is `subClassOf` the root `APEX` (C3), `MIDDLE` (C300) `subClassOf` `STEP`, and `SHORTCUT` (C2000)
`subClassOf` `MIDDLE` and also defined under `APEX`, so it is one edge below `APEX` by the definition and three by
`subClassOf`. `BELOW` (C2001) is `subClassOf` `SHORTCUT`. No edge links the cluster to the classes above.

For `check_a4`'s rules, which name them, `declared` adds two concepts the fixture names only as parents: `BROAD`
(C3262, the parent of C3263) and `BOUNDED` (C4817, the parent of C4835; deprecated, with the status `Obsolete_Concept`
and so without `Retired_Concept`). It also adds `DEEP` (C700000), `subClassOf` C6621, three edges below `BOUNDED`, so
a walk of `BOUNDED` within depth 2 leaves a descendant out.

With `grandchildren`, that many leaves (C500000 on) are `subClassOf` C20, and one more (C600000) `subClassOf` the first
of them: `TOP`'s descendants then reach depth 3 and are widest at depth 1 or 2, by the number asked.

With `even`, `EVEN` (C5) is `subClassOf` C100 to C199: 200 paths to a root (two through each), exactly two full pages
of A4's paths, which no other concept has.

The expected lists below are worked out from this description, not read from the built state.
"""

from typing import TYPE_CHECKING
from typing import Final
from typing import NamedTuple

from oncospec.ncit import build
from tests.store_support import FIXTURE
from tests.store_support import FIXTURE_VERSION
from tests.store_support import HISTORY
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import VERSION_INFO
from tests.store_support import load_current

if TYPE_CHECKING:
    from pathlib import Path

    from oncospec.store import State
    from tests.store_support import Database

_NS: Final = 'http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#'
_DATE: Final = '<dc:date>September 28, 2026</dc:date>'
_DEPRECATED: Final = '<owl:deprecated rdf:datatype="http://www.w3.org/2001/XMLSchema#boolean">true</owl:deprecated>'

TOP: Final = 'C7'
HUNDRED: Final = 'C9'
MANY: Final = 'C6'
FEW: Final = 'C8'
BOTH: Final = 'C188'
ABSENT: Final = 'C500'
APEX: Final = 'C3'
STEP: Final = 'C21000'
MIDDLE: Final = 'C300'
SHORTCUT: Final = 'C2000'
BELOW: Final = 'C2001'
BROAD: Final = 'C3262'
BOUNDED: Final = 'C4817'
DEEP: Final = 'C700000'
EVEN: Final = 'C5'

CHILDREN: Final = [
    f'C{number}' for number in (*range(20, 31), *range(100, 200), *range(1000, 1090), *range(10000, 10004))
]
"""`TOP`'s 205 children, by code number."""

HUNDRED_CHILDREN: Final = [f'C{number}' for number in range(100, 200)]
MANY_PARENTS: Final = ['C20', *HUNDRED_CHILDREN]
"""`MANY`'s 101 parents, by code number."""

MANY_STEPS: Final[list[tuple[str, ...]]] = [
    (MANY, 'C20', TOP),
    *((MANY, code, root) for code in HUNDRED_CHILDREN for root in (TOP, HUNDRED)),
]
"""`MANY`'s 201 paths, step by step by code number: through C20, then two through each of C100 to C199. So they stand
behind a concept of which `MANY` is the one parent."""
EVEN_STEPS: Final[list[tuple[str, ...]]] = [(EVEN, code, root) for code in HUNDRED_CHILDREN for root in (TOP, HUNDRED)]
MANY_PATHS: Final[list[tuple[str, ...]]] = [
    (MANY, 'C20', TOP),
    *((MANY, code, root) for root in (TOP, HUNDRED) for code in HUNDRED_CHILDREN),
]
"""The same as `MANY` itself has them: the first through each parent, then the second of C100 to C199."""
EVEN_PATHS: Final[list[tuple[str, ...]]] = [(EVEN, code, root) for root in (TOP, HUNDRED) for code in HUNDRED_CHILDREN]
FEW_PATHS: Final[list[tuple[str, ...]]] = [
    (FEW, 'C30', TOP),
    (FEW, 'C100', TOP),
    (FEW, ABSENT),
    (FEW, 'C1000', TOP),
    (FEW, 'C100', HUNDRED),
]
"""`FEW`'s paths: C100, a parent by both kinds, once among the first through each parent and its second path last; the
path that ends at `ABSENT` in its parent's place."""

FEW_PARENTS: Final[list[tuple[str, tuple[str, ...]]]] = [
    ('C30', ('defining',)),
    ('C100', ('stated', 'defining')),
    (ABSENT, ('stated',)),
    ('C1000', ('stated',)),
]
"""`FEW`'s parents with their edges, by code number."""

type Depths = list[tuple[str, int]]

TOP_DESCENDANTS: Final[Depths] = [*((code, 1) for code in CHILDREN), (MANY, 2), (FEW, 2)]
"""By depth, then code number, like every list of depths below."""
HUNDRED_DESCENDANTS: Final[Depths] = [*((code, 1) for code in HUNDRED_CHILDREN), (MANY, 2), (FEW, 2)]
MANY_ANCESTORS: Final[Depths] = [*((code, 1) for code in MANY_PARENTS), (TOP, 2), (HUNDRED, 2)]
FEW_ANCESTORS: Final[Depths] = [*((code, 1) for code, _ in FEW_PARENTS), (TOP, 2), (HUNDRED, 2)]
APEX_DESCENDANTS: Final[Depths] = [(SHORTCUT, 1), (STEP, 1), (MIDDLE, 2), (BELOW, 2)]
BELOW_ANCESTORS: Final[Depths] = [(SHORTCUT, 1), (APEX, 2), (MIDDLE, 2), (STEP, 3)]


def child_edges(code: str) -> tuple[str, ...]:
    """The edges that link `TOP` and its child `code`."""
    if code == BOTH:
        return ('stated', 'defining')
    return ('defining',) if code == 'C21' else ('stated',)


def _stated(parent: str) -> str:
    return f'        <rdfs:subClassOf rdf:resource="{_NS}{parent}"/>\n'


def _defining(parent: str) -> str:
    return (
        '        <owl:equivalentClass><owl:Class><owl:intersectionOf rdf:parseType="Collection">'
        f'<rdf:Description rdf:about="{_NS}{parent}"/>'
        '</owl:intersectionOf></owl:Class></owl:equivalentClass>\n'
    )


def _class(code: str, lines: str) -> str:
    return f'    <owl:Class rdf:about="{_NS}{code}">\n{lines}        <NHC0>{code}</NHC0>\n    </owl:Class>\n'


TYPED: Final = '        <P106>Zeta Type</P106>\n        <P106>Alpha Type</P106>\n        <P106>Zeta Type</P106>\n'
"""C20's semantic types: two, one twice, in no alphabetical order (#159)."""
_STATEMENTS: Final = {
    'C20': f'{TYPED}        <P310>Retired_Concept</P310>\n        {_DEPRECATED}\n',
    'C22': '        <P310>Retired_Concept</P310>\n        <P310>Obsolete_Concept</P310>\n',
    'C24': '        <P363>true</P363>\n',
    STEP: f'        {_DEPRECATED}\n',
}


def _child(code: str) -> str:
    links = {'defining': _defining, 'stated': _stated}
    lines = ''.join(links[edge](TOP) for edge in reversed(child_edges(code)))  # the definition first
    lines += _stated(HUNDRED) if code in HUNDRED_CHILDREN else ''
    lines += '' if code == 'C23' else f'        <P108>Synthetic {code}</P108>\n'
    return _class(code, lines + _STATEMENTS.get(code, ''))


def _cluster() -> str:
    links = {APEX: '', STEP: _stated(APEX), MIDDLE: _stated(STEP), BELOW: _stated(SHORTCUT)}
    links[SHORTCUT] = _stated(MIDDLE) + _defining(APEX)
    return ''.join(
        _class(code, f'{lines}        <P108>Synthetic {code}</P108>\n' + _STATEMENTS.get(code, ''))
        for code, lines in links.items()
    )


def _classes() -> str:
    roots = ''.join(_class(code, f'        <P108>Synthetic {code}</P108>\n') for code in (TOP, HUNDRED))
    many = _class(MANY, ''.join(_stated(parent) for parent in reversed(MANY_PARENTS)))
    few = _class(FEW, _stated('C1000') + _defining('C100') + _stated('C100') + _defining('C30') + _stated(ABSENT))
    # Written in text order, so neither the file's order nor the text's is the answer's.
    return roots + ''.join(_child(code) for code in sorted(CHILDREN)) + many + few + _cluster()


def _declared() -> str:
    """The three classes `declared` adds."""
    bounded = f'        <P310>Obsolete_Concept</P310>\n        {_DEPRECATED}\n'
    return ''.join(
        _class(code, f'        <P108>Synthetic {code}</P108>\n{lines}')
        for code, lines in ((BROAD, ''), (BOUNDED, bounded), (DEEP, _stated('C6621')))
    )


def subclass_of(code: str, *parents: str) -> str:
    """One more class for `extra`: `code`, `subClassOf` each of `parents`."""
    return _class(code, ''.join(map(_stated, parents)) + f'        <P108>Synthetic {code}</P108>\n')


def _grandchildren(count: int, text: str) -> str:
    """The classes `grandchildren` adds, none named by the fixture's `text`; nothing for none."""
    if not count:
        return ''
    leaves = [f'C{500000 + index}' for index in range(count)]
    links = [*((code, 'C20') for code in leaves), ('C600000', leaves[0])]
    for code, _ in links:
        assert f'#{code}"' not in text, f'the fixture already names {code}'
    return ''.join(_class(code, f'{_stated(parent)}        <P108>Synthetic {code}</P108>\n') for code, parent in links)


def build_hierarchy_state(  # noqa: PLR0913 - one switch for each optional part of the state
    directory: Path,
    *,
    version: str = FIXTURE_VERSION,
    declared: bool = False,
    grandchildren: int = 0,
    even: bool = False,
    extra: str = '',
    history: Path | None = None,
    dated: str = '',
) -> Path:
    """Build the fixture with the synthetic classes, under `version`, into the state directory `directory`; with
    `declared`, `BROAD`, `BOUNDED` and `DEEP` are concepts of it too; with `grandchildren`, C20 has that many
    children; with `even`, `EVEN` is a concept of it; `extra` is more classes, as OWL text. `history` is the release's
    history file; without one, `FIXTURE_VERSION` takes the fixture's and another version is built without. `dated`
    replaces the release's date."""
    text = FIXTURE.read_text(encoding='utf-8')
    for code in (TOP, HUNDRED, MANY, FEW, ABSENT, APEX, STEP, MIDDLE, SHORTCUT, BELOW, DEEP, EVEN, *CHILDREN):
        assert f'#{code}"' not in text, f'the fixture already names {code}'
    assert VERSION_INFO in text
    text = text.replace(VERSION_INFO, VERSION_INFO.replace(FIXTURE_VERSION, version))
    if dated:
        assert _DATE in text
        text = text.replace(_DATE, f'<dc:date>{dated}</dc:date>')
    source = directory.parent / f'{directory.name}.owl'
    classes = _classes() + (_declared() if declared else '') + _grandchildren(grandchildren, text)
    classes += _class(EVEN, ''.join(map(_stated, HUNDRED_CHILDREN))) if even else ''
    classes += extra
    _ = source.write_text(text.replace('</rdf:RDF>', classes + '</rdf:RDF>'), encoding='utf-8')
    fixtures = HISTORY if version == FIXTURE_VERSION else None
    build(source, directory, history=history or fixtures)
    return directory


def load_long(database: Database, directory: Path, sizes: tuple[int, ...]) -> State:
    """The committed fixture with, for the i-th of `sizes`, `long_hub(i)` with that many children, each also with the
    association A2 to it, and `long_sink(i)` with that many parents; built into `directory`, loaded and made current.
    The children are `long_code(i, 0)` on, the parents `long_code(i, size)` on."""
    text = FIXTURE.read_text(encoding='utf-8')
    named = '        <P108>Synthetic</P108>\n'
    classes: list[tuple[str, str]] = []
    for index, size in enumerate(sizes):
        children = [long_code(index, at) for at in range(size)]
        parents = [long_code(index, size + at) for at in range(size)]
        child = _stated(long_hub(index)) + f'        <A2 rdf:resource="{_NS}{long_hub(index)}"/>\n' + named
        classes += [(long_hub(index), named), (long_sink(index), ''.join(map(_stated, parents)) + named)]
        classes += [(code, child) for code in children] + [(code, named) for code in parents]
    for code, _ in classes:
        assert f'#{code}"' not in text, f'the fixture already names {code}'
    source = directory / 'long.owl'
    added = ''.join(_class(code, lines) for code, lines in classes)
    _ = source.write_text(text.replace('</rdf:RDF>', added + '</rdf:RDF>'), encoding='utf-8')
    build(source, directory / 'long', history=HISTORY)
    return load_current(database, directory / 'long')


def long_hub(index: int) -> str:
    return f'C{900_001 + 2 * index}'


def long_sink(index: int) -> str:
    return f'C{900_002 + 2 * index}'


def long_code(index: int, at: int) -> str:
    return f'C{800_000 + 10_000 * index + at}'


class Sized(NamedTuple):
    """A concept whose four A4 lists, search results and filter results have `size` entries each: `hub` has `size`
    children, `sink` has `size` parents; the children's names hold the word `word`, and each has the P363 value
    `word`."""

    size: int
    hub: str
    sink: str
    word: str


def _sized_classes(sized: Sized, first: int) -> list[tuple[str, str]]:
    """The classes of `sized`, its invented codes counted from `first`: each code with its statements."""
    children = [f'C{first + index}' for index in range(sized.size)]
    parents = [f'C{first + sized.size + index}' for index in range(sized.size)]
    child = f'        <P108>Synthetic {sized.word}</P108>\n        <P363>{sized.word}</P363>\n'
    named = '        <P108>Synthetic</P108>\n'
    return [
        (sized.hub, named),
        (sized.sink, ''.join(_stated(parent) for parent in parents) + named),
        *((code, _stated(sized.hub) + child) for code in children),
        *((code, named) for code in parents),
    ]


def load_sized(database: Database, directory: Path, lists: tuple[Sized, ...]) -> State:
    """The committed fixture with the classes of each of `lists` added, built into `directory`, loaded and made
    current."""
    text = FIXTURE.read_text(encoding='utf-8')
    classes = [item for index, sized in enumerate(lists) for item in _sized_classes(sized, 800_000 + 10_000 * index)]
    for code, _ in classes:
        assert f'#{code}"' not in text, f'the fixture already names {code}'
    source = directory / 'sized.owl'
    added = ''.join(_class(code, lines) for code, lines in classes)
    _ = source.write_text(text.replace('</rdf:RDF>', added + '</rdf:RDF>'), encoding='utf-8')
    build(source, directory / 'sized', history=HISTORY)
    return load_current(database, directory / 'sized')


def load_hierarchy(  # noqa: PLR0913 - the switches of `build_hierarchy_state`
    database: Database,
    directory: Path,
    *,
    second: bool = False,
    declared: bool = False,
    grandchildren: int = 0,
    even: bool = False,
) -> State:
    """Build the synthetic hierarchy into `directory`, load it and make it current; with `second`, load the same
    hierarchy as version `SYNTHETIC_VERSION` too, not current; with `declared`, the current one declares `BROAD` and
    `BOUNDED`, and it has the `grandchildren` asked, and with `even` it has `EVEN`. The current state."""
    first = build_hierarchy_state(directory / 'hierarchy', declared=declared, grandchildren=grandchildren, even=even)
    others = [build_hierarchy_state(directory / 'second', version=SYNTHETIC_VERSION)] if second else []
    return load_current(database, first, *others)
