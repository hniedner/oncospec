"""The data elements of the current caDSR export that use an NCIt concept (B6, D47): exactly that code, through the
references the export labels NCI Thesaurus or CTCAE (D52), 100 a page. The data elements that name the code only
without such a label are numbered, not listed.

The release the code is checked against is chosen as `references` says. It changes nothing in the list: a code the
release lacks keeps its data elements, and the answer says that the release does not hold it.
"""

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
    from oncospec.service.reads import Store

PAGE: Final = 100
PATH: Final = '/registry/data-elements'
_LIST: Final = 'concept-uses'
_NOT_BUILT: Final = ('workflowStatus', 'registrationStatus', 'primary')
"""The filters of the catalogue's form of B6 that are not built: refused by name, never passed over."""

_ConceptParam = Annotated[str, Query(pattern=pattern('code'), max_length=max_length('code'))]
_RoleParam = Annotated[Literal['object class', 'property', 'representation', 'value meaning'] | None, Query()]
_RetiredParam = Annotated[Literal['exclude'] | None, Query()]


def _continued(
    cursor: str, asked: tuple[str, str | None, bool], answer: dict[str, str]
) -> tuple[str | None, tuple[str, str]]:
    """The release a walk began with, and the data element it has come to."""
    match cursor_parts(cursor):
        case [
            str(name),
            str(export),
            str(code),
            str() | None as role,
            bool(excluded),
            str() | None as release,
            str(last),
        ] if (
            name == _LIST
            and RELEASE.fullmatch(f'{REGISTRY}@{export}')
            and (release is None or RELEASE.fullmatch(release))
            and ITEM.fullmatch(last)
        ):
            if export != answer['version']:
                detail = f'the cursor continues {REGISTRY}@{export}, not {REGISTRY}@{answer["version"]}'
                raise ProblemError('invalid-request', detail, answer)
            if (code, role, excluded) != asked:
                detail = 'the cursor continues a list of another concept or with other filters'
                raise ProblemError('invalid-request', detail, answer)
            public_id, _, version = last.partition('@')
            return release, (public_id, version)
        case _:
            raise ProblemError('invalid-request', NOT_ISSUED, answer)


class ConceptUses:
    """The route over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def list_uses(  # noqa: PLR0913 (one argument for each parameter of the route)
        self,
        request: Request,
        concept: _ConceptParam,
        *,
        terminology: ReleaseParam = None,
        role: _RoleParam = None,
        retired: _RetiredParam = None,
        cursor: CursorParam = None,
    ) -> Response:
        """B6: a page of the data elements that use `concept`."""
        if unbuilt := [name for name in _NOT_BUILT if name in request.query_params]:
            raise ProblemError(
                'invalid-request', f'{", ".join(unbuilt)} is not built; the list cannot be narrowed by it'
            )
        check_query(request, frozenset({'concept', 'terminology', 'role', 'retired', 'cursor'}))
        refuse_registry(terminology)
        excluded = retired is not None
        async with within(self.reads, 'B6') as read:
            state = await current_export(read)
            answer = state_answer(state)
            last = None
            if cursor is None:
                release = await chosen(read.connection, terminology)
            else:
                begun, last = _continued(cursor, (concept, role, excluded), answer)
                release = await continued(read.connection, terminology, begun, answer)
            page = await queries.concept_users(
                read.connection, state, concept, role=role, archived=not excluded, after=last, limit=PAGE + 1
            )
            found = None if release is None else await checked(read.connection, release, [concept])
        if not page.listed or (last is not None and not page.users):
            raise ProblemError('invalid-request', NOT_ISSUED, answer)
        shown = [
            {'id': user.data_element[0], 'version': user.data_element[1], **user.stated, 'roles': user.roles}
            for user in page.users[:PAGE]
        ]
        named = None if release is None else f'{release.source}@{release.version}'
        following = None
        if len(page.users) > PAGE:
            reached = '@'.join(page.users[PAGE - 1].data_element)
            following = cursor_text([_LIST, state.version, concept, role, excluded, named, reached])
        check = {} if found is None else {'check': found.checks.get(concept, {'stage': 'absent'})}
        body = {
            'state': answer,
            'license': registry_license(answer),
            **against(found, begun=cursor is not None),
            'concept': {'code': concept, **check},
            **({} if role is None else {'role': role}),
            'total': page.total,
            'retiredArchived': page.archived,
            'byRole': page.by_role,
            'otherwiseLabelled': page.otherwise,
            'dataElements': shown,
            'next': None if following is None else _path(named, concept, role, retired, following),
            'nextCursor': following,
        }
        headers = (
            {} if named in {None, terminology} else {'Content-Location': _path(named, concept, role, retired, cursor)}
        )
        return tagged(request, body, headers)


def _path(release: str | None, concept: str, role: str | None, retired: str | None, cursor: str | None) -> str:
    """The list's path with the release, the filters and the cursor, those there are."""
    named = (('concept', concept), ('terminology', release), ('role', role), ('retired', retired), ('cursor', cursor))
    return f'{PATH}?{urlencode({name: value for name, value in named if value}, quote_via=quote, safe="@")}'
