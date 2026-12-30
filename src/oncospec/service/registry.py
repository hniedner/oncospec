"""The registry routes (B2): a data element of the caDSR export that is current, and its versions there (D37).

No address names an export, so every answer names the one it was read from, is cached as a `current` read and has no
`Content-Location`. A value is text as the export writes it; what the export lacks is absent.
"""

import re
from typing import Annotated
from typing import Final
from typing import Literal
from typing import cast

from fastapi import Path
from fastapi import Query
from fastapi import Request
from fastapi.responses import Response  # noqa: TC002 (FastAPI resolves a route's annotations at run time)

from oncospec import store
from oncospec.contract import max_length
from oncospec.contract import pattern
from oncospec.queries import document_of
from oncospec.service.answers import CURRENT_CACHE
from oncospec.service.answers import check_query
from oncospec.service.answers import tagged
from oncospec.service.problems import ProblemError
from oncospec.service.reads import Read
from oncospec.service.reads import Store
from oncospec.service.reads import readable
from oncospec.service.reads import state_answer
from oncospec.service.reads import within

REGISTRY: Final = 'cadsr'

ItemParam = Annotated[str, Path(alias='id', pattern=pattern('itemId'), max_length=max_length('itemId'))]
ItemVersionParam = Annotated[str, Path(alias='v', pattern=pattern('itemVersion'), max_length=max_length('itemVersion'))]
ITEM: Final = re.compile(f'{pattern("itemId").strip("^$")}@{pattern("itemVersion").strip("^$")}')
RELEASE: Final = re.compile(pattern('release'))

type Shape = dict[str, str | tuple[str | None, Shape]]
"""An answer's fields: each the export's tag, or the tag of an element (or list of them) with its own fields; with None
for the tag, fields that the export writes beside the others."""

CONTEXT: Final[Shape] = {'name': 'ContextName', 'version': 'ContextVersion'}
REFERENCE: Final[Shape] = {'id': 'PublicId', 'version': 'Version', 'longName': 'LongName'}
_VERSION: Final[Shape] = {
    'version': 'VERSION',
    'longName': 'LONGNAME',
    'workflowStatus': 'WORKFLOWSTATUS',
    'registrationStatus': 'REGISTRATIONSTATUS',
}
_SUMMARY: Final[Shape] = {
    'id': 'PUBLICID',
    **_VERSION,
    'preferredName': 'PREFERREDNAME',
    'definition': 'PREFERREDDEFINITION',
    'context': (None, {'name': 'CONTEXTNAME', 'version': 'CONTEXTVERSION'}),
    'dataElementConcept': ('DATAELEMENTCONCEPT', REFERENCE),
    'valueDomain': ('VALUEDOMAIN', REFERENCE),
}
_COMPONENT: Final[Shape] = {
    **REFERENCE,
    'preferredName': 'PreferredName',
    'definition': 'PreferredDefinition',
    'workflowStatus': 'WorkflowStatus',
    'context': (None, {'name': 'ContextName'}),
    'displayOrder': 'DisplayOrder',
}
_FULL: Final[Shape] = {
    **_SUMMARY,
    'registrationAuthorityId': 'RAI',
    'origin': 'ORIGIN',
    'referenceDocuments': (
        'REFERENCEDOCUMENTSLIST',
        {
            'name': 'Name',
            'type': 'DocumentType',
            'text': 'DocumentText',
            'language': 'Language',
            'displayOrder': 'DisplayOrder',
            'url': 'URL',
        },
    ),
    'classifications': (
        'CLASSIFICATIONSLIST',
        {
            'scheme': ('ClassificationScheme', {'id': 'PublicId', 'version': 'Version'}),
            'item': (
                None,
                {
                    'id': 'CsiPublicId',
                    'version': 'CsiVersion',
                    'name': 'ClassificationSchemeItemName',
                    'type': 'ClassificationSchemeItemType',
                },
            ),
        },
    ),
    'alternateNames': (
        'ALTERNATENAMELIST',
        {'name': 'AlternateName', 'type': 'AlternateNameType', 'language': 'Language', 'context': (None, CONTEXT)},
    ),
    'derivation': (
        'DATAELEMENTDERIVATION',
        {
            'type': 'DerivationType',
            'typeDescription': 'DerivationTypeDescription',
            'methods': 'Methods',
            'rule': 'Rule',
            'concatenationCharacter': 'ConcatenationCharacter',
            'components': ('ComponentDataElementList', _COMPONENT),
        },
    ),
}
_VIEWS: Final = {'summary': _SUMMARY, 'full': _FULL}

_ELEMENT: Final = """select e.document, c.document->>'LongName', d.document->>'LongName'
    from "{schema}".data_elements e
    left join "{schema}".data_element_concepts c on c.public_id = e.document->'DATAELEMENTCONCEPT'->>'PublicId'
        and c.version = e.document->'DATAELEMENTCONCEPT'->>'Version'
    left join "{schema}".value_domains d on d.public_id = e.document->'VALUEDOMAIN'->>'PublicId'
        and d.version = e.document->'VALUEDOMAIN'->>'Version'
    where e.public_id = $1 and e.version = $2"""
_VERSIONS: Final = 'select document from "{schema}".data_elements where public_id = $1'

# Neither the export nor the page it is downloaded from states a licence (D37).
_LOOKED_AT: Final = 'https://cadsr.nci.nih.gov/ftp/caDSR_Downloads/CDE/XML/'
_LOOKED_ON: Final = '2026-12-29'


def registry_license(state: dict[str, str]) -> dict[str, object]:
    return {
        'stated': False,
        'attribution': f'caDSR public export of {state["version"]}, National Cancer Institute',
        'lookedAt': _LOOKED_AT,
        'lookedOn': _LOOKED_ON,
    }


def shaped(held: object, shape: Shape) -> object:
    """The export's element, or each of a list of them, with `shape`'s fields; those it lacks are left out."""
    if isinstance(held, list):
        return [shaped(each, shape) for each in cast('list[object]', held)]
    element = cast('dict[str, object]', held)
    fields = {name: _field(element, source) for name, source in shape.items()}
    return {name: value for name, value in fields.items() if value}


def _field(element: dict[str, object], source: str | tuple[str | None, Shape]) -> object:
    if isinstance(source, str):
        return element.get(source)
    tag, shape = source
    return shaped(element if tag is None else element.get(tag, {}), shape)


def _order(version: str) -> tuple[int, int]:
    """A version's place among an item's: by the number before the dot, then the number after it (none is 0)."""
    before, _, after = version.partition('.')
    return int(before), int(after or 0)


class Registry:
    """The registry routes over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def get_data_element(
        self,
        request: Request,
        public_id: ItemParam,
        version: ItemVersionParam,
        view: Annotated[Literal['summary', 'full'], Query()] = 'summary',
    ) -> Response:
        """B2: the data element `public_id@version` of the current export in the view asked for."""
        check_query(request, frozenset({'view'}))
        async with within(self.reads, 'B2') as read:
            state = await current_export(read)
            query = _ELEMENT.format(schema=state.schema)
            row = await read.connection.fetchrow(query, public_id, version)
        answer = state_answer(state)
        if row is None:
            raise unknown_item('data element', f'{public_id}@{version}', answer)
        stored, *names = cast('tuple[str, str | None, str | None]', tuple(row))
        element = cast('dict[str, object]', document_of(stored))
        for tag, name in zip(('DATAELEMENTCONCEPT', 'VALUEDOMAIN'), names, strict=True):
            if name is not None:
                cast('dict[str, object]', element[tag])['LongName'] = name
        return _answered(request, answer, {'dataElement': shaped(element, _VIEWS[view])})

    async def list_data_element_versions(self, request: Request, public_id: ItemParam) -> Response:
        """B2: the versions of the data element `public_id` that the current export holds, in ascending order."""
        check_query(request, frozenset())
        async with within(self.reads, 'B2') as read:
            state = await current_export(read)
            rows = await read.connection.fetch(_VERSIONS.format(schema=state.schema), public_id)
        answer = state_answer(state)
        if not rows:
            raise unknown_item('data element', public_id, answer)
        elements = [cast('dict[str, str]', document_of(cast('str', row[0]))) for row in rows]
        elements.sort(key=lambda element: _order(element['VERSION']))
        return _answered(request, answer, {'id': public_id, 'versions': shaped(elements, _VERSION)})


async def current_export(read: Read) -> store.State:
    """The export that is current, which the answer names; a problem when there is none, or one in another layout."""
    state = await store.resolve(read.connection, REGISTRY, 'current', kind='registry')
    if state is None:
        raise ProblemError('unknown-state', f'no export of {REGISTRY} is current')
    read.state = state_answer(readable(state, REGISTRY, state.version))
    return state


def unknown_item(kind: str, item: str, state: dict[str, str]) -> ProblemError:
    return ProblemError('unknown-registry-item', f'{REGISTRY}@{state["version"]} holds no {kind} {item}', state)


def check_walk(listed: str, begun: tuple[str, str], asked: str, state: dict[str, str]) -> None:
    """A problem unless a cursor of the list `listed` was `begun`, by its item and export, where it is `asked` for."""
    item, export = begun
    if item != asked:
        raise ProblemError('invalid-request', f'the cursor continues the {listed} of {item}, not of {asked}', state)
    if export != state['version']:
        detail = f'the cursor continues {REGISTRY}@{export}, not {REGISTRY}@{state["version"]}'
        raise ProblemError('invalid-request', detail, state)


def _answered(request: Request, state: dict[str, str], resource: dict[str, object]) -> Response:
    body = {'state': state, 'license': registry_license(state), **resource}
    return tagged(request, body, {'Cache-Control': CURRENT_CACHE})
