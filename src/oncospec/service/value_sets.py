"""The value set routes (A9): a value set of the release, and a page of its direct members, paged by cursor (X4) as
A4's lists are.

A value set is a concept that is the target of at least one `A8` (Concept_In_Subset) association, or that holds `P372`
(Publish_Value_Set) `Yes`; any other code is `unknown-value-set`. Its members are the codes whose `A8` association
targets it, by code number, each item as A4's (A2's summary with `active`). A cursor is bound to the value set and the
release read, and every part is checked by form before any is echoed.
"""

from typing import TYPE_CHECKING
from typing import Annotated
from typing import Final

from fastapi import Path
from fastapi import Request
from fastapi.responses import Response  # noqa: TC002 (FastAPI resolves a route's annotations at run time)

from oncospec.service.answers import pattern
from oncospec.service.hierarchy import CursorParam  # noqa: TC001 (FastAPI resolves a route's annotations at run time)
from oncospec.service.hierarchy import TerminologyParam  # noqa: TC001
from oncospec.service.hierarchy import VersionParam  # noqa: TC001

if TYPE_CHECKING:
    from oncospec.service.reads import Store

ValueSetParam = Annotated[str, Path(pattern=pattern('valueSet'))]


class ValueSets:
    """The value set routes over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def get_value_set(
        self,
        request: Request,
        t: TerminologyParam,
        v: VersionParam,
        id: ValueSetParam,  # noqa: A002 - the contract's name
    ) -> Response:
        """A9: the value set `id` of the state `t@v`: its concept, the number of its direct members, its `P372`."""
        del request, t, v, id
        raise NotImplementedError

    async def get_members(
        self,
        request: Request,
        t: TerminologyParam,
        v: VersionParam,
        id: ValueSetParam,  # noqa: A002 - the contract's name
        cursor: CursorParam = None,
    ) -> Response:
        """A9: a page of the direct members of the value set `id` of the state `t@v`."""
        del request, t, v, id, cursor
        raise NotImplementedError
