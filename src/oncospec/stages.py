"""How far a concept has gone from use, by one rule for the answers and the search indexes (D45)."""

from typing import TYPE_CHECKING
from typing import Final

if TYPE_CHECKING:
    from collections.abc import Iterable

STAGES: Final = ('active', 'deprecated', 'obsolete', 'retired')
"""From a concept in use to one that is gone; nothing after the first should be used for new work."""
_BY_STATUS: Final = {'Deprecated_Concept': 'deprecated', 'Obsolete_Concept': 'obsolete', 'Retired_Concept': 'retired'}


def stage(annotations: Iterable[tuple[str, str]]) -> str:
    """The furthest stage that a concept has reached, from its annotations as (property, value). The mark
    `owl:deprecated`, which the builder serves only as true, means retired; the status Deprecated_Concept does not."""
    reached = {STAGES[0]}
    for code, value in annotations:
        if code == 'owl:deprecated':
            reached.add(STAGES[-1])
        elif code == 'P310' and value in _BY_STATUS:
            reached.add(_BY_STATUS[value])
    return max(reached, key=STAGES.index)
