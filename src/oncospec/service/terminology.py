"""The terminology routes (A1, A2): the loaded terminologies, their versions and channels, and a concept.

A concept answer names its content state (X1) and carries the licence statement (X8); a problem raised once the
request's state is resolved names that state. A2's read of the store has one time limit, past which it is 503.
"""

import asyncio
import json
from typing import Annotated
from typing import Final
from typing import Literal
from typing import cast

import asyncpg
from fastapi import Path
from fastapi import Query
from fastapi import Request
from fastapi.responses import Response  # noqa: TC002 (FastAPI resolves a route's annotations at run time)

from oncospec import store
from oncospec.service.answers import CURRENT_CACHE
from oncospec.service.answers import PINNED_CACHE
from oncospec.service.answers import check_query
from oncospec.service.answers import pattern
from oncospec.service.answers import tagged
from oncospec.service.problems import ProblemError
from oncospec.service.reads import TIME_LIMITS
from oncospec.service.reads import Store
from oncospec.service.reads import listed
from oncospec.service.reads import readable
from oncospec.service.reads import state_answer
from oncospec.service.reads import store_away
from oncospec.service.reads import unavailable

# NCIt's codes for the parts of a concept answer.
_NAME: Final = 'P108'
_STATUS: Final = 'P310'
_DEPRECATED: Final = 'owl:deprecated'
_SYNONYMS: Final = frozenset({'P90'})
_DEFINITIONS: Final = frozenset({'P97', 'P325'})

# The licence statement (D16): NCIt's release file states none; this is what EVS's terms of use page says.
_LICENSE_URL: Final = 'https://creativecommons.org/licenses/by/4.0/'
_STATED_BY: Final = 'https://evs.nci.nih.gov/ftp1/NCI_Thesaurus/ThesaurusTermsofUse.htm'
_QUERY: Final = frozenset({'view'})

_TERMINOLOGY: Final = 'terminology'  # the kind of state the terminology routes (A1, A2) read

_CONCEPT: Final = (
    'select (select document->>\'date\' from "{schema}".release),'
    ' (select document from "{schema}".concepts where code = $1)'
)


def _license(state: dict[str, str]) -> dict[str, str]:
    when = f' ({state["date"]})' if 'date' in state else ''
    return {
        'spdx': 'CC-BY-4.0',
        'url': _LICENSE_URL,
        'attribution': f'NCI Thesaurus {state["version"]}{when}, National Cancer Institute',
        'statedBy': _STATED_BY,
    }


def _concept(document: dict[str, object], view: str) -> dict[str, object]:
    """A2's concept from the stored document: the summary's projections, and in the full view every entry once."""
    entries = cast('list[dict[str, str]]', document['annotations'])
    concept: dict[str, object] = {'code': document['code']}
    names = [entry['value'] for entry in entries if entry['code'] == _NAME]
    if names:
        concept['name'] = names[0]
    statuses = [entry['value'] for entry in entries if entry['code'] == _STATUS]
    if statuses:
        concept['status'] = statuses
    if any(entry['code'] == _DEPRECATED for entry in entries):  # the builder serves only `true`
        concept['deprecated'] = True
    if view == 'full':
        concept['synonyms'] = [entry for entry in entries if entry['code'] in _SYNONYMS]
        concept['definitions'] = [entry for entry in entries if entry['code'] in _DEFINITIONS]
        concept['properties'] = [entry for entry in entries if entry['code'] not in _SYNONYMS | _DEFINITIONS]
    return concept


def _document(value: str | None) -> dict[str, object] | None:
    return None if value is None else cast('dict[str, object]', json.loads(value))


class Terminology:
    """The terminology routes over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def get_concept(
        self,
        request: Request,
        t: Annotated[str, Path(pattern=pattern('terminology'))],
        v: Annotated[str, Path(pattern=pattern('version'))],
        code: Annotated[str, Path(pattern=pattern('code'))],
        view: Annotated[Literal['summary', 'full'], Query()] = 'summary',
    ) -> Response:
        """A2: the concept `code` of the state `t@v` in the view asked for."""
        check_query(request, _QUERY)
        document, state = await self._read(t, v, code)
        headers: dict[str, str] = {}
        if v == 'current':
            query = f'?{request.url.query}' if request.url.query else ''
            headers['Content-Location'] = f'/terminology/{t}@{state["version"]}/concepts/{code}{query}'
        headers['Cache-Control'] = CURRENT_CACHE if v == 'current' else PINNED_CACHE
        body = {'state': state, 'license': _license(state), 'concept': _concept(document, view)}
        return tagged(request, body, headers)

    async def list_terminologies(self, request: Request) -> Response:
        """A1: each terminology with a loaded state, by name, with the version its `current` names, if any."""
        check_query(request, frozenset())
        terminologies: dict[str, dict[str, str]] = {}
        for entry, _date in await listed(self.reads, 'A1', _TERMINOLOGY):
            terminology = terminologies.setdefault(entry.state.source, {'terminology': entry.state.source})
            if entry.current:
                terminology['current'] = entry.state.version
        return tagged(request, {'terminologies': list(terminologies.values())}, {'Cache-Control': CURRENT_CACHE})

    async def list_versions(
        self, request: Request, t: Annotated[str, Path(pattern=pattern('terminology'))]
    ) -> Response:
        """A1: every loaded state of `t`, in load order, with its release's date where it is read and whether
        `current` names it."""
        check_query(request, frozenset())
        versions = [
            {'version': entry.state.version, **({} if date is None else {'date': date}), 'current': entry.current}
            for entry, date in await self._states_of(t)
        ]
        return tagged(request, {'terminology': t, 'versions': versions}, {'Cache-Control': CURRENT_CACHE})

    async def list_channels(
        self, request: Request, t: Annotated[str, Path(pattern=pattern('terminology'))]
    ) -> Response:
        """A1: the channels of `t` that name a state: `current`, the only one, when it names one."""
        check_query(request, frozenset())
        channels = [
            {'channel': 'current', 'version': entry.state.version}
            for entry, _date in await self._states_of(t)
            if entry.current
        ]
        return tagged(request, {'terminology': t, 'channels': channels}, {'Cache-Control': CURRENT_CACHE})

    async def _states_of(self, terminology: str) -> list[tuple[store.Loaded, str | None]]:
        states = await listed(self.reads, 'A1', _TERMINOLOGY, terminology)
        if not states:
            raise ProblemError('unknown-state', f'no content state of terminology {terminology} is loaded')
        return states

    async def _read(self, terminology: str, version: str, code: str) -> tuple[dict[str, object], dict[str, str]]:
        """The stored document of `code` and the answer's state; a problem when there is none or the store is away."""
        pool = cast('asyncpg.Pool', self.reads.pool)
        state: store.State | None = None
        try:
            async with asyncio.timeout(TIME_LIMITS['A2']), pool.acquire() as connection:
                state = readable(
                    await store.resolve(connection, terminology, version, kind=_TERMINOLOGY), terminology, version
                )
                row = cast('asyncpg.Record', await connection.fetchrow(_CONCEPT.format(schema=state.schema), code))
        except (OSError, asyncpg.PostgresError) as error:  # a TimeoutError of the limit is an OSError
            if not unavailable(error):
                raise
            raise store_away(error, TIME_LIMITS['A2'], None if state is None else state_answer(state)) from error
        date, stored = cast('tuple[str | None, str | None]', tuple(row))
        document = _document(stored)
        answer = state_answer(state, date)
        if document is None:
            raise ProblemError('unknown-concept', f'{state.source}@{state.version} holds no concept {code}', answer)
        return document, answer
