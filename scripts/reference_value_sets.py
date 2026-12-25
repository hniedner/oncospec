# pyright: reportAny=false, reportExplicitAny=false
"""A reference reading of A9's value sets (#45), in plain Python over a built state directory's files.

It is written from the design on #45 and the contract (`spec/openapi.yaml`, `ValueSetAnswer` and `MemberList`), not
from the service or its queries, so that the service's answer and this one are two independent readings; only an item's
concept is read as A4's are (`check_a4.reference_item`: A2's summary with `active`, or the code alone).

`ValueSets(state_dir)` reads, once each:
- `associations.jsonl`: the `A8` (Concept_In_Subset) rows, each the subset it targets and its member, the row's `code`;
- `concepts.jsonl`, in one pass: the state's codes, each concept's first `P372` (Publish_Value_Set) value as the
  release spells it (26.09d holds at most one a concept), and the item of each code a value set or a member names;
- `manifest.json` and `release.json`: the state an answer names, its terminology and version, and the release's `date`
  where it has one.

A value set is a concept of the state that an `A8` row targets, or that holds `P372` `Yes` (the advisor's addition on
#45): a concept marked `No` with members is one, one marked `No` without is not, and a code the state holds no concept
of is not one. Its direct members are the distinct codes of the rows that target it, by code number, paged by keyset:
the last code of a page is the key of the next.
"""

from collections import defaultdict
from dataclasses import dataclass
import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import final

from scripts.check_a4 import reference_item

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

PAGE: Final = 100
"""The contract's page of members."""

_SUBSET: Final = 'A8'
_PUBLISH: Final = 'P372'
_YES: Final = 'Yes'


def number(code: str) -> int:
    """The number of a code: `C123` is 123."""
    return int(code[1:])


def _lines(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(encoding='utf-8') as lines:
        for line in lines:
            yield json.loads(line)


def _subsets(state_dir: Path) -> dict[str, set[str]]:
    """Each code an `A8` row targets, and the codes of its rows."""
    rows: dict[str, set[str]] = defaultdict(set)
    for row in _lines(state_dir / 'associations.jsonl'):
        if row['association'] == _SUBSET:
            rows[row['target']].add(row['code'])
    return rows


def _publish_of(concept: dict[str, Any]) -> str | None:
    """A concept's first `P372` value, or None."""
    return next((entry['value'] for entry in concept['annotations'] if entry['code'] == _PUBLISH), None)


@dataclass(frozen=True)
class MemberPage:
    """A page of a value set's direct members: their items, the whole list's total, and the last code served while
    more follow (None on the last page)."""

    members: list[dict[str, Any]]
    total: int
    after: str | None


@final
class ValueSets:
    """The value sets of one built state, read once."""

    def __init__(self, state_dir: Path) -> None:
        manifest = json.loads((state_dir / 'manifest.json').read_text(encoding='utf-8'))
        date = json.loads((state_dir / 'release.json').read_text(encoding='utf-8')).get('date')
        self.state: Final[dict[str, str]] = {
            'terminology': manifest['terminology'],
            'version': manifest['version'],
            **({} if date is None else {'date': date}),
        }
        rows = _subsets(state_dir)
        named = {code for target, members in rows.items() for code in (target, *members)}
        self._publish: dict[str, str] = {}
        self._items: dict[str, dict[str, Any]] = {}
        concepts: set[str] = set()
        for concept in _lines(state_dir / 'concepts.jsonl'):
            code = concept['code']
            concepts.add(code)
            publish = _publish_of(concept)
            if publish is not None:
                self._publish[code] = publish
            if code in named or publish == _YES:
                self._items[code] = reference_item(code, concept)
        self.concepts: Final = frozenset(concepts)
        marked = {code for code, value in self._publish.items() if value == _YES}
        self.codes: Final = frozenset((rows.keys() | marked) & concepts)
        """The value sets of the state."""
        self._members: dict[str, list[str]] = {code: sorted(rows.get(code, ()), key=number) for code in self.codes}

    def answer(self, code: str) -> dict[str, Any] | None:
        """What A9's value set answer must hold beside its licence: the state, the concept, the number of direct
        members and `publish` where the concept holds `P372`; None for a code that is no value set."""
        if code not in self.codes:
            return None
        publish = self._publish.get(code)
        return {
            'state': self.state,
            'concept': self._items[code],
            'members': len(self._members[code]),
            **({} if publish is None else {'publish': publish}),
        }

    def members(self, code: str, *, after: str | None = None, limit: int = PAGE) -> MemberPage:
        """The page of the direct members of the value set `code` after the code `after` (from the first without it),
        each as A4's item. A code that is no value set is refused with a `KeyError`."""
        members = self._members[code]
        later = [member for member in members if after is None or number(member) > number(after)]
        page = later[:limit]
        items = [self._items.get(member) or reference_item(member, None) for member in page]
        return MemberPage(items, len(members), page[-1] if len(later) > limit else None)

    def member_codes(self, code: str) -> list[str]:
        """The codes of the direct members of the value set `code`, by number."""
        return list(self._members[code])

    def most(self, size: int) -> list[str]:
        """The `size` value sets with the most direct members, a tie to the lower code number."""
        return sorted(self.codes, key=lambda code: (-len(self._members[code]), number(code)))[:size]

    def without_members(self) -> list[str]:
        """The value sets with no direct member (marked `P372` `Yes`, targeted by no `A8` row), by code number."""
        return sorted((code for code in self.codes if not self._members[code]), key=number)
