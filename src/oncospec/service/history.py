"""The history routes (A7): what the release's own history file records of a code, whole and unpaged, and what it
says each of many codes was merged into, by the rules of every batch (`keys`).

A code is answered where the release holds a concept or a history row of it; where it holds rows alone, the concept
is the code alone, as an item of A4 is, and a batch's result has no `active`. A state built without the history file
answers `history-not-published` for every code. Edits are not in the file (the owner's choice, #48), and the history
says so.
"""

from typing import TYPE_CHECKING
from typing import Final
from typing import cast

from fastapi import Request  # noqa: TC002 (FastAPI resolves a route's annotations at run time)
from fastapi.responses import JSONResponse
from fastapi.responses import Response

from oncospec import history
from oncospec import ncit_history
from oncospec.service.answers import CodeParam
from oncospec.service.answers import TerminologyParam
from oncospec.service.answers import VersionParam
from oncospec.service.answers import check_query
from oncospec.service.answers import read_headers
from oncospec.service.answers import tagged
from oncospec.service.hierarchy import item_summary
from oncospec.service.hierarchy import resolved
from oncospec.service.keys import code_keys
from oncospec.service.keys import posted_keys
from oncospec.service.keys import unfound
from oncospec.service.problems import ProblemError
from oncospec.service.reads import within
from oncospec.service.terminology import license_of

if TYPE_CHECKING:
    from oncospec import store
    from oncospec.service.reads import Store

REPLACEMENTS: Final = '/terminology/{t}@{v}/concepts:replacements'
_NOT_INCLUDED: Final = ['modify']


def history_license(answer: dict[str, str]) -> dict[str, str]:
    """The release's licence statement, its attribution naming the history file too (the owner's answer, #48), as EVS
    names it: the builder checks the member of that name, not what the operator called the zip."""
    statement = license_of(answer)
    file = ncit_history.file_name(answer['version'])
    return {**statement, 'attribution': f'{statement["attribution"]}; history from {file}'}


def _event(event: history.Event) -> dict[str, object]:
    row: dict[str, object] = {'action': event.action, 'date': event.date}
    if event.reference is not None:
        row['reference'] = item_summary(event.reference, event.document)
    if event.text is not None:
        row['referenceText'] = event.text
    return row


def _not_published(state: store.State, answer: dict[str, str], error: history.NoHistoryFileError) -> ProblemError:
    detail = f'{state.source}@{state.version} was built without its history file, {error}'
    return ProblemError('history-not-published', detail, answer)


def _replaced(key: str, found: dict[str, history.History]) -> dict[str, object]:
    """The key's result: its merges into another code, and `stage` where the release holds a concept of it."""
    if key not in found:
        return unfound(key)
    document = found[key].document
    stage = {} if document is None else {'stage': item_summary(key, document)['stage']}
    return {'key': key, 'outcome': 'found', **stage, 'replacements': merges(found[key])}


def merges(found: history.History) -> list[dict[str, object]]:
    """What a code of `history.replacements` was merged into, as items of A4 with the action and its date."""
    return _merged(found.events)


def _merged(events: list[history.Event]) -> list[dict[str, object]]:
    return [
        {**item_summary(cast('str', event.reference), event.document), 'action': event.action, 'date': event.date}
        for event in events
    ]


class Histories:
    """The history routes over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def get_history(self, request: Request, t: TerminologyParam, v: VersionParam, code: CodeParam) -> Response:
        """A7: every history row of `code` in the state `t@v`, in the file's order."""
        check_query(request, frozenset())
        async with within(self.reads, 'A7') as read:
            state, answer = await resolved(read, t, v)
            try:
                found = await history.history(read.connection, state, code)
            except history.NoHistoryFileError as error:
                raise _not_published(state, answer, error) from error
        if found is None:
            detail = f'{state.source}@{state.version} holds no concept and no history of {code}'
            raise ProblemError('unknown-concept', detail, answer)
        body = {
            'state': answer,
            'license': history_license(answer),
            'concept': item_summary(code, found.document),
            'events': [_event(event) for event in found.events],
            'predecessors': _merged(found.predecessors),
            'notIncluded': _NOT_INCLUDED,
        }
        return tagged(
            request, body, read_headers(request, v, f'/terminology/{t}@{state.version}/concepts/{code}/history')
        )

    async def get_replacements(self, request: Request, t: TerminologyParam, v: VersionParam) -> Response:
        """A7: one result for each key of the body's `codes`, at its position, from the state `t@v`."""
        keys = await posted_keys(request)
        check_query(request, frozenset())
        async with within(self.reads, 'A7') as read:
            state, answer = await resolved(read, t, v)
            try:
                found = await history.replacements(read.connection, state, code_keys(keys))
            except history.NoHistoryFileError as error:
                raise _not_published(state, answer, error) from error
        body = {'state': answer, 'license': history_license(answer), 'results': [_replaced(key, found) for key in keys]}
        return JSONResponse(body, headers={'Cache-Control': 'no-store'})
