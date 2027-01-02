"""The data elements of the current caDSR export that use an NCIt concept (B6, D47): exactly that code, through the
references the export labels NCI Thesaurus or CTCAE (D52), 100 a page. The data elements that name the code only
without such a label are numbered, not listed.

The release the code is checked against is chosen as `references` says. It changes nothing in the list: a code the
release lacks keeps its data elements, and the answer says that the release does not hold it.

The status filters take the values of the export's own lists (B7). One that is not there is refused, so that a misspelt
status never gives a list that looks narrowed (D55).
"""

from dataclasses import astuple
from dataclasses import dataclass
import hashlib
import json
from typing import TYPE_CHECKING
from typing import Annotated
from typing import Final
from typing import Literal
from urllib.parse import quote
from urllib.parse import urlencode

from fastapi import Query
from fastapi import Request  # (FastAPI resolves a route's annotations at run time)
from fastapi.responses import Response  # noqa: TC002 (as above)

from oncospec import queries
from oncospec.contract import max_length
from oncospec.contract import pattern
from oncospec.service.answers import CursorParam
from oncospec.service.answers import check_query
from oncospec.service.answers import tagged
from oncospec.service.hierarchy import NOT_ISSUED
from oncospec.service.hierarchy import cursor_parts
from oncospec.service.hierarchy import cursor_text
from oncospec.service.problems import ProblemError
from oncospec.service.reads import state_answer
from oncospec.service.reads import within
from oncospec.service.references import ReleaseParam
from oncospec.service.references import against
from oncospec.service.references import checked
from oncospec.service.references import chosen
from oncospec.service.references import continued
from oncospec.service.references import refuse_registry
from oncospec.service.registry import ITEM
from oncospec.service.registry import REGISTRY
from oncospec.service.registry import RELEASE
from oncospec.service.registry import current_export
from oncospec.service.registry import registry_license

if TYPE_CHECKING:
    from oncospec import store
    from oncospec.service.reads import Read
    from oncospec.service.reads import Store
    from oncospec.service.registry_lists import RegistryLists

PAGE: Final = 100
STATUSES: Final = {'workflowStatus': 'workflowStatuses', 'registrationStatus': 'registrationStatuses'}
"""The status filters, each with the list (B7) that has its values."""
_LISTS: Final = {
    'workflowStatus': '/registry/workflow-statuses',
    'registrationStatus': '/registry/registration-statuses',
}
_QUERY: Final = frozenset({'concept', 'terminology', 'role', 'primary', 'cursor', *STATUSES})
PATH: Final = '/registry/data-elements'
_LIST: Final = 'concept-uses'
NONE: Final = 'none'
"""The value of a status filter that keeps the data elements to which the export gives no such status."""
MOST_STATUSES: Final = 50
"""The most values of one status filter; every export so far uses fewer than 20."""
_UNMARKED: Final = 'value meaning'
"""The one role in which the export does not mark a concept as primary or not."""
_NO_MARK: Final = f'primary: the export does not mark the concepts of a {_UNMARKED} as primary or not'

_ConceptParam = Annotated[str, Query(pattern=pattern('code'), max_length=max_length('code'))]
_RoleParam = Annotated[Literal['object class', 'property', 'representation', 'value meaning'] | None, Query()]
WorkflowParam = Annotated[list[str] | None, Query(alias='workflowStatus', max_length=MOST_STATUSES)]
RegistrationParam = Annotated[list[str] | None, Query(alias='registrationStatus', max_length=MOST_STATUSES)]
_PrimaryParam = Annotated[Literal['true'] | None, Query()]


@dataclass(frozen=True)
class _Asked:
    """What a list is asked for: the concept, and the filters as the address names them, each status list sorted."""

    concept: str
    role: str | None
    workflow: tuple[str, ...]
    registration: tuple[str, ...]
    primary: bool

    def kept(self) -> queries.UseFilters:
        """The filters as the store takes them."""
        return queries.UseFilters(self.role, as_stored(self.workflow), as_stored(self.registration), self.primary)

    def said(self) -> dict[str, object]:
        """The filters as the answer repeats them: those there are."""
        named = {
            'role': self.role,
            'workflowStatus': list(self.workflow),
            'registrationStatus': list(self.registration),
            'primary': self.primary,
        }
        return {name: value for name, value in named.items() if value}

    def path(self, release: str | None, cursor: str | None) -> str:
        """The list's path with the release, the filters and the cursor, those there are."""
        named = {
            'concept': self.concept,
            'terminology': release,
            **self.said(),
            **({'primary': 'true'} if self.primary else {}),
            'cursor': cursor,
        }
        query = urlencode({name: value for name, value in named.items() if value}, True, quote_via=quote, safe='@')
        return f'{PATH}?{query}'

    def bound(self) -> str:
        """What binds a cursor to this list, short however many statuses are asked for."""
        return hashlib.sha256(json.dumps(astuple(self)).encode()).hexdigest()[:16]


def _continued(cursor: str, asked: _Asked, answer: dict[str, str]) -> tuple[str | None, tuple[str, str]]:
    """The release a walk began with, and the data element it has come to."""
    match cursor_parts(cursor):
        case [str(name), str(export), str(bound), str() | None as release, str(last)] if (
            name == _LIST
            and RELEASE.fullmatch(f'{REGISTRY}@{export}')
            and (release is None or RELEASE.fullmatch(release))
            and ITEM.fullmatch(last)
        ):
            if export != answer['version']:
                detail = f'the cursor continues {REGISTRY}@{export}, not {REGISTRY}@{answer["version"]}'
                raise ProblemError('invalid-request', detail, answer)
            if bound != asked.bound():
                detail = 'the cursor continues a list of another concept or with other filters'
                raise ProblemError('invalid-request', detail, answer)
            public_id, _, version = last.partition('@')
            return release, (public_id, version)
        case _:
            raise ProblemError('invalid-request', NOT_ISSUED, answer)


async def check_statuses(
    lists: RegistryLists, read: Read, state: store.State, asked: dict[str, tuple[str, ...]], answer: dict[str, str]
) -> None:
    """A problem that names the filter where a value is not in the export's own list, or is given twice."""
    for name, values in asked.items():
        if not values:
            continue
        if len(set(values)) != len(values):
            raise ProblemError('invalid-request', f'{name}: a value is given more than once', answer)
        if not set(values) <= {NONE} | await lists.values(read, state, STATUSES[name]):
            detail = f'{name}: a value is not in the list of this export, {_LISTS[name]}, nor {NONE}'
            raise ProblemError('invalid-request', detail, answer)


def as_stored(values: tuple[str, ...]) -> tuple[str | None, ...]:
    """The values of a status filter as the store takes them."""
    return tuple(None if value == NONE else value for value in values)


class ConceptUses:
    """The route over the reader's store."""

    def __init__(self, reads: Store, lists: RegistryLists) -> None:
        self.reads: Final = reads
        self._lists: Final = lists

    async def list_uses(  # noqa: PLR0913 (one argument for each parameter of the route)
        self,
        request: Request,
        concept: _ConceptParam,
        *,
        terminology: ReleaseParam = None,
        role: _RoleParam = None,
        workflow: WorkflowParam = None,
        registration: RegistrationParam = None,
        primary: _PrimaryParam = None,
        cursor: CursorParam = None,
    ) -> Response:
        """B6: a page of the data elements that use `concept`."""
        check_query(request, _QUERY, frozenset(STATUSES))
        refuse_registry(terminology)
        narrowed = (tuple(sorted(workflow or ())), tuple(sorted(registration or ())))
        asked = _Asked(concept, role, *narrowed, primary is not None)
        if asked.primary and role == _UNMARKED:
            raise ProblemError('invalid-request', _NO_MARK)
        async with within(self.reads, 'B6') as read:
            state = await current_export(read)
            answer = state_answer(state)
            statuses = {'workflowStatus': asked.workflow, 'registrationStatus': asked.registration}
            await check_statuses(self._lists, read, state, statuses, answer)
            last = None
            if cursor is None:
                release = await chosen(read.connection, terminology)
            else:
                begun, last = _continued(cursor, asked, answer)
                release = await continued(read.connection, terminology, begun, answer)
            page = await queries.concept_users(
                read.connection, state, concept, asked.kept(), after=last, limit=PAGE + 1
            )
            found = None if release is None else await checked(read.connection, release, [concept])
        if not page.listed or (last is not None and not page.users):
            raise ProblemError('invalid-request', NOT_ISSUED, answer)
        shown = [
            {
                'id': user.data_element[0],
                'version': user.data_element[1],
                **user.stated,
                'roles': user.roles,
                'primaryRoles': user.primary_roles,
            }
            for user in page.users[:PAGE]
        ]
        named = None if release is None else f'{release.source}@{release.version}'
        reached = '@'.join(page.users[PAGE - 1].data_element) if len(page.users) > PAGE else None
        following = None if reached is None else cursor_text([_LIST, state.version, asked.bound(), named, reached])
        check = {} if found is None else {'check': found.checks.get(concept, {'stage': 'absent'})}
        by_workflow = {NONE if value is None else value: count for value, count in page.by_workflow.items()}
        body = {
            'state': answer,
            'license': registry_license(answer),
            **against(found, begun=cursor is not None),
            'concept': {'code': concept, **check},
            **asked.said(),
            'total': page.total,
            'byRole': page.by_role,
            'byWorkflowStatus': [{'value': value, 'count': by_workflow[value]} for value in sorted(by_workflow)],
            'otherwiseLabelled': page.otherwise,
            'dataElements': shown,
            'next': None if following is None else asked.path(named, following),
            'nextCursor': following,
        }
        headers = {} if named in {None, terminology} else {'Content-Location': asked.path(named, cursor)}
        return tagged(request, body, headers)
