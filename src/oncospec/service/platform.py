"""The platform routes (P1, P5): the loaded states, the time limits, and the contract itself, served at
`/openapi.json` (X12) as one of its own paths, with the rules of the others."""

from typing import TYPE_CHECKING
from typing import Final

from fastapi import Request  # noqa: TC002 (FastAPI resolves a route's annotations at run time)
from fastapi.responses import Response  # noqa: TC002 (FastAPI resolves a route's annotations at run time)

from oncospec import contract
from oncospec.service.answers import check_query
from oncospec.service.answers import tagged
from oncospec.service.keys import MAX_BODY
from oncospec.service.keys import MAX_ITEMS
from oncospec.service.reads import TIME_LIMITS
from oncospec.service.reads import Store
from oncospec.service.reads import listed
from oncospec.service.terminology import TERMINOLOGY

if TYPE_CHECKING:
    from collections.abc import Callable

    from oncospec import store


class Platform:
    """The platform routes over the reader's store."""

    def __init__(self, reads: Store, searches: dict[str, Callable[[store.Loaded], bool]]) -> None:
        self.reads: Final = reads
        self._searches: Final = searches
        """By name, each way to search, and whether it finds the concepts of a loaded state."""

    async def list_states(self, request: Request) -> Response:
        """P1: every loaded state of either kind, by source, then in load order, with its kind, its table layout, the
        SHA-256 recorded for its manifest, whether `current` names it, and how a terminology can be searched. Read from
        the catalogue alone."""
        check_query(request, frozenset())
        states = [
            {
                'kind': entry.state.kind,
                'source': entry.state.source,
                'version': entry.state.version,
                'layout': entry.state.layout,
                'manifestSha256': entry.manifest_sha256,
                'current': entry.current,
                **self._searched(entry),
            }
            for entry, _date in await listed(self.reads, 'P1')
        ]
        return tagged(request, {'states': states})

    def _searched(self, entry: store.Loaded) -> dict[str, list[str]]:
        if entry.state.kind != TERMINOLOGY:
            return {}
        return {'searches': [name for name, holds in self._searches.items() if holds(entry)]}

    async def list_limits(self, request: Request) -> Response:
        """P5: each built operation's time limit, by operation id, as the service holds its reads to it (X10), and
        the bounds on the keys and the body of A3 and A7's replacements."""
        check_query(request, frozenset())
        bounds = {name: {'maxItems': MAX_ITEMS, 'maxBodyBytes': MAX_BODY} for name in ('A3', 'A7')}
        limits = [
            {'operation': name, 'timeLimitSeconds': seconds, **bounds.get(name, {})}
            for name, seconds in sorted(TIME_LIMITS.items())
        ]
        return tagged(request, {'limits': limits})


async def served_contract(request: Request) -> Response:
    """P5: the contract the service answers by, tagged and cached as the other routes; a query is refused."""
    check_query(request, frozenset())
    return tagged(request, contract.document())
