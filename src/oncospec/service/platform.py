"""The platform routes (P1, P5): the loaded states, the time limits, and the contract itself, served at
`/openapi.json` (X12) as one of its own paths, with the rules of the others."""

from typing import TYPE_CHECKING
from typing import Final

from fastapi import Request  # noqa: TC002 (FastAPI resolves a route's annotations at run time)
from fastapi.responses import Response  # noqa: TC002 (FastAPI resolves a route's annotations at run time)

from oncospec import contract
from oncospec import map_queries
from oncospec import store
from oncospec.service.answers import check_query
from oncospec.service.answers import tagged
from oncospec.service.keys import MAX_BODY
from oncospec.service.keys import MAX_ITEMS
from oncospec.service.maps import left_out_item
from oncospec.service.maps import set_item
from oncospec.service.reads import READABLE_LAYOUTS
from oncospec.service.reads import TIME_LIMITS
from oncospec.service.reads import Store
from oncospec.service.reads import within
from oncospec.service.terminology import RETENTION
from oncospec.service.terminology import TERMINOLOGY

if TYPE_CHECKING:
    from collections.abc import Callable


class Platform:
    """The platform routes over the reader's store."""

    def __init__(
        self, reads: Store, searches: dict[str, Callable[[store.Loaded], bool]], without_maps: frozenset[str]
    ) -> None:
        self.reads: Final = reads
        self._without: Final = without_maps
        self._searches: Final = searches
        """By name, each way to search, and whether it finds the concepts of a loaded state."""

    async def list_states(self, request: Request) -> Response:
        """P1: every loaded state of either kind, by source, then in load order, with its kind, its table layout, the
        SHA-256 recorded for its manifest, whether `current` names it, whether an address can name
        it, so that the same question can be asked of it again (CRh-SSIS-01), how a terminology can be searched, and the
        map sets of its release that are served, with what is left out of them (A10) and whether a set is withheld. Read
        from the catalogue, and the maps of all the readable terminology states in one statement."""
        check_query(request, frozenset())
        async with within(self.reads, 'P1') as read:
            entries = await store.loaded(read.connection)
            mapped = [
                entry.state
                for entry in entries
                if entry.state.kind == TERMINOLOGY and entry.state.layout == READABLE_LAYOUTS[TERMINOLOGY]
            ]
            stated = await map_queries.stated(read.connection, mapped)
        states = [
            {
                'kind': entry.state.kind,
                'source': entry.state.source,
                'version': entry.state.version,
                'layout': entry.state.layout,
                'manifestSha256': entry.manifest_sha256,
                'current': entry.current,
                'addressable': entry.state.kind == TERMINOLOGY,
                **self._searched(entry),
                **self._maps(entry.state, stated.get(entry.state.schema)),
            }
            for entry in entries
        ]
        return tagged(request, {'states': states, 'retention': RETENTION})

    def _maps(self, state: store.State, stated: map_queries.Stated | None) -> dict[str, object]:
        if stated is None:
            return {}
        return {
            'maps': [set_item(each, state.version) for each in stated.sets if each.id not in self._without],
            'mapsLeftOut': [left_out_item(left) for left in stated.left_out],
            'setsWithheld': bool(self._without),
        }

    def _searched(self, entry: store.Loaded) -> dict[str, list[str]]:
        if entry.state.kind != TERMINOLOGY:
            return {}
        return {'searches': [name for name, holds in self._searches.items() if holds(entry)]}

    async def list_limits(self, request: Request) -> Response:
        """P5: each built operation's time limit, by operation id, as the service holds its reads to it (X10), and
        the bounds on the number of keys or questions and on the body of A3, A7's replacements and S5."""
        check_query(request, frozenset())
        bounds = {name: {'maxItems': MAX_ITEMS, 'maxBodyBytes': MAX_BODY} for name in ('A3', 'A7', 'S5')}
        limits = [
            {'operation': name, 'timeLimitSeconds': seconds, **bounds.get(name, {})}
            for name, seconds in sorted(TIME_LIMITS.items())
        ]
        return tagged(request, {'limits': limits})


async def served_contract(request: Request) -> Response:
    """P5: the contract the service answers by, tagged and cached as the other routes; a query is refused."""
    check_query(request, frozenset())
    return tagged(request, contract.document())
