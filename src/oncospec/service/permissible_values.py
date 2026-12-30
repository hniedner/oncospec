"""The permissible values of a value domain (B4): a page of them in the export's order, each with its meaning and the
concepts of the meaning, and every reference to NCIt checked against one named release (D3, D37).

The release is the one the request names, else the one its cursor continues, else the one that is current; where none
is, the values come unchecked and the answer says so. An address names no export, so the answer is kept as a `current`
read is, and its `Content-Location` names only the release that was chosen.
"""

from dataclasses import dataclass
import re
from typing import TYPE_CHECKING
from typing import Annotated
from typing import Final
from typing import cast

from fastapi import Query
from fastapi import Request
from fastapi.responses import Response  # noqa: TC002 (FastAPI resolves a route's annotations at run time)

from oncospec import cadsr
from oncospec import history
from oncospec import store
from oncospec.contract import max_length
from oncospec.contract import pattern
from oncospec.queries import document_of
from oncospec.service.answers import CURRENT_CACHE
from oncospec.service.answers import CursorParam
from oncospec.service.answers import check_query
from oncospec.service.answers import tagged
from oncospec.service.batch import documents
from oncospec.service.hierarchy import NOT_ISSUED
from oncospec.service.hierarchy import cursor_parts
from oncospec.service.hierarchy import cursor_text
from oncospec.service.hierarchy import item_summary
from oncospec.service.history import history_license
from oncospec.service.history import merges
from oncospec.service.problems import ProblemError
from oncospec.service.reads import readable
from oncospec.service.reads import state_answer
from oncospec.service.reads import within
from oncospec.service.registry import REGISTRY
from oncospec.service.registry import ItemParam
from oncospec.service.registry import ItemVersionParam
from oncospec.service.registry import current_export
from oncospec.service.registry import registry_license
from oncospec.service.registry import shaped
from oncospec.service.registry import unknown_item
from oncospec.service.terminology import TERMINOLOGY
from oncospec.service.terminology import license_of

if TYPE_CHECKING:
    from collections.abc import Iterable

    from asyncpg.pool import PoolConnectionProxy

    from oncospec.service.reads import Store

PAGE: Final = 100
_LIST: Final = 'permissible-values'
_NCIT: Final = 'ncit'
_NOTE: Final = (
    'An active code can have a rewritten definition, or its concept can have been split, since the reference was made; '
    'this check does not see that.'
)
_LAST: Final = 2**63 - 1  # the largest position PostgreSQL's bigint holds
_RELEASE: Final = re.compile(pattern('release'))
_ITEM: Final = re.compile(f'{pattern("itemId").strip("^$")}@{pattern("itemVersion").strip("^$")}')

_ReleaseParam = Annotated[str | None, Query(pattern=pattern('release'), max_length=max_length('release'))]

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
class _Release:
    """The NCIt release the references are checked against, with the licence of what is shown from it, and what it holds
    of a page's codes: each one's `check`."""

    answer: dict[str, str]
    license: dict[str, str]
    checks: dict[str, dict[str, object]]


@dataclass(frozen=True)
class _Place:
    """Where a cursor continues: after the value at `position`, checked against `release` (None: unchecked)."""

    release: str | None
    position: int


def _continued(cursor: str, item: str, state: store.State, answer: dict[str, str]) -> _Place:
    """The place a cursor of this domain and export names; a problem saying why where it is another's."""
    match cursor_parts(cursor):
        case [str(name), str(export), str(of), str() | None as release, int(position)] if (
            name == _LIST
            and type(position) is int  # `true` is an int too
            and 0 < position <= _LAST
            and _RELEASE.fullmatch(f'{REGISTRY}@{export}')
            and _ITEM.fullmatch(of)
            and (release is None or _RELEASE.fullmatch(release))
        ):
            if of != item:
                detail = f'the cursor continues the values of {of}, not of {item}'
            elif export != state.version:
                detail = f'the cursor continues {REGISTRY}@{export}, not {REGISTRY}@{state.version}'
            else:
                return _Place(release, position)
        case _:
            detail = NOT_ISSUED
    raise ProblemError('invalid-request', detail, answer)


async def _release(
    connection: PoolConnectionProxy, asked: str | None, place: _Place | None, answer: dict[str, str]
) -> store.State | None:
    """The release to check against; None where none was named and none is current, or the walk began so."""
    named = asked or (f'{_NCIT}@current' if place is None else place.release)
    if named is None:
        return None
    source, _, version = named.partition('@')
    state = await store.resolve(connection, source, version, kind=TERMINOLOGY)
    if state is None and asked is None:
        if place is None:
            return None
        raise ProblemError('invalid-request', f'the cursor continues {named}, which is no longer loaded', answer)
    state = readable(state, source, version)
    if place is not None and place.release != (found := f'{state.source}@{state.version}'):
        detail = f'the cursor continues {place.release or "a walk that is not checked"}, not {found}'
        raise ProblemError('invalid-request', detail, answer)
    return state


async def _checked(connection: PoolConnectionProxy, release: store.State, codes: Iterable[str]) -> _Release:
    """What `release` says of `codes`: active, retired with what replaced it, or absent."""
    held, date = await documents(connection, release, sorted(codes))
    summaries = {code: item_summary(code, document) for code, document in held.items()}
    retired = [code for code, summary in summaries.items() if not summary['active']]
    replaced: dict[str, dict[str, object]] = {}
    if retired:
        try:
            found = await history.replacements(connection, release, retired)
            replaced = {code: {'replacements': merges(found[code])} for code in retired}
        except history.NoHistoryFileError:
            pass  # the release was built without the file that names them, so the answer has no `replacements`
    checks: dict[str, dict[str, object]] = {code: {'status': 'active'} for code in held}
    checks |= {code: {'status': 'retired', **replaced.get(code, {})} for code in retired}
    answer = state_answer(release, date)
    return _Release(answer, (history_license if replaced else license_of)(answer), checks)


def _references(meaning: dict[str, object]) -> list[dict[str, object]]:
    """The concepts of a meaning as the builder read them."""
    read = cast('dict[str, list[dict[str, object]]]', meaning.get('parsed_by_builder', {}))
    return read.get('concepts', [])


def _is_reference(concept: dict[str, object]) -> bool:
    return cadsr.is_ncit(cast('str', concept['code']), cast('str | None', concept.get('origin')))


def _concept(concept: dict[str, object], release: _Release | None) -> dict[str, object]:
    code = cast('str', concept['code'])
    fields = {
        'system': concept.get('origin', 'unknown'),
        'code': code,
        'role': 'value meaning',
        'order': concept.get('display_order'),
        'limits': concept.get('limits'),
        'check': release.checks.get(code, {'status': 'absent'}) if release and _is_reference(concept) else None,
    }
    return {name: value for name, value in fields.items() if value}


def _value(value: dict[str, object], meaning: dict[str, object], release: _Release | None) -> dict[str, object]:
    fields = cast(
        'dict[str, object]', shaped(value, {'value': 'VALIDVALUE', 'beginDate': 'PVBEGINDATE', 'endDate': 'PVENDDATE'})
    )
    shape = {'id': 'VMPUBLICID', 'version': 'VMVERSION', 'name': 'VALUEMEANING', 'description': 'MEANINGDESCRIPTION'}
    read = cast('dict[str, object]', meaning.get('parsed_by_builder', {}))
    concepts = [_concept(concept, release) for concept in _references(meaning)]
    # Lists of unequal length are not paired (D4), so what the export wrote of the origins stands here, or nowhere.
    origins = meaning.get('MEANINGCONCEPTORIGIN') if read.get('limits') else None
    besides = {'limits': read.get('limits'), 'origins': origins, 'concepts': concepts}
    held = cast('dict[str, object]', shaped(meaning, {**shape}))
    return {**fields, 'meaning': held | {name: each for name, each in besides.items() if each}}


class PermissibleValues:
    """The route over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def list_values(
        self,
        request: Request,
        public_id: ItemParam,
        version: ItemVersionParam,
        terminology: _ReleaseParam = None,
        cursor: CursorParam = None,
    ) -> Response:
        """B4: a page of the values of `public_id@version` in the current export."""
        check_query(request, frozenset({'terminology', 'cursor'}))
        if terminology is not None and terminology.startswith(f'{REGISTRY}@'):
            raise ProblemError('invalid-request', f'{REGISTRY} is a registry, no terminology to check against')
        item = f'{public_id}@{version}'
        async with within(self.reads, 'B4') as read:
            state = await current_export(read)
            answer = state_answer(state)
            place = None if cursor is None else _continued(cursor, item, state, answer)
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
            codes = {
                cast('str', concept['code'])
                for _, meaning in values
                for concept in _references(meaning)
                if _is_reference(concept)
            }
            checked = None if release is None else await _checked(read.connection, release, codes)
        named = None if release is None else f'{release.source}@{release.version}'
        following = None if len(page) <= PAGE else cursor_text([_LIST, state.version, item, named, page[PAGE - 1][0]])
        path = f'/registry/value-domains/{item}/{_LIST}'
        body = {
            'state': answer,
            'license': registry_license(answer),
            'valueDomain': {'id': public_id, 'version': version} | ({} if name is None else {'longName': name}),
            **_against(checked, begun=place is not None),
            'total': total,
            'values': [_value(value, meaning, checked) for value, meaning in values],
            'next': None if following is None else _named(path, named, following),
            'nextCursor': following,
        }
        location = {} if named in {None, terminology} else {'Content-Location': _named(path, named, cursor)}
        return tagged(request, body, {'Cache-Control': CURRENT_CACHE, **location})


def _against(release: _Release | None, *, begun: bool) -> dict[str, object]:
    if release is None:
        return {'notChecked': f'no NCIt release {"was current when this walk began" if begun else "is current"}'}
    return {'checkedAgainst': {**release.answer, 'license': release.license, 'note': _NOTE}}


def _named(path: str, release: str | None, cursor: str | None) -> str:
    """The route's path with the release and the cursor, those there are."""
    query = '&'.join(f'{name}={value}' for name, value in (('terminology', release), ('cursor', cursor)) if value)
    return f'{path}?{query}'
