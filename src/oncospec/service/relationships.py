"""The relationships route (A5): a concept's roles and associations, outgoing and incoming, paged by cursor (X4) as
A4's lists are."""

from typing import Annotated
from typing import Final
from typing import Literal

from fastapi import Query
from fastapi import Request
from fastapi.responses import Response  # noqa: TC002 (FastAPI resolves a route's annotations at run time)

from oncospec.service.answers import pattern
from oncospec.service.hierarchy import CodeParam  # noqa: TC001 (FastAPI resolves a route's annotations at run time)
from oncospec.service.hierarchy import CursorParam  # noqa: TC001 (FastAPI resolves a route's annotations at run time)
from oncospec.service.hierarchy import TerminologyParam  # noqa: TC001 (FastAPI resolves a route's annotations at run time)
from oncospec.service.hierarchy import VersionParam  # noqa: TC001 (FastAPI resolves a route's annotations at run time)
from oncospec.service.reads import Store  # noqa: TC001 (the constructor's parameter)


class Relationships:
    """The relationships route over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def get_relationships(  # noqa: PLR0913 - the request, the path's three parts and the query's three
        self,
        request: Request,
        t: TerminologyParam,
        v: VersionParam,
        code: CodeParam,
        *,
        kind: Annotated[str | None, Query(pattern=pattern('kind'))] = None,
        direction: Annotated[Literal['outgoing', 'incoming'] | None, Query()] = None,
        cursor: CursorParam = None,
    ) -> Response:
        """A5: a page of the relationships of `code` in the state `t@v`, within `kind` and `direction` if given."""
        del request, t, v, code, kind, direction, cursor
        raise NotImplementedError
