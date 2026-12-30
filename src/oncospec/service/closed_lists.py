"""The closed lists of values a release declares (A16, rule X7): its concept statuses and its semantic types, one route
each, as the builder read them, whole and in the release's order. A list the release does not declare is absent from
the answer. The semantic types the release writes and its list lacks are named apart from the list.
"""

from typing import TYPE_CHECKING
from typing import Final

from fastapi import Request  # noqa: TC002 (FastAPI resolves a route's annotations at run time)
from fastapi.responses import Response  # noqa: TC002 (as above)

from oncospec import closed_lists
from oncospec.service.answers import TerminologyParam
from oncospec.service.answers import VersionParam
from oncospec.service.answers import check_query
from oncospec.service.answers import read_headers
from oncospec.service.answers import tagged
from oncospec.service.hierarchy import resolved
from oncospec.service.reads import within
from oncospec.service.terminology import license_of

if TYPE_CHECKING:
    from oncospec.service.reads import Store


class ClosedLists:
    """The closed lists' routes over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def get_concept_statuses(self, request: Request, t: TerminologyParam, v: VersionParam) -> Response:
        """A16: the concept statuses the release of the state `t@v` lists."""
        return await self._answer(request, t, v, 'concept-statuses', {'conceptStatuses': 'conceptStatuses'})

    async def get_semantic_types(self, request: Request, t: TerminologyParam, v: VersionParam) -> Response:
        """A16: the semantic types the release of the state `t@v` lists, and those it writes that its list lacks."""
        members = {'semanticTypes': 'semanticTypes', 'unlisted': 'semanticTypesUnlisted'}
        return await self._answer(request, t, v, 'semantic-types', members)

    async def _answer(self, request: Request, t: str, v: str, route: str, members: dict[str, str]) -> Response:
        """The answer whose `members` are the state's lists of the names given, each where the release has it."""
        check_query(request, frozenset())
        async with within(self.reads, 'A16') as read:
            state, answer = await resolved(read, t, v)
            lists = await closed_lists.closed_lists(read.connection, state)
        held = {member: lists[name] for member, name in members.items() if name in lists}
        body = {'state': answer, 'license': license_of(answer), **held}
        return tagged(request, body, read_headers(request, v, f'/terminology/{t}@{state.version}/{route}'))
