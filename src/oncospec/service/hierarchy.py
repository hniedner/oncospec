"""The hierarchy routes (A4): a concept's parents and children in NCIt's own hierarchy, paged by cursor (X4).

A list's answer names its content state (X1), carries the licence statement (X8) and its total, and names the next
page by a path pinned to the release read and by the bare cursor, both null on the last page. A cursor is bound to its
list, concept and release.
"""

from typing import Annotated
from typing import Final

from fastapi import Path
from fastapi import Request
from fastapi.responses import Response  # noqa: TC002 (FastAPI resolves a route's annotations at run time)

from oncospec.service.answers import pattern
from oncospec.service.reads import Store  # noqa: TC001 (the constructor's parameter)

PAGE: Final = 100
"""The fixed page size of every A4 list."""


class Hierarchy:
    """The hierarchy routes over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def get_parents(
        self,
        request: Request,
        t: Annotated[str, Path(pattern=pattern('terminology'))],
        v: Annotated[str, Path(pattern=pattern('version'))],
        code: Annotated[str, Path(pattern=pattern('code'))],
    ) -> Response:
        """A4: a page of the parents of `code` in the state `t@v`."""
        del request, t, v, code
        raise NotImplementedError(PAGE)

    async def get_children(
        self,
        request: Request,
        t: Annotated[str, Path(pattern=pattern('terminology'))],
        v: Annotated[str, Path(pattern=pattern('version'))],
        code: Annotated[str, Path(pattern=pattern('code'))],
    ) -> Response:
        """A4: a page of the children of `code` in the state `t@v`."""
        del request, t, v, code
        raise NotImplementedError(PAGE)
