"""The closed lists of the current caDSR export (B7, D37): the contexts, workflow statuses, registration statuses and
classification schemes its data elements carry, spelled as the export spells them, each with how many carry it. caDSR's
official lists are not in the export, and every answer says so.
"""

import asyncio
from decimal import Decimal
import re
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

from fastapi import Request  # noqa: TC002 (FastAPI resolves a route's annotations at run time)
from fastapi.responses import Response  # noqa: TC002 (as above)

from oncospec import store
from oncospec.contract import pattern
from oncospec.service.answers import CURRENT_CACHE
from oncospec.service.answers import check_query
from oncospec.service.answers import tagged
from oncospec.service.problems import ProblemError
from oncospec.service.reads import RETRY_AFTER
from oncospec.service.reads import state_answer
from oncospec.service.reads import within
from oncospec.service.registry import current_export
from oncospec.service.registry import registry_license

if TYPE_CHECKING:
    from asyncpg import Record

    from oncospec.service.reads import Read
    from oncospec.service.reads import Store

type _Counted = dict[str, object]  # a list and its `without`, as the answer holds them

_NOTE: Final = (
    'The values the data elements of this export carry, as it spells them. '
    "This is not caDSR's official list, which the export does not hold."
)
_VERSION: Final = re.compile(pattern('itemVersion'))
_LAST: Final = Decimal('Infinity')

# Each query gives a row for each value and one more, without any, for the data elements that carry none.
_STATUS: Final = """select document->>'{tag}' as value, count(*) as count from "{{schema}}".data_elements group by 1"""
_CONTEXTS: Final = """select document->>'CONTEXTNAME' as name, document->>'CONTEXTVERSION' as version, count(*) as count
    from "{schema}".data_elements group by 1, 2"""
_SCHEMES: Final = """with carried as (
        select scheme, count(*) as count
        from "{schema}".data_elements left join lateral (
            select distinct item->'ClassificationScheme' as scheme
            from jsonb_array_elements(document->'CLASSIFICATIONSLIST') item where item ? 'ClassificationScheme'
        ) named on true
        group by 1
    )
    select s.public_id as id, s.version, s.document->>'PreferredName' as name,
        s.document->>'ContextName' as context_name, s.document->>'ContextVersion' as context_version, c.count
    from carried c left join "{schema}".classification_schemes s
        on s.public_id = c.scheme->>'PublicId' and s.version = c.scheme->>'Version'"""
_QUERIES: Final = {
    'contexts': _CONTEXTS,
    'workflowStatuses': _STATUS.format(tag='WORKFLOWSTATUS'),
    'registrationStatuses': _STATUS.format(tag='REGISTRATIONSTATUS'),
    'classificationSchemes': _SCHEMES,
}


def _place(entry: dict[str, object]) -> tuple[object, ...]:
    """Where an entry stands: by its value or name in code point order, then its id as a number, then its version as the
    decimal number it is and by its text. What has no name, or no version that is a number, comes last."""
    name = entry.get('value', entry.get('name'))
    version = cast('str', entry.get('version', ''))
    number = Decimal(version) if _VERSION.fullmatch(version) else _LAST
    return (name is None, name or '', int(cast('str', entry.get('id', '0'))), number, version)


def _entry(row: Record) -> dict[str, object]:
    """The value a row holds, with the members the export gives it; empty for the row of those that carry none."""
    held = {name: value for name, value in cast('dict[str, object]', dict(row)).items() if value is not None}
    del held['count']
    context = {name: held.pop(f'context_{name}') for name in ('name', 'version') if f'context_{name}' in held}
    return held | ({'context': context} if context else {})


async def _digest(read: Read, state: store.State, known: str | None = None) -> str:
    """The SHA-256 of the manifest of the content loaded as `state`; the problem `store-unavailable` where that is no
    longer loaded, or is not `known`: a store can be made anew while it is read."""
    for entry in await store.loaded(read.connection):
        if entry.state == state and known in {None, entry.manifest_sha256}:
            return entry.manifest_sha256
    detail = 'the export was replaced while it was read; try again'
    raise ProblemError('store-unavailable', detail, state_answer(state), {'Retry-After': RETRY_AFTER})


class RegistryLists:
    """The registry's lists over the reader's store. Each list of an export is counted once, by the first request for
    it, and kept: counting reads every data element, which no small request may ask for again and again (D26), and a
    loaded state never changes. It is known by its manifest's SHA-256: a store made anew can give another content the
    same names."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads
        self._kept: Final[dict[tuple[str, str], _Counted]] = {}
        self._counting: Final = {name: asyncio.Lock() for name in _QUERIES}

    async def list_contexts(self, request: Request) -> Response:
        """B7: the contexts the data elements of the current export stand in."""
        return await self._answer(request, 'contexts')

    async def list_workflow_statuses(self, request: Request) -> Response:
        """B7: the workflow statuses of the data elements of the current export."""
        return await self._answer(request, 'workflowStatuses')

    async def list_registration_statuses(self, request: Request) -> Response:
        """B7: the registration statuses of the data elements of the current export."""
        return await self._answer(request, 'registrationStatuses')

    async def list_classification_schemes(self, request: Request) -> Response:
        """B7: the classification schemes the data elements of the current export are classified in."""
        return await self._answer(request, 'classificationSchemes')

    async def _answer(self, request: Request, name: str) -> Response:
        check_query(request, frozenset())
        async with within(self.reads, 'B7') as read:
            state = await current_export(read)
            counted = await self._counted(read, state, name)
        answer = state_answer(state)
        body = {'state': answer, 'license': registry_license(answer), 'note': _NOTE, **counted}
        return tagged(request, body, {'Cache-Control': CURRENT_CACHE})

    async def _counted(self, read: Read, state: store.State, name: str) -> _Counted:
        digest = await _digest(read, state)
        async with self._counting[name]:  # requests that come together wait for one count of their list
            if (digest, name) not in self._kept:
                rows = await read.connection.fetch(_QUERIES[name].format(schema=state.schema))
                _ = await _digest(read, state, digest)  # else another content was counted
                found = [(_entry(row), cast('int', row['count'])) for row in rows]
                entries = [{**entry, 'count': count} for entry, count in found if entry]
                without = sum(count for entry, count in found if not entry)
                self._kept[digest, name] = {name: sorted(entries, key=_place), 'without': without}
            return self._kept[digest, name]
