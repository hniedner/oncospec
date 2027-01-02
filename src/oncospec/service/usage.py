"""The use of an NCIt concept, and where asked of every concept below it, in the data elements of the current caDSR
export (S4, D56): the data elements, each with its first uses, and every use in one of them, both 100 a page.

Unlike the list of `concept_uses` (B6), which asks for one code, this one reads the hierarchy of an NCIt release. So
there is no answer without a release, nor for a concept that the release lacks.
"""

from dataclasses import astuple
from dataclasses import dataclass
import hashlib
import json
from typing import TYPE_CHECKING
from typing import Annotated
from typing import Final
from typing import Literal
from typing import cast
from urllib.parse import quote
from urllib.parse import urlencode

from fastapi import Query
from fastapi import Request  # (FastAPI resolves a route's annotations at run time)
from fastapi.responses import Response  # noqa: TC002 (as above)

from oncospec import usage
from oncospec.contract import max_length
from oncospec.contract import pattern
from oncospec.queries import UnlistedKeyError
from oncospec.service.answers import CursorParam
from oncospec.service.answers import check_query
from oncospec.service.answers import tagged
from oncospec.service.concept_uses import STATUSES
from oncospec.service.concept_uses import RegistrationParam
from oncospec.service.concept_uses import WorkflowParam
from oncospec.service.concept_uses import as_stored
from oncospec.service.concept_uses import check_statuses
from oncospec.service.hierarchy import NOT_ISSUED
from oncospec.service.hierarchy import cursor_parts
from oncospec.service.hierarchy import cursor_text
from oncospec.service.problems import ProblemError
from oncospec.service.reads import state_answer
from oncospec.service.reads import within
from oncospec.service.references import ReleaseParam
from oncospec.service.references import checked
from oncospec.service.references import chosen
from oncospec.service.references import continued
from oncospec.service.references import refuse_registry
from oncospec.service.registry import ITEM
from oncospec.service.registry import REGISTRY
from oncospec.service.registry import RELEASE
from oncospec.service.registry import ItemParam
from oncospec.service.registry import ItemVersionParam
from oncospec.service.registry import current_export
from oncospec.service.registry import registry_license
from oncospec.service.registry import unknown_item
from oncospec.store import ROLES

if TYPE_CHECKING:
    from oncospec import store
    from oncospec.service.reads import Read
    from oncospec.service.reads import Store
    from oncospec.service.registry_lists import RegistryLists

PATH: Final = '/semantic/usage'
PAGE: Final = 100
"""Data elements on a page of the list, and uses on a page of one data element's."""
SHOWN: Final = 10
"""The uses of a data element that its entry in the list shows; the others are counted and have a list of their own."""
_QUERY: Final = frozenset({'concept', 'terminology', 'includeDescendants', 'roles', 'cursor'})
_REPEATED: Final = frozenset({'roles'})
_QUOTED: Final = 60
"""How much of a role that does not exist its refusal repeats."""

_ConceptParam = Annotated[str, Query(pattern=pattern('code'), max_length=max_length('code'))]
_DescendantsParam = Annotated[Literal['true', 'false'], Query(alias='includeDescendants')]
_RolesParam = Annotated[list[str] | None, Query()]


@dataclass(frozen=True)
class _Asked:
    """What a list is asked for: its path, the concept, whether those below it count, and the filters, each in the order
    the links carry them."""

    path: str
    concept: str
    descendants: bool
    roles: tuple[str, ...]
    workflow: tuple[str, ...] = ()
    registration: tuple[str, ...] = ()

    def uses(self) -> usage.Asked:
        """What the store is asked for."""
        roles = frozenset(self.roles) or usage.ALL_ROLES
        statuses = as_stored(self.workflow), as_stored(self.registration)
        return usage.Asked(self.concept, self.descendants, roles, *statuses)

    def said(self) -> dict[str, object]:
        """What was asked for, as the answer repeats it: of the filters those there are."""
        named = {
            'roles': list(self.roles),
            'workflowStatus': list(self.workflow),
            'registrationStatus': list(self.registration),
        }
        return {'includeDescendants': self.descendants, **{name: value for name, value in named.items() if value}}

    def at(self, release: str, cursor: str | None = None) -> str:
        """The list's path with the release, the filters and the cursor, those there are."""
        named = {
            'concept': self.concept,
            'terminology': release,
            **self.said(),
            'includeDescendants': 'true' if self.descendants else None,
            'cursor': cursor,
        }
        query = urlencode({name: value for name, value in named.items() if value}, True, quote_via=quote, safe='@')
        return f'{self.path}?{query}'

    def bound(self) -> str:
        """What binds a cursor to this list, short however many statuses are asked for."""
        return hashlib.sha256(json.dumps(astuple(self)).encode()).hexdigest()[:16]


def _roles(given: list[str] | None) -> tuple[str, ...]:
    """The roles asked for, in `ROLES` order; a problem that names one that does not exist or is given twice."""
    roles = given or []
    if (unknown := next((role for role in roles if role not in ROLES), None)) is not None:
        detail = f'roles: {unknown[:_QUOTED]!a} is no role a concept is used in; the roles are {", ".join(ROLES)}'
        raise ProblemError('invalid-request', detail)
    if repeated := next((role for role in ROLES if roles.count(role) > 1), None):
        raise ProblemError('invalid-request', f'roles: {repeated} is given more than once')
    return tuple(role for role in ROLES if role in roles)


@dataclass(frozen=True)
class _Begun:
    """What both answers begin with: the export, the release whose hierarchy is read, by name too, and the last entry of
    the page before, None for the first page."""

    state: store.State
    release: store.State
    last: str | int | None

    @property
    def named(self) -> str:
        return f'{self.release.source}@{self.release.version}'

    def cursor(self, asked: _Asked, last: str | int | None) -> str | None:
        """The cursor of the page after the entry `last`; None after the last page."""
        return None if last is None else cursor_text([self.state.version, asked.bound(), self.named, last])


def _continued(cursor: str, asked: _Asked, answer: dict[str, str]) -> tuple[str, str | int]:
    """The release a walk began with, and the entry it has come to."""
    match cursor_parts(cursor):
        case [str(export), str(bound), str(release), (str() | int()) as last] if (
            RELEASE.fullmatch(f'{REGISTRY}@{export}') and RELEASE.fullmatch(release) and not isinstance(last, bool)
        ):
            if export != answer['version']:
                detail = f'the cursor continues {REGISTRY}@{export}, not {REGISTRY}@{answer["version"]}'
                raise ProblemError('invalid-request', detail, answer)
            if bound != asked.bound():
                detail = 'the cursor continues another list, or this one of another concept or with other filters'
                raise ProblemError('invalid-request', detail, answer)
            return release, last
        case _:
            raise ProblemError('invalid-request', NOT_ISSUED, answer)


async def _begin(read: Read, asked: _Asked, terminology: str | None, cursor: str | None) -> _Begun:
    state = await current_export(read)
    if cursor is None:
        release = await chosen(read.connection, terminology or 'ncit@current')
        return _Begun(state, cast('store.State', release), None)
    answer = state_answer(state)
    begun, last = _continued(cursor, asked, answer)
    release = await continued(read.connection, terminology, begun, answer)
    return _Begun(state, cast('store.State', release), last)


async def _head(read: Read, asked: _Asked, begun: _Begun) -> dict[str, object]:
    """What both answers say before their list; a problem where the release does not hold the concept."""
    found = await checked(read.connection, begun.release, [asked.concept])
    if asked.concept not in found.checks:
        raise ProblemError('unknown-concept', f'{begun.named} holds no concept {asked.concept}', found.answer)
    answer = state_answer(begun.state)
    return {
        'state': answer,
        'license': registry_license(answer),
        'hierarchyOf': {**found.answer, 'license': found.license},
        'concept': {'code': asked.concept, 'check': found.checks[asked.concept]},
        **asked.said(),
    }


def _element(entry: usage.UsageEntry) -> dict[str, object]:
    return {
        **_item(entry.data_element),
        **entry.stated,
        **({'valueDomain': _item(entry.domain)} if entry.domain else {}),
    }


def _item(key: tuple[str, str]) -> dict[str, str]:
    return {'id': key[0], 'version': key[1]}


async def _named(
    read: Read, asked: _Asked, begun: _Begun, entries: list[usage.UsageEntry]
) -> list[list[dict[str, object]]]:
    """The uses of each entry as an answer shows them, with the names that the release gives their concepts."""
    codes = {use.code for entry in entries for use in entry.uses}
    names = await usage.preferred_names(read.connection, begun.release, codes)
    return [
        [
            {
                'concept': {'code': use.code, **({'name': names[use.code]} if use.code in names else {})},
                'match': 'exact' if use.code == asked.concept else 'narrower',
                'role': use.role,
                'item': _item(use.item),
                **({} if use.value is None else {'value': use.value}),
            }
            for use in entry.uses
        ]
        for entry in entries
    ]


def _answered(
    request: Request, asked: _Asked, begun: _Begun, body: dict[str, object], following: str | None
) -> Response:
    """The answer with its links: the next page, and the release where the request did not name it."""
    ends = {'next': None if following is None else asked.at(begun.named, following), 'nextCursor': following}
    asked_for = request.query_params.get('terminology')
    headers = (
        {}
        if begun.named == asked_for
        else {'Content-Location': asked.at(begun.named, request.query_params.get('cursor'))}
    )
    return tagged(request, {**body, **ends}, headers)


class Usage:
    """The two routes over the reader's store."""

    def __init__(self, reads: Store, lists: RegistryLists) -> None:
        self.reads: Final = reads
        self._lists: Final = lists

    async def list_usage(  # noqa: PLR0913 (one argument for each parameter of the route)
        self,
        request: Request,
        concept: _ConceptParam,
        *,
        terminology: ReleaseParam = None,
        descendants: _DescendantsParam = 'false',
        roles: _RolesParam = None,
        workflow: WorkflowParam = None,
        registration: RegistrationParam = None,
        cursor: CursorParam = None,
    ) -> Response:
        """S4: a page of the data elements that use `concept` or, where asked, one below it."""
        check_query(request, _QUERY | STATUSES.keys(), _REPEATED | STATUSES.keys())
        refuse_registry(terminology)
        narrowed = (tuple(sorted(workflow or ())), tuple(sorted(registration or ())))
        asked = _Asked(PATH, concept, descendants == 'true', _roles(roles), *narrowed)
        async with within(self.reads, 'S4') as read:
            begun = await _begin(read, asked, terminology, cursor)
            answer = state_answer(begun.state)
            await check_statuses(self._lists, read, begun.state, dict(zip(STATUSES, narrowed, strict=True)), answer)
            head = await _head(read, asked, begun)
            last = begun.last
            if last is not None and not (isinstance(last, str) and ITEM.fullmatch(last)):
                raise ProblemError('invalid-request', NOT_ISSUED, answer)
            after = None if last is None else cast('tuple[str, str]', tuple(last.split('@')))
            states = (begun.release, begun.state)
            try:
                page = await usage.usage(read.connection, *states, asked.uses(), after=after, limit=PAGE, most=SHOWN)
            except UnlistedKeyError as error:
                raise ProblemError('invalid-request', NOT_ISSUED, answer) from error
            uses = await _named(read, asked, begun, page.entries)
        if after is not None and not page.entries:
            raise ProblemError('invalid-request', NOT_ISSUED, answer)
        whole = [
            _Asked(f'{PATH}/{"@".join(entry.data_element)}', concept, asked.descendants, asked.roles)
            for entry in page.entries
        ]
        shown = [
            {
                **_element(entry),
                'usesTotal': entry.total,
                'uses': held,
                'allUses': each.at(begun.named) if entry.total > len(held) else None,
            }
            for entry, held, each in zip(page.entries, uses, whole, strict=True)
        ]
        following = begun.cursor(asked, None if page.after is None else '@'.join(page.after))
        body = {**head, 'total': page.total, 'dataElements': shown}
        return _answered(request, asked, begun, body, following)

    async def list_element_uses(  # noqa: PLR0913 (one argument for each parameter of the route)
        self,
        request: Request,
        public_id: ItemParam,
        version: ItemVersionParam,
        concept: _ConceptParam,
        *,
        terminology: ReleaseParam = None,
        descendants: _DescendantsParam = 'false',
        roles: _RolesParam = None,
        cursor: CursorParam = None,
    ) -> Response:
        """S4: a page of the uses of `concept` or, where asked, of one below it in one data element."""
        check_query(request, _QUERY, _REPEATED)
        refuse_registry(terminology)
        asked = _Asked(f'{PATH}/{public_id}@{version}', concept, descendants == 'true', _roles(roles))
        async with within(self.reads, 'S4') as read:
            begun = await _begin(read, asked, terminology, cursor)
            answer = state_answer(begun.state)
            head = await _head(read, asked, begun)
            last = begun.last
            if last is not None and not (isinstance(last, int) and 0 < last < 2**31):
                raise ProblemError('invalid-request', NOT_ISSUED, answer)
            states, element = (begun.release, begun.state), (public_id, version)
            try:
                entry = await usage.element_uses(
                    read.connection, *states, asked.uses(), element, after=last or 0, limit=PAGE
                )
            except UnlistedKeyError as error:
                raise ProblemError('invalid-request', NOT_ISSUED, answer) from error
            if entry is None:
                raise unknown_item('data element', f'{public_id}@{version}', answer)
            [uses] = await _named(read, asked, begun, [entry])
        reached = (last or 0) + len(uses)
        following = begun.cursor(asked, reached if reached < entry.total else None)
        body = {**head, 'dataElement': _element(entry), 'total': entry.total, 'uses': uses}
        return _answered(request, asked, begun, body, following)
