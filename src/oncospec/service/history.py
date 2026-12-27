"""The history route (A7): what the release's own history file records of a code, whole and unpaged.

A code is answered where the release holds a concept or a history row of it; where it holds rows alone, the concept
is the code alone, as an item of A4 is. A state built without the history file answers `history-not-published` for
every code. Edits are not in the file (the owner's choice, #48), and the answer says so.
"""

from typing import TYPE_CHECKING
from typing import Final

from fastapi import Request  # noqa: TC002 (FastAPI resolves a route's annotations at run time)
from fastapi.responses import Response  # noqa: TC002 (as above)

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
from oncospec.service.problems import ProblemError
from oncospec.service.reads import within
from oncospec.service.terminology import license_of

if TYPE_CHECKING:
    from oncospec.service.reads import Store

_NOT_INCLUDED: Final = ['modify']


def _license(answer: dict[str, str]) -> dict[str, str]:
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


class Histories:
    """The history route over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def get_history(self, request: Request, t: TerminologyParam, v: VersionParam, code: CodeParam) -> Response:
        """A7: every history row of `code` in the state `t@v`, in the file's order."""
        check_query(request, frozenset())
        async with within(self.reads, 'A7') as read:
            state, answer = await resolved(read, t, v)
            name = f'{state.source}@{state.version}'
            try:
                found = await history.history(read.connection, state, code)
            except history.NoHistoryFileError as error:
                detail = f'{name} was built without its history file, {error}'
                raise ProblemError('history-not-published', detail, answer) from error
        if found is None:
            raise ProblemError('unknown-concept', f'{name} holds no concept and no history of {code}', answer)
        body = {
            'state': answer,
            'license': _license(answer),
            'concept': item_summary(code, found.document),
            'events': [_event(event) for event in found.events],
            'notIncluded': _NOT_INCLUDED,
        }
        return tagged(
            request, body, read_headers(request, v, f'/terminology/{t}@{state.version}/concepts/{code}/history')
        )
