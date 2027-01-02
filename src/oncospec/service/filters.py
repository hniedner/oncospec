"""The filters that both searches take (#203): by words (A8) and by words and meaning (S1).

The index narrows by them. Whether the release has what they name is asked of the store first, so that an empty answer
never hides a wrong name.
"""

from dataclasses import dataclass
import re
from typing import TYPE_CHECKING
from typing import Annotated
from typing import Final
from typing import cast
from urllib.parse import quote
from urllib.parse import urlencode

from fastapi import Depends
from fastapi import Query

from oncospec import queries
from oncospec import value_sets
from oncospec.contract import enum
from oncospec.contract import max_length
from oncospec.contract import pattern
from oncospec.search import LONGEST_VALUE
from oncospec.service.problems import ProblemError
from oncospec.stages import STAGES

if TYPE_CHECKING:
    from asyncpg.pool import PoolConnectionProxy

    from oncospec import store
    from oncospec.search import Filters

FILTERS: Final = frozenset({'stage', 'status', 'property', 'valueSet'})
"""The names of the filters in a query."""
REPEATED: Final = frozenset({'stage'})
"""Those of them that may be given more than once."""
_PROPERTY: Final = re.compile(pattern('property'))
_VALUE_SET: Final = re.compile(pattern('searchedValueSet'))
type Checked = dict[str, str | list[str]]
"""The filters asked, as the answer repeats them."""


def as_query(filters: Checked) -> str:
    """The filters as the rest of a query, which begins with an `&`; nothing where there are none."""
    return f'&{urlencode(filters, doseq=True, quote_via=quote)}' if filters else ''


def as_kept(filters: Checked) -> Filters:
    """The filters as an index takes them."""
    return {name: tuple(value) if isinstance(value, list) else (value,) for name, value in filters.items()}


def _is_status(value: str) -> bool:
    return value in enum('ConceptStatus')


def _is_property(value: str) -> bool:
    return len(value.partition(':')[2]) <= LONGEST_VALUE and _PROPERTY.fullmatch(value) is not None


def _is_value_set(value: str) -> bool:
    return len(value) <= max_length('searchedValueSet') and _VALUE_SET.fullmatch(value) is not None


_FORMS: Final = {
    'status': (_is_status, "status is not a concept status of the release's list"),
    'property': (
        _is_property,
        f'property takes a property code, alone or with a colon and a value of at most {LONGEST_VALUE} characters',
    ),
    'valueSet': (_is_value_set, 'valueSet takes the code of a value set, or *'),
}


@dataclass(frozen=True)
class _Narrowed:
    """The filters of a request. They are checked in the route and not by FastAPI, so that a refusal names the state."""

    stage: Annotated[list[str] | None, Query()] = None
    status: Annotated[str | None, Query()] = None
    property_: Annotated[str | None, Query(alias='property')] = None
    value_set: Annotated[str | None, Query(alias='valueSet')] = None

    async def checked(self, connection: PoolConnectionProxy, state: store.State, answer: dict[str, str]) -> Checked:
        """The filters asked; a problem where one has not the contract's form, or where the release does not have the
        status, the property or the value set."""
        filters = self._formed(answer)
        code = None if self.property_ is None else self.property_.partition(':')[0]
        if self.status is not None or code is not None:
            has = await queries.release_has(connection, state, status=self.status, prop=code)
            lacked = [name for name, held in has.items() if not held]
            if lacked:
                detail = f'{state.source}@{state.version} has no such {" and ".join(lacked)}'
                raise ProblemError('invalid-request', detail, answer)
        asked = self.value_set
        if asked not in {None, '*'} and await value_sets.value_set(connection, state, cast('str', asked)) is None:
            raise ProblemError('invalid-request', f'valueSet: {asked} is no value set of the release', answer)
        return filters

    def _formed(self, answer: dict[str, str]) -> Checked:
        given = (('status', self.status), ('property', self.property_), ('valueSet', self.value_set))
        asked: Checked = {name: value for name, value in given if value is not None}
        wrong = [_FORMS[name][1] for name, value in given if value is not None and not _FORMS[name][0](value)]
        if self.stage is not None:
            asked['stage'] = [one for one in STAGES if one in self.stage]
            if len(asked['stage']) != len(self.stage):
                wrong.append(f'stage takes {", ".join(STAGES)}, each at most once')
        if wrong:
            raise ProblemError('invalid-request', '; '.join(wrong), answer)
        return asked


Narrowed = Annotated[_Narrowed, Depends()]
