"""The value set routes (A9): a value set of the release, and a page of its direct members, paged by cursor (X4) as
A4's lists are and answered as they are (`hierarchy.list_answer`).

A value set is a concept that is the target of at least one `A8` (Concept_In_Subset) association, or that holds `P372`
(Publish_Value_Set) `Yes`; any other code is `unknown-value-set`. Its members are the codes whose `A8` association
targets it, by code number, each item as A4's (A2's summary with `active`).

A cursor is bound to the value set and the release read: the JSON array ['members', terminology, version, value set,
the last code served], each part checked by form, the code's number bounded by PostgreSQL's integer, before any part
is echoed.
"""

import re
from typing import TYPE_CHECKING
from typing import Annotated
from typing import Final
from typing import cast

from fastapi import Path
from fastapi import Request
from fastapi.responses import Response  # noqa: TC002 (FastAPI resolves a route's annotations at run time)

from oncospec import queries
from oncospec import value_sets
from oncospec.contract import max_length
from oncospec.contract import pattern
from oncospec.service.answers import CURRENT_CACHE
from oncospec.service.answers import PINNED_CACHE
from oncospec.service.answers import CursorParam
from oncospec.service.answers import TerminologyParam
from oncospec.service.answers import VersionParam
from oncospec.service.answers import check_query
from oncospec.service.answers import tagged
from oncospec.service.hierarchy import PAGE
from oncospec.service.hierarchy import Listed
from oncospec.service.hierarchy import cursor_parts
from oncospec.service.hierarchy import cursor_text
from oncospec.service.hierarchy import item_summary
from oncospec.service.hierarchy import list_answer
from oncospec.service.hierarchy import resolved
from oncospec.service.problems import ProblemError
from oncospec.service.reads import within
from oncospec.service.terminology import license_of

if TYPE_CHECKING:
    from oncospec import store
    from oncospec.service.reads import Store

ValueSetParam = Annotated[str, Path(pattern=pattern('valueSet'), max_length=max_length('valueSet'))]

_NAME: Final = 'members'
_PUBLISH: Final = 'P372'
_TEXT_FORMS: Final = (
    re.compile(pattern('terminology')),
    re.compile(pattern('version')),
    re.compile(pattern('valueSet')),
    re.compile(pattern('valueSet')),
)
_CURSOR_PARTS: Final = 5
_NOT_ISSUED: Final = 'the cursor is not one this service issued'


def _texts(cursor: str) -> list[str] | None:
    """A members cursor's terminology, version, value set and last code, if it has the form this service issues."""
    parts = cursor_parts(cursor) or []
    if len(parts) != _CURSOR_PARTS or parts[0] != _NAME:
        return None
    texts = parts[1:]
    if not all(isinstance(part, str) and form.fullmatch(part) for part, form in zip(texts, _TEXT_FORMS, strict=True)):
        return None
    return cast('list[str]', texts)


def _after(cursor: str, code: str, state: store.State, answer: dict[str, str]) -> str:
    """The last member served before, from a cursor of this value set and release; else the problem saying why."""
    texts = _texts(cursor)
    if texts is None:
        raise ProblemError('invalid-request', _NOT_ISSUED, answer)
    terminology, version, of, last = texts
    if of != code:
        detail = f'the cursor continues the members of {of}, not of {code}'
    elif (terminology, version) != (state.source, state.version):
        detail = f'the cursor continues {terminology}@{version}, not {state.source}@{state.version}'
    else:
        return last
    raise ProblemError('invalid-request', detail, answer)


def _unknown(state: store.State, code: str, answer: dict[str, str]) -> ProblemError:
    return ProblemError('unknown-value-set', f'{state.source}@{state.version} holds no value set {code}', answer)


class ValueSets:
    """The value set routes over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def get_value_set(
        self,
        request: Request,
        t: TerminologyParam,
        v: VersionParam,
        id: ValueSetParam,  # noqa: A002 - the contract's name
    ) -> Response:
        """A9: the value set `id` of the state `t@v`: its concept, the number of its direct members, its `P372`."""
        check_query(request, frozenset())
        async with within(self.reads, 'A9') as read:
            state, answer = await resolved(read, t, v)
            found = await value_sets.value_set(read.connection, state, id)
        if found is None:
            raise _unknown(state, id, answer)
        document, count = found
        entries = cast('list[dict[str, str]]', document['annotations'])
        publish = [entry['value'] for entry in entries if entry['code'] == _PUBLISH]
        body = {
            'state': answer,
            'license': license_of(answer),
            'concept': item_summary(id, document),
            'members': count,
            **({'publish': publish[0]} if publish else {}),
        }
        headers: dict[str, str] = {}
        if v == 'current':
            headers['Content-Location'] = f'/terminology/{t}@{state.version}/value-sets/{id}'
        headers['Cache-Control'] = CURRENT_CACHE if v == 'current' else PINNED_CACHE
        return tagged(request, body, headers)

    async def get_members(
        self,
        request: Request,
        t: TerminologyParam,
        v: VersionParam,
        id: ValueSetParam,  # noqa: A002 - the contract's name
        cursor: CursorParam = None,
    ) -> Response:
        """A9: a page of the direct members of the value set `id` of the state `t@v`."""
        check_query(request, frozenset({'cursor'}))
        async with within(self.reads, 'A9') as read:
            state, answer = await resolved(read, t, v)
            after = None if cursor is None else _after(cursor, id, state, answer)
            try:
                page = await value_sets.members(read.connection, state, id, after=after, limit=PAGE)
            except queries.UnlistedKeyError as error:
                raise ProblemError('invalid-request', _NOT_ISSUED, answer) from error
        if page is None:
            raise _unknown(state, id, answer)
        if after is not None and not page.members:
            raise ProblemError('invalid-request', _NOT_ISSUED, answer)
        items = [item_summary(member.code, member.document) for member in page.members]
        following = None if page.after is None else cursor_text([_NAME, state.source, state.version, id, page.after])
        listed = Listed(t, v, id, _NAME, {}, resource='value-sets', key='id')
        return list_answer(request, listed, (state, answer), (items, page.total), following)
