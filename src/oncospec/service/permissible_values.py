"""The permissible values of a value domain (B4): a page of them in the export's order, each with its meaning and the
concepts of the meaning, and every reference to NCIt checked against one named release (D3, D37).

A cursor continues its walk against the release the walk began with (`references` says how that one is chosen).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

from fastapi import Request  # noqa: TC002 (FastAPI resolves a route's annotations at run time)
from fastapi.responses import Response  # noqa: TC002 (as above)

from oncospec import store
from oncospec.queries import document_of
from oncospec.service.answers import CURRENT_CACHE
from oncospec.service.answers import CursorParam
from oncospec.service.answers import check_query
from oncospec.service.answers import tagged
from oncospec.service.hierarchy import NOT_ISSUED
from oncospec.service.hierarchy import cursor_parts
from oncospec.service.hierarchy import cursor_text
from oncospec.service.problems import ProblemError
from oncospec.service.reads import state_answer
from oncospec.service.reads import within
from oncospec.service.references import Checked
from oncospec.service.references import ReleaseParam
from oncospec.service.references import against
from oncospec.service.references import checked
from oncospec.service.references import chosen
from oncospec.service.references import meaning_codes
from oncospec.service.references import meaning_view
from oncospec.service.references import named_path
from oncospec.service.references import refuse_registry
from oncospec.service.registry import ITEM
from oncospec.service.registry import REGISTRY
from oncospec.service.registry import RELEASE
from oncospec.service.registry import ItemParam
from oncospec.service.registry import ItemVersionParam
from oncospec.service.registry import check_walk
from oncospec.service.registry import current_export
from oncospec.service.registry import registry_license
from oncospec.service.registry import shaped
from oncospec.service.registry import unknown_item
from oncospec.service.terminology import TERMINOLOGY

if TYPE_CHECKING:
    from asyncpg.pool import PoolConnectionProxy

    from oncospec.service.reads import Store

PAGE: Final = 100
_LIST: Final = 'permissible-values'
_LAST: Final = 2**63 - 1  # the largest position PostgreSQL's bigint holds

_DOMAIN: Final = """select document->>'LongName',
    (select count(*) from "{schema}".permissible_values where value_domain_id = $1 and value_domain_version = $2),
    $3::bigint is null or exists (select from "{schema}".permissible_values
        where value_domain_id = $1 and value_domain_version = $2 and position = $3)
    from "{schema}".value_domains where public_id = $1 and version = $2"""
# The domain's name, how many values it has, and whether the place a cursor names is one of them.
_VALUES: Final = """select p.position, p.document, m.document
    from "{schema}".permissible_values p
    left join "{schema}".value_meanings m on m.public_id = p.value_meaning_id and m.version = p.value_meaning_version
    where p.value_domain_id = $1 and p.value_domain_version = $2 and p.position > $3
    order by p.position limit $4"""


@dataclass(frozen=True)
class _Place:
    """Where a cursor continues: after the value at `position`, checked against `release` (None: unchecked)."""

    release: str | None
    position: int


def _continued(cursor: str, item: str, answer: dict[str, str]) -> _Place:
    """The place a cursor of this domain and export names; a problem saying why where it is another's."""
    match cursor_parts(cursor):
        case [str(name), str(export), str(of), str() | None as release, int(position)] if (
            name == _LIST
            and type(position) is int  # `true` is an int too
            and 0 < position <= _LAST
            and RELEASE.fullmatch(f'{REGISTRY}@{export}')
            and ITEM.fullmatch(of)
            and (release is None or RELEASE.fullmatch(release))
        ):
            check_walk('values', (of, export), item, answer)
            return _Place(release, position)
        case _:
            raise ProblemError('invalid-request', NOT_ISSUED, answer)


async def _loaded(connection: PoolConnectionProxy, release: str) -> bool:
    source, _, version = release.partition('@')
    return await store.resolve(connection, source, version, kind=TERMINOLOGY) is not None


async def _release(
    connection: PoolConnectionProxy, asked: str | None, place: _Place | None, answer: dict[str, str]
) -> store.State | None:
    """The release to check against: a walk's own, which the request may name again; None where the walk has none."""
    if place is None:
        return await chosen(connection, asked)
    if asked is None and place.release is None:
        return None
    if asked is None and not await _loaded(connection, cast('str', place.release)):
        raise ProblemError(
            'invalid-request', f'the cursor continues {place.release}, which is no longer loaded', answer
        )
    state = cast('store.State', await chosen(connection, asked or place.release))
    if place.release != (found := f'{state.source}@{state.version}'):
        detail = f'the cursor continues {place.release or "a walk that is not checked"}, not {found}'
        raise ProblemError('invalid-request', detail, answer)
    return state


def _value(value: dict[str, object], meaning: dict[str, object], release: Checked | None) -> dict[str, object]:
    fields = shaped(value, {'value': 'VALIDVALUE', 'beginDate': 'PVBEGINDATE', 'endDate': 'PVENDDATE'})
    return {**cast('dict[str, object]', fields), 'meaning': meaning_view(meaning, release)}


class PermissibleValues:
    """The route over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def list_values(
        self,
        request: Request,
        public_id: ItemParam,
        version: ItemVersionParam,
        terminology: ReleaseParam = None,
        cursor: CursorParam = None,
    ) -> Response:
        """B4: a page of the values of `public_id@version` in the current export."""
        check_query(request, frozenset({'terminology', 'cursor'}))
        refuse_registry(terminology)
        item = f'{public_id}@{version}'
        async with within(self.reads, 'B4') as read:
            state = await current_export(read)
            answer = state_answer(state)
            place = None if cursor is None else _continued(cursor, item, answer)
            after = None if place is None else place.position
            query = _DOMAIN.format(schema=state.schema)
            domain = await read.connection.fetchrow(query, public_id, version, after)
            if domain is None:
                raise unknown_item('value domain', item, answer)
            name, total, known = cast('tuple[str | None, int, bool]', tuple(domain))
            release = await _release(read.connection, terminology, place, answer)
            query = _VALUES.format(schema=state.schema)
            rows = await read.connection.fetch(query, public_id, version, after or 0, PAGE + 1)
            if not known or (place is not None and not rows):
                raise ProblemError('invalid-request', NOT_ISSUED, answer)
            page = [cast('tuple[int, str, str]', tuple(row)) for row in rows]
            values = [
                (cast('dict[str, object]', document_of(value)), document_of(meaning) or {})
                for _, value, meaning in page[:PAGE]
            ]
            codes = {code for _, meaning in values for code in meaning_codes(meaning)}
            found = None if release is None else await checked(read.connection, release, codes)
        named = None if release is None else f'{release.source}@{release.version}'
        following = None if len(page) <= PAGE else cursor_text([_LIST, state.version, item, named, page[PAGE - 1][0]])
        path = f'/registry/value-domains/{item}/{_LIST}'
        body = {
            'state': answer,
            'license': registry_license(answer),
            'valueDomain': {'id': public_id, 'version': version} | ({} if name is None else {'longName': name}),
            **against(found, begun=place is not None),
            'total': total,
            'values': [_value(value, meaning, found) for value, meaning in values],
            'next': None if following is None else named_path(path, named, following),
            'nextCursor': following,
        }
        location = {} if named in {None, terminology} else {'Content-Location': named_path(path, named, cursor)}
        return tagged(request, body, {'Cache-Control': CURRENT_CACHE, **location})
