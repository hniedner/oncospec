"""The platform routes (P1, P5): the loaded states, the time limits, and the contract itself, served at
`/openapi.json` (X12) as one of its own paths, with the rules of the others."""

from typing import Final

from fastapi import Request  # noqa: TC002 (FastAPI resolves a route's annotations at run time)
from fastapi.responses import Response  # noqa: TC002 (FastAPI resolves a route's annotations at run time)

from oncospec import contract
from oncospec.service.answers import CURRENT_CACHE
from oncospec.service.answers import check_query
from oncospec.service.answers import tagged
from oncospec.service.keys import MAX_BODY
from oncospec.service.keys import MAX_ITEMS
from oncospec.service.reads import TIME_LIMITS
from oncospec.service.reads import Store
from oncospec.service.reads import listed


class Platform:
    """The platform routes over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def list_states(self, request: Request) -> Response:
        """P1: every loaded state of either kind, by source, then in load order, with its kind, its table layout, the
        SHA-256 recorded for its manifest and whether `current` names it. Read from the catalogue alone."""
        check_query(request, frozenset())
        states = [
            {
                'kind': entry.state.kind,
                'source': entry.state.source,
                'version': entry.state.version,
                'layout': entry.state.layout,
                'manifestSha256': entry.manifest_sha256,
                'current': entry.current,
            }
            for entry, _date in await listed(self.reads, 'P1')
        ]
        return tagged(request, {'states': states}, {'Cache-Control': CURRENT_CACHE})

    async def list_limits(self, request: Request) -> Response:
        """P5: each built operation's time limit, by operation id, as the service holds its reads to it (X10), and
        the bounds on the keys and the body of A3 and A7's replacements."""
        check_query(request, frozenset())
        bounds = {name: {'maxItems': MAX_ITEMS, 'maxBodyBytes': MAX_BODY} for name in ('A3', 'A7')}
        limits = [
            {'operation': name, 'timeLimitSeconds': seconds, **bounds.get(name, {})}
            for name, seconds in sorted(TIME_LIMITS.items())
        ]
        return tagged(request, {'limits': limits}, {'Cache-Control': CURRENT_CACHE})


async def served_contract(request: Request) -> Response:
    """P5: the contract the service answers by, tagged and cached as the other routes; a query is refused."""
    check_query(request, frozenset())
    return tagged(request, contract.document(), {'Cache-Control': CURRENT_CACHE})
