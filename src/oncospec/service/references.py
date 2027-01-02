"""The references to concepts that the items of the caDSR export hold, each to NCIt checked against one named release
(D3, D4, D36, D37). The answers of B3 and B4 read them here.

The release is the one the request names, else the one that is current; where none is, the references come unchecked
and the answer says so. An address names no export, so an answer is kept as a `current` read is, and its
`Content-Location` names only the release that was chosen.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING
from typing import Annotated
from typing import Final
from typing import cast

from fastapi import Query

from oncospec import cadsr
from oncospec import history
from oncospec import store
from oncospec.contract import max_length
from oncospec.contract import pattern
from oncospec.service.batch import documents
from oncospec.service.hierarchy import item_summary
from oncospec.service.history import history_license
from oncospec.service.history import merges
from oncospec.service.problems import ProblemError
from oncospec.service.reads import readable
from oncospec.service.reads import state_answer
from oncospec.service.registry import REGISTRY
from oncospec.service.registry import Shape
from oncospec.service.registry import shaped
from oncospec.service.terminology import TERMINOLOGY
from oncospec.service.terminology import license_of
from oncospec.stages import STAGES

if TYPE_CHECKING:
    from collections.abc import Iterable

    from asyncpg.pool import PoolConnectionProxy

_NOTE: Final = (
    'An active code can have a rewritten definition, or its concept can have been split, since the reference was made; '
    'this check does not see that.'
)

ReleaseParam = Annotated[str | None, Query(pattern=pattern('release'), max_length=max_length('release'))]

_MEANING: Final[Shape] = {
    'id': 'VMPUBLICID',
    'version': 'VMVERSION',
    'name': 'VALUEMEANING',
    'description': 'MEANINGDESCRIPTION',
}
_STRUCTURED: Final[Shape] = {
    'name': 'LONG_NAME',
    'order': 'DISPLAY_ORDER',
    'source': 'EVS_SOURCE',
    'definitionSource': 'DEFINITION_SOURCE',
    'conceptId': 'CON_ID',
}
_PRIMARY: Final = {'Yes': True, 'No': False}

type Item = dict[str, object]


@dataclass(frozen=True)
class Checked:
    """The release the references of an answer were checked against, with the licence of what is shown from it, and what
    it holds of their codes: each one's `check`."""

    answer: dict[str, str]
    license: dict[str, str]
    checks: dict[str, dict[str, object]]


def refuse_registry(asked: str | None) -> None:
    """A problem where the release asked for is a registry's export."""
    if asked is not None and asked.startswith(f'{REGISTRY}@'):
        raise ProblemError('invalid-request', f'{REGISTRY} is a registry, no terminology to check against')


async def chosen(connection: PoolConnectionProxy, asked: str | None) -> store.State | None:
    """The release to check against: the one asked for, else the one that is current; None where none is."""
    source, _, version = (asked or 'ncit@current').partition('@')
    state = await store.resolve(connection, source, version, kind=TERMINOLOGY)
    return None if state is None and asked is None else readable(state, source, version)


async def continued(
    connection: PoolConnectionProxy, asked: str | None, begun: str | None, answer: dict[str, str]
) -> store.State | None:
    """The release of a walk `begun` with it, which the request may name again; None where the walk has none."""
    if asked is None and begun is None:
        return None
    if asked is None and begun is not None:
        source, _, version = begun.partition('@')
        if await store.resolve(connection, source, version, kind=TERMINOLOGY) is None:
            raise ProblemError('invalid-request', f'the cursor continues {begun}, which is no longer loaded', answer)
    state = cast('store.State', await chosen(connection, asked or begun))
    if begun != (found := f'{state.source}@{state.version}'):
        detail = f'the cursor continues {begun or "a walk that is not checked"}, not {found}'
        raise ProblemError('invalid-request', detail, answer)
    return state


async def checked(connection: PoolConnectionProxy, release: store.State, codes: Iterable[str]) -> Checked:
    """What `release` says of `codes`: the concept's name and stage, a retired one with what replaced it, or absent."""
    held, date = await documents(connection, release, sorted(codes))
    summaries = {code: item_summary(code, document) for code, document in held.items()}
    retired = [code for code, summary in summaries.items() if summary['stage'] == STAGES[-1]]
    replaced: dict[str, dict[str, object]] = {}
    if retired:
        try:
            found = await history.replacements(connection, release, retired)
            replaced = {code: {'replacements': merges(found[code])} for code in retired}
        except history.NoHistoryFileError:
            pass  # the release was built without the file that names them, so the answer has no `replacements`
    checks: dict[str, dict[str, object]] = {
        code: {name: summary[name] for name in ('name', 'stage') if name in summary} | replaced.get(code, {})
        for code, summary in summaries.items()
    }
    answer = state_answer(release, date)
    return Checked(answer, (history_license if replaced else license_of)(answer), checks)


def against(release: Checked | None, *, begun: bool = False) -> dict[str, object]:
    """What an answer says of the release its references were checked against; `begun` in a walk that is continued."""
    if release is None:
        return {'notChecked': f'no NCIt release {"was current when this walk began" if begun else "is current"}'}
    return {'checkedAgainst': {**release.answer, 'license': release.license, 'note': _NOTE}}


def named_path(path: str, release: str | None, cursor: str | None) -> str:
    """The route's path with the release and the cursor, those there are."""
    query = '&'.join(f'{name}={value}' for name, value in (('terminology', release), ('cursor', cursor)) if value)
    return f'{path}?{query}'


def _check(code: str, origin: object, release: Checked | None) -> dict[str, object] | None:
    if release is None or not cadsr.is_ncit(code, cast('str | None', origin)):
        return None
    return release.checks.get(code, {'stage': 'absent'})


def _meant(meaning: Item) -> list[Item]:
    """The concepts of a meaning as the builder read them."""
    return cast('dict[str, list[Item]]', meaning.get('parsed_by_builder', {})).get('concepts', [])


def meaning_codes(meaning: Item) -> set[str]:
    """The codes of a meaning's references to NCIt."""
    read = ((cast('str', concept['code']), concept.get('origin')) for concept in _meant(meaning))
    return {code for code, origin in read if cadsr.is_ncit(code, cast('str | None', origin))}


def meaning_view(meaning: Item, release: Checked | None) -> dict[str, object]:
    """A value meaning with its concepts, those that refer to NCIt checked."""
    read = cast('Item', meaning.get('parsed_by_builder', {}))
    concepts = [_meant_view(concept, release) for concept in _meant(meaning)]
    # Lists of unequal length are not paired by place (D4, D52), so what the export wrote of the origins stands here.
    origins = meaning.get('MEANINGCONCEPTORIGIN') if read.get('limits') else None
    besides = {'limits': read.get('limits'), 'origins': origins, 'concepts': concepts}
    held = cast('dict[str, object]', shaped(meaning, _MEANING))
    return held | {name: each for name, each in besides.items() if each}


def _meant_view(concept: Item, release: Checked | None) -> dict[str, object]:
    code = cast('str', concept['code'])
    fields = {
        'system': concept.get('origin', 'unknown'),
        'code': code,
        'role': 'value meaning',
        'order': concept.get('display_order'),
        'limits': concept.get('limits'),
        'check': _check(code, concept.get('origin'), release),
    }
    return {name: value for name, value in fields.items() if value}


def _structured(item: Item) -> list[tuple[str, Item]]:
    """The concepts of an object class, a property or a representation, each with its code trimmed, as D4 reads it."""
    details = cast('list[Item]', item.get('ConceptDetails', []))
    return [(cast('str', concept['PREFERRED_NAME']).strip(), concept) for concept in details]


def structured_codes(item: Item) -> set[str]:
    """The codes of the item's references to NCIt, trimmed."""
    held = _structured(item)
    return {code for code, concept in held if cadsr.is_ncit(code, cast('str | None', concept.get('ORIGIN')))}


def structured_view(item: Item, role: str, release: Checked | None) -> list[dict[str, object]]:
    """The item's concepts in the export's order, each code as written, those that refer to NCIt checked."""
    return [_structured_view(code, concept, role, release) for code, concept in _structured(item)]


def _structured_view(code: str, concept: Item, role: str, release: Checked | None) -> dict[str, object]:
    fields = {
        'system': concept.get('ORIGIN', 'unknown'),
        'code': concept['PREFERRED_NAME'],
        'role': role,
        **cast('dict[str, object]', shaped(concept, _STRUCTURED)),
        'primary': _PRIMARY.get(cast('str', concept.get('PRIMARY_FLAG_IND'))),
        'limits': cadsr.limits_of(code, cast('dict[str, cadsr.Json]', concept)) or None,
        'check': _check(code, concept.get('ORIGIN'), release),
    }
    return {name: value for name, value in fields.items() if value is not None}
