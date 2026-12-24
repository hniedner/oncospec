"""The batch read (A3): concepts by code, many at once, one result for every key sent, in the order sent.

The keys are read in one round trip (`code = any($1)` with ordinality) within A3's time limit. Each result is `found`
with A2's concept in the asked view, `not-found`, or `malformed`; nothing is cut, and the bounds on the keys and the
body are refused, never clamped (D26).
"""

from typing import TYPE_CHECKING
from typing import Annotated
from typing import Final
from typing import Literal

from fastapi import Path
from fastapi import Query
from fastapi import Request
from fastapi.responses import Response  # noqa: TC002 (FastAPI resolves a route's annotations at run time)

from oncospec.service.answers import pattern

if TYPE_CHECKING:
    from oncospec.service.reads import Store


class Batch:
    """The batch route over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def get_concepts(
        self,
        request: Request,
        t: Annotated[str, Path(pattern=pattern('terminology'))],
        v: Annotated[str, Path(pattern=pattern('version'))],
        view: Annotated[Literal['summary', 'full'], Query()] = 'summary',
    ) -> Response:
        """A3: one result for each key of the body's `codes`, at its position, from the state `t@v`."""
        del request, t, v, view
        raise NotImplementedError
