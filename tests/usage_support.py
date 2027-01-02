# pyright: reportAny=false, reportExplicitAny=false
"""Registry states with concept usage lines of the tests' own, and `usage`'s expected answers on them, by hand.

The committed NCIt and caDSR fixtures share no code: none of the NCIt codes the caDSR fixture uses is a concept of the
NCIt fixture, nor a descendant in its closure. So the join cannot be reached on them unaltered. The states here are the
caDSR fixture built, with its `concept_usage.jsonl` replaced (the manifest's checksum rewritten) by lines in the
builder's shape that name concepts of the NCIt fixture; the terminology state is the NCIt fixture's own. Data element
and item ids are made up. The closure the cases rely on is the fixture's: C4835 has C6621 and C6622; C3263 has C3810;
C3264 has C27291; C9292 has none.
"""

import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import NamedTuple

from oncospec import store
from oncospec.store import ROLES
from oncospec.usage import Asked
from oncospec.usage import UsageEntry
from oncospec.usage import Use
from tests.store_support import build_registry_state
from tests.store_support import replace_file

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from oncospec.store import State
    from tests.store_support import Database

ALL: Final = frozenset(ROLES)
OBJECT_CLASS, PROPERTY, REPRESENTATION, VALUE_MEANING = ROLES
UNKNOWN_CODE: Final = 'C99999999'
"""A code with a usage line marked `ncit` that the NCIt fixture has no concept for."""
COMPOUND_CODE: Final = 'C45255::24'
"""A compound code with a usage line marked `ncit`: no concept, and no number."""

type Key = tuple[str, str]
type Line = dict[str, Any]


def use_line(  # noqa: PLR0913 - the fields of a usage line
    code: str, role: str, item: Key, data_element: Key, *, ncit: bool = True, display_order: str = '0'
) -> Line:
    origin = 'NCI Thesaurus' if ncit else 'CTCAE'
    return {
        'code': code,
        'role': role,
        'item': list(item),
        'data_element': list(data_element),
        'origin': origin,
        'display_order': display_order,
        'ncit': ncit,
    }


def usage_lines(state_dir: Path) -> list[Line]:
    return [json.loads(line) for line in (state_dir / 'concept_usage.jsonl').read_text(encoding='utf-8').splitlines()]


def _written(lines: Iterable[Line]) -> bytes:
    return ''.join(json.dumps(line) + '\n' for line in lines).encode()


def build_usage_state(directory: Path, lines: Iterable[Line]) -> Path:
    """The caDSR fixture built into `directory`, its concept usage replaced by `lines`, with a data element that states
    nothing for each that the fixture does not have."""
    state_dir = build_registry_state(directory)
    lines = list(lines)
    replace_file(state_dir, 'concept_usage.jsonl', _written(lines))
    held = [json.loads(line) for line in (state_dir / 'data_elements.jsonl').read_text(encoding='utf-8').splitlines()]
    known = {(each['PUBLICID'], each['VERSION']) for each in held}
    made = dict.fromkeys(key for line in lines if (key := tuple(line['data_element'])) not in known)
    held += [{'PUBLICID': public_id, 'VERSION': version} for public_id, version in made]
    replace_file(state_dir, 'data_elements.jsonl', _written(held))
    return state_dir


def load_state(database: Database, state_dir: Path) -> State:
    """Load the built state in `state_dir`, of either kind, make it current and return it."""
    manifest = json.loads((state_dir / 'manifest.json').read_bytes())
    kind = 'registry' if 'registry' in manifest else 'terminology'
    source, version = manifest[kind], manifest['version']

    async def load(connection: Any) -> State:  # noqa: ANN401
        await store.load(connection, state_dir)
        await store.activate(connection, source, version)
        state = await store.resolve(connection, source, version, kind=kind)
        assert state is not None
        return state

    return database.run(load)


A: Final = ('992', '2')
B: Final = ('992', '2.1')
C: Final = ('992', '2.10')
D: Final = ('992', '2.9')
E: Final = ('992', '10')
F: Final = ('10000', '1')
"""The data elements of C4835 and its descendants in usage's order: ids as numbers ('10000' is before '992' as text),
versions as the decimal
numbers they are, then as text (2 < 2.1 < 2.10 < 2.9 < 10; as text '10' is first, and 2.1 and 2.10 are one number)."""

LINES: Final = [
    # A: several uses, written here out of order; one twice with another display order.
    use_line('C6622', OBJECT_CLASS, ('500', '1'), A),
    use_line('C4835', VALUE_MEANING, ('10000', '1'), A),
    use_line('C4835', VALUE_MEANING, ('999', '10'), A),
    use_line('C4835', VALUE_MEANING, ('999', '2'), A),
    use_line('C4835', VALUE_MEANING, ('999', '2'), A, display_order='1'),
    use_line('C4835', PROPERTY, ('20000', '1'), A),
    use_line('C4835', OBJECT_CLASS, ('30000', '1'), A),
    use_line('C6621', REPRESENTATION, ('1', '1'), A),
    use_line('C6621', PROPERTY, ('902', '1'), A, ncit=False),
    use_line('C4835', PROPERTY, ('901', '1'), F),
    use_line('C6621', OBJECT_CLASS, ('900', '1'), E),
    use_line('C6622', VALUE_MEANING, ('800', '1'), D),
    use_line('C4835', REPRESENTATION, ('700', '1'), C),
    use_line('C6621', PROPERTY, ('600', '1'), B),
    # A data element whose only line on C4835 is not an NCIt reference: it uses nothing here.
    use_line('C4835', VALUE_MEANING, ('903', '1'), ('500', '1'), ncit=False),
    use_line('C9292', OBJECT_CLASS, ('904', '1'), ('100', '1')),
    use_line('C27291', PROPERTY, ('905', '1'), ('200', '1')),
    use_line('C3264', PROPERTY, ('906', '1'), ('200', '1')),
    use_line('C3810', PROPERTY, ('907', '1'), ('300', '1')),
    use_line(UNKNOWN_CODE, PROPERTY, ('908', '1'), ('400', '1')),
    # A compound code the registry marks as an NCIt reference (the full export has 719 such lines).
    use_line(COMPOUND_CODE, PROPERTY, ('909', '1'), ('400', '1')),
]


def entry(data_element: Key, *uses: tuple[str, str, Key]) -> UsageEntry:
    return UsageEntry(data_element, [Use(code, role, item) for code, role, item in uses], len(uses), {}, None)


A_OWN: Final = (
    ('C4835', OBJECT_CLASS, ('30000', '1')),
    ('C4835', PROPERTY, ('20000', '1')),
    ('C4835', VALUE_MEANING, ('999', '2')),
    ('C4835', VALUE_MEANING, ('999', '10')),
    ('C4835', VALUE_MEANING, ('10000', '1')),
)
A_BELOW: Final = (('C6621', REPRESENTATION, ('1', '1')), ('C6622', OBJECT_CLASS, ('500', '1')))

WHOLE: Final = [
    entry(A, *A_OWN, *A_BELOW),
    entry(B, ('C6621', PROPERTY, ('600', '1'))),
    entry(C, ('C4835', REPRESENTATION, ('700', '1'))),
    entry(D, ('C6622', VALUE_MEANING, ('800', '1'))),
    entry(E, ('C6621', OBJECT_CLASS, ('900', '1'))),
    entry(F, ('C4835', PROPERTY, ('901', '1'))),
]
"""C4835 with descendants, every role."""


class Case(NamedTuple):
    """A query and its whole answer."""

    code: str
    descendants: bool
    roles: frozenset[str]
    entries: list[UsageEntry]

    @property
    def asked(self) -> Asked:
        return Asked(self.code, self.descendants, self.roles)


CASES: Final = {
    'the code and its descendants': Case('C4835', True, ALL, WHOLE),
    'the code alone': Case('C4835', False, ALL, [entry(A, *A_OWN), WHOLE[2], WHOLE[5]]),
    'object classes only': Case('C4835', True, frozenset({OBJECT_CLASS}), [entry(A, A_OWN[0], A_BELOW[1]), WHOLE[4]]),
    'properties only': Case('C4835', True, frozenset({PROPERTY}), [entry(A, A_OWN[1]), WHOLE[1], WHOLE[5]]),
    'representations only': Case('C4835', True, frozenset({REPRESENTATION}), [entry(A, A_BELOW[0]), WHOLE[2]]),
    'value meanings only': Case('C4835', True, frozenset({VALUE_MEANING}), [entry(A, *A_OWN[2:]), WHOLE[3]]),
    'two roles': Case(
        'C4835',
        True,
        frozenset({OBJECT_CLASS, PROPERTY}),
        [entry(A, A_OWN[0], A_OWN[1], A_BELOW[1]), WHOLE[1], WHOLE[4], WHOLE[5]],
    ),
    'uses ordered by the code as a number': Case(
        'C3264',
        True,
        ALL,
        [entry(('200', '1'), ('C3264', PROPERTY, ('906', '1')), ('C27291', PROPERTY, ('905', '1')))],
    ),
    'only a descendant is used': Case('C3263', True, ALL, [entry(('300', '1'), ('C3810', PROPERTY, ('907', '1')))]),
    'only a descendant is used, not asked for': Case('C3263', False, ALL, []),
    'a concept with no use': Case('C12578', True, ALL, []),
    'no use in the role asked for': Case('C9292', True, frozenset({PROPERTY}), []),
}
