# pyright: reportAny=false, reportExplicitAny=false
"""Compare a built NCIt state's links with EVS's recordings of the same concepts (D4: the stated file reproduces EVS).

Usage: python scripts/compare_recordings.py <state-dir> <cut.json> <report.json>

`<cut.json>` is written by `scripts/cut_recordings.py`. For each recorded concept and each field its body holds, the
state's answer, read from its files alone, is compared with EVS's as a set:

- `parents`: (code, defining) over both kinds of edge, EVS's missing `defining` read as false; `parentsStated`, the
  `rdfs:subClassOf` edges alone against the same record, is reported beside it to show which of the two reproduces
  EVS, and is not judged;
- `children`: the concepts with the concept among their parents (both kinds); `leaf`: whether there is none;
- `roles`: (role, target) of the concept's own roles and those of all its ancestors (EVS serves them so; the recorded
  `group` text is not compared);
- `associations`: (association, target); `inverseAssociations`: (association, source) of the rows that target the
  concept; `inverseRoles`: (role, source) of the stated role rows that target it. The memberships EVS computes (a
  `computed` qualifier; no source file states them) are left out and counted as `computed`.

EVS's side is read as far as the state reaches only in a cut state (the fixture: a parent it names is not one of its
concepts), so that it can be compared: recorded children and inverse sources that are not concepts of the state are
left out; a non-leaf counts as a leaf when none of its recorded children is in the state, or when EVS recorded no
children; and the inherited roles are compared exactly when every ancestor of the concept is a concept of the state,
else ours must be among EVS's. A state that is no cut (the full release) is compared exactly in every field;
`restricted` counts the concepts where a field was read only so far.

The report gives, per field, how many concepts were compared and agreed, and each difference. Exit 1 if a judged field
has a difference.
"""

from collections import defaultdict
import json
from pathlib import Path
import re
import sys
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import final

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterable
    from collections.abc import Iterator
    from collections.abc import Sequence

type Body = dict[str, Any]
type Answer = tuple[object, object, bool]
"""The state's answer, EVS's, and whether EVS's was read only as far as the state reaches."""

_UNJUDGED: Final = frozenset({'parentsStated'})
_CODE: Final = re.compile(rb'\{"code":"(C\d+)"')
_USAGE: Final = 'usage: compare_recordings.py <state-dir> <cut.json> <report.json>\n'


def _lines(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(encoding='utf-8') as lines:
        for line in lines:
            yield json.loads(line)


@final
class State:
    """The links of a built state, indexed by concept."""

    def __init__(self, state_dir: Path) -> None:
        with (state_dir / 'concepts.jsonl').open('rb') as lines:
            self.concepts: frozenset[str] = frozenset(
                match[1].decode() for line in lines if (match := _CODE.match(line)) is not None
            )
        self.parents: dict[str, set[tuple[str, bool]]] = defaultdict(set)
        self.children: dict[str, set[str]] = defaultdict(set)
        for row in _lines(state_dir / 'parents.jsonl'):
            self.parents[row['code']].add((row['parent'], row['defining']))
            self.children[row['parent']].add(row['code'])
        self.roles, self.inverse_roles = self._links(state_dir / 'roles.jsonl', 'role')
        self.associations, self.inverse_associations = self._links(state_dir / 'associations.jsonl', 'association')
        self.ancestors: dict[str, set[str]] = defaultdict(set)
        for row in _lines(state_dir / 'closure.jsonl'):
            self.ancestors[row['descendant']].add(row['ancestor'])
        self.cut: Final = not set(self.children) <= self.concepts

    @staticmethod
    def _links(path: Path, kind: str) -> tuple[dict[str, set[tuple[str, str]]], dict[str, set[tuple[str, str]]]]:
        """(kind, target) by source and (kind, source) by target."""
        forward: dict[str, set[tuple[str, str]]] = defaultdict(set)
        inverse: dict[str, set[tuple[str, str]]] = defaultdict(set)
        for row in _lines(path):
            forward[row['code']].add((row[kind], row['target']))
            inverse[row['target']].add((row[kind], row['code']))
        return forward, inverse

    def known(self, codes: Iterable[str]) -> list[str]:
        return sorted(code for code in codes if code in self.concepts)


def _computed(entry: dict[str, Any]) -> bool:
    return any(qualifier.get('type') == 'computed' for qualifier in entry.get('qualifiers', []))


def _pairs(entries: list[dict[str, Any]]) -> set[tuple[str, str]]:
    """The recorded (code, relatedCode) pairs, without those EVS computed."""
    return {(entry['code'], entry['relatedCode']) for entry in entries if not _computed(entry)}


def _recorded_parents(body: Body) -> list[tuple[str, bool]]:
    return sorted((entry['code'], entry.get('defining', False)) for entry in body['parents'])


def _parents(state: State, code: str, body: Body) -> Answer:
    return sorted(state.parents[code]), _recorded_parents(body), False


def _parents_stated(state: State, code: str, body: Body) -> Answer:
    return sorted(edge for edge in state.parents[code] if not edge[1]), _recorded_parents(body), False


def _children(state: State, code: str, body: Body) -> Answer:
    theirs = [entry['code'] for entry in body['children']]
    kept = state.known(theirs) if state.cut else sorted(theirs)
    return sorted(state.children[code]), kept, len(kept) < len(theirs)


def _leaf(state: State, code: str, body: Body) -> Answer:
    ours = not state.children[code]
    if body['leaf']:
        return ours, True, False
    if 'children' in body and state.cut:
        outside = not state.known(entry['code'] for entry in body['children'])
        return ours, outside, outside
    return ours, ours and state.cut, ours and state.cut


def _roles(state: State, code: str, body: Body) -> Answer:
    ours = set(state.roles[code]).union(*(state.roles[ancestor] for ancestor in state.ancestors[code]))
    theirs = _pairs(body['roles'])
    if not state.cut or state.ancestors[code] <= state.concepts:
        return sorted(ours), sorted(theirs), False
    return sorted(ours), sorted(theirs & ours if ours <= theirs else theirs), True


def _associations(state: State, code: str, body: Body) -> Answer:
    return sorted(state.associations[code]), sorted(_pairs(body['associations'])), False


def _inverse(
    field: str, index: Callable[[State], dict[str, set[tuple[str, str]]]]
) -> Callable[[State, str, Body], Answer]:
    def answer(state: State, code: str, body: Body) -> Answer:
        theirs = _pairs(body[field])
        kept = {pair for pair in theirs if pair[1] in state.concepts or not state.cut}
        return sorted(index(state)[code]), sorted(kept), kept != theirs

    return answer


FIELDS: Final[dict[str, tuple[str, Callable[[State, str, Body], Answer]]]] = {
    'parents': ('parents', _parents),
    'parentsStated': ('parents', _parents_stated),
    'children': ('children', _children),
    'leaf': ('leaf', _leaf),
    'roles': ('roles', _roles),
    'associations': ('associations', _associations),
    'inverseAssociations': ('inverseAssociations', _inverse('inverseAssociations', lambda s: s.inverse_associations)),
    'inverseRoles': ('inverseRoles', _inverse('inverseRoles', lambda s: s.inverse_roles)),
}
"""Per reported field: the recorded field it reads, and the comparison."""


def _field(state: State, cut: dict[str, Any], name: str) -> dict[str, Any]:
    recorded, answer = FIELDS[name]
    report: dict[str, Any] = {'compared': 0, 'agreed': 0, 'computed': 0, 'restricted': 0, 'differences': []}
    for code in sorted(cut['concepts'], key=lambda c: int(c[1:])):
        body = cut['concepts'][code]['body']
        if recorded in body:
            ours, theirs, restricted = answer(state, code, body)
            report['compared'] += 1
            report['restricted'] += restricted
            entries: list[dict[str, Any]] = body[recorded] if isinstance(body[recorded], list) else []
            report['computed'] += sum(_computed(entry) for entry in entries)
            report['agreed'] += ours == theirs
            if ours != theirs:
                report['differences'].append({'code': code, 'ours': ours, 'theirs': theirs})
    return report


def compare(state_dir: Path, cut: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The report: per field, the concepts compared and agreed, and each difference."""
    state = State(state_dir)
    return {name: _field(state, cut, name) for name in FIELDS}


def main(argv: Sequence[str]) -> int:
    if len(argv) != 3:  # noqa: PLR2004 - the three paths of the usage line
        _ = sys.stderr.write(_USAGE)
        return 2
    state_dir, cut_path, report_path = map(Path, argv)
    report = compare(state_dir, json.loads(cut_path.read_text(encoding='utf-8')))
    _ = report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    failed = [name for name, field in report.items() if field['differences'] and name not in _UNJUDGED]
    for name in failed:
        _ = sys.stderr.write(f'{name}: {len(report[name]["differences"])} differences\n')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
