"""The parts of a data element, each with every field the export gives it, and where each is used (B3, D37): value
domains, data element concepts, object classes, properties and value meanings of the caDSR export that is current.

A part names another item by public id and version; one that has no route of its own (a conceptual domain, a
representation) stands whole inside the part that names it. The concepts a part holds are checked as `references` says.
"""

from dataclasses import dataclass
import re
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

from fastapi import Request  # noqa: TC002 (FastAPI resolves a route's annotations at run time)
from fastapi.responses import Response  # noqa: TC002 (as above)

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
from oncospec.service.references import Item
from oncospec.service.references import ReleaseParam
from oncospec.service.references import against
from oncospec.service.references import checked
from oncospec.service.references import chosen
from oncospec.service.references import meaning_codes
from oncospec.service.references import meaning_view
from oncospec.service.references import named_path
from oncospec.service.references import refuse_registry
from oncospec.service.references import structured_codes
from oncospec.service.references import structured_view
from oncospec.service.registry import CONTEXT
from oncospec.service.registry import ITEM
from oncospec.service.registry import REFERENCE
from oncospec.service.registry import REGISTRY
from oncospec.service.registry import RELEASE
from oncospec.service.registry import ItemParam
from oncospec.service.registry import ItemVersionParam
from oncospec.service.registry import Shape
from oncospec.service.registry import check_walk
from oncospec.service.registry import current_export
from oncospec.service.registry import registry_license
from oncospec.service.registry import shaped
from oncospec.service.registry import unknown_item

if TYPE_CHECKING:
    from oncospec.service.reads import Store

PAGE: Final = 100
_LIST: Final = 'used-by'

_NAMED: Final[Shape] = {**REFERENCE, 'preferredName': 'PreferredName', 'context': (None, CONTEXT)}
_DESCRIBED: Final[Shape] = {
    **_NAMED,
    'definition': 'PreferredDefinition',
    'workflowStatus': 'WorkflowStatus',
    'origin': 'Origin',
    'conceptualDomain': ('ConceptualDomain', _NAMED),
}
_VALUE_DOMAIN: Final[Shape] = {
    **_DESCRIBED,
    'type': 'ValueDomainType',
    'datatype': 'Datatype',
    'unitOfMeasure': 'UnitOfMeasure',
    'displayFormat': 'DisplayFormat',
    'minimumLength': 'MinimumLength',
    'maximumLength': 'MaximumLength',
    'decimalPlace': 'DecimalPlace',
    'minimumValue': 'MinimumValue',
    'maximumValue': 'MaximumValue',
    'referenceTerminology': 'ReferenceTerminology',
    'referenceTerminologyDataValueSource': 'ReferenceTerminologyDataValueSource',
    'representation': ('Representation', _NAMED),
}


@dataclass(frozen=True)
class _User:
    """The items that use a part: their table, how one names the part (the SQL of the public id and of the version),
    and an entry's fields besides id and version, each with its tag."""

    table: str
    found: str
    fields: dict[str, str]


_USER: Final = {'longName': 'LongName', 'workflowStatus': 'WorkflowStatus'}


def _by_element(tag: str) -> _User:
    names = {'longName': 'LONGNAME', 'workflowStatus': 'WORKFLOWSTATUS', 'registrationStatus': 'REGISTRATIONSTATUS'}
    return _User('data_elements', _naming('data_elements', tag), names)


def _by_concept(tag: str) -> _User:
    return _User('data_element_concepts', _naming('data_element_concepts', tag), _USER)


def _naming(table: str, tag: str) -> str:
    return (
        f'select public_id, version from "{{schema}}".{table} '  # noqa: S608
        f"where document->'{tag}'->>'PublicId' = $1 and document->'{tag}'->>'Version' = $2"
    )


_BY_DOMAIN: Final = _User(
    'value_domains',
    """select distinct value_domain_id public_id, value_domain_version "version" from "{schema}".permissible_values
        where value_meaning_id = $1 and value_meaning_version = $2""",
    _USER,
)


@dataclass(frozen=True)
class Part:
    """One kind of part: its name, its key in an answer, its table, the tag of its name, its fields, the items it
    embeds or names (each tag with its table), its users, and the role of the structured concepts it holds."""

    name: str
    key: str
    table: str
    title: tuple[str, str]
    shape: Shape
    joined: dict[str, str]
    user: _User
    role: str | None = None


PARTS: Final = {
    'value-domains': Part(
        'value domain',
        'valueDomain',
        'value_domains',
        ('longName', 'LongName'),
        _VALUE_DOMAIN,
        {'ConceptualDomain': 'conceptual_domains', 'Representation': 'representations'},
        _by_element('VALUEDOMAIN'),
        'representation',
    ),
    'data-element-concepts': Part(
        'data element concept',
        'dataElementConcept',
        'data_element_concepts',
        ('longName', 'LongName'),
        {**_DESCRIBED, 'objectClass': ('ObjectClass', REFERENCE), 'property': ('Property', REFERENCE)},
        {'ConceptualDomain': 'conceptual_domains', 'ObjectClass': 'object_classes', 'Property': 'properties'},
        _by_element('DATAELEMENTCONCEPT'),
    ),
    'object-classes': Part(
        'object class',
        'objectClass',
        'object_classes',
        ('longName', 'LongName'),
        _NAMED,
        {},
        _by_concept('ObjectClass'),
        'object class',
    ),
    'properties': Part(
        'property',
        'property',
        'properties',
        ('longName', 'LongName'),
        _NAMED,
        {},
        _by_concept('Property'),
        'property',
    ),
    'value-meanings': Part(
        'value meaning', 'valueMeaning', 'value_meanings', ('name', 'VALUEMEANING'), {}, {}, _BY_DOMAIN, 'value meaning'
    ),
}


def _item_query(part: Part) -> str:
    """The item, how many permissible values it has (of a value domain), and the items it embeds or names."""
    columns, joins = '', ''
    for tag, table in part.joined.items():
        columns += f', {table}.document'
        joins += f"""
            left join "{{schema}}".{table} on {table}.public_id = i.document->'{tag}'->>'PublicId'
                and {table}.version = i.document->'{tag}'->>'Version'"""
    return f"""select i.document, (select count(*) from "{{schema}}".permissible_values
            where value_domain_id = $1 and value_domain_version = $2){columns}
        from "{{schema}}".{part.table} i{joins}
        where i.public_id = $1 and i.version = $2"""  # noqa: S608 (the names are this module's)


# A place in a list of users: by the public id as a number, then by the version's two numbers; the version's text sets
# apart two that are the same number (`1` and `1.0`).
_PLACE: Final = """({0}::bigint, split_part({1}, '.', 1)::int,
    coalesce(nullif(split_part({1}, '.', 2), ''), '0')::int, {1})"""
_ORDER: Final = _PLACE.format('public_id', 'version')


def _head_query(part: Part) -> str:
    """The item's name, how many items use it, and whether the one a cursor names is among them."""
    return f"""with users as ({part.user.found})
        select i.document->>'{part.title[1]}', (select count(*) from users),
            $3::text is null or exists (select from users where public_id = $3 and version = $4)
        from "{{schema}}".{part.table} i where i.public_id = $1 and i.version = $2"""  # noqa: S608 (as above)


def _users_query(part: Part) -> str:
    """A page of users after the place given, their fields read for the page alone."""
    fields = ''.join(f", u.document->>'{tag}'" for tag in part.user.fields.values())
    return f"""select p.public_id, p.version{fields}
        from (select public_id, version from ({part.user.found}) users
            where $3::text is null or {_ORDER} > {_PLACE.format('$3', '$4')}
            order by {_ORDER} limit $5) p
        join "{{schema}}".{part.user.table} u using (public_id, version)
        order by {_ORDER}"""  # noqa: S608 (as above)


def _holder(part: Part, item: Item) -> Item:
    """What holds the structured concepts of `item`: a value domain's representation, else the item itself."""
    return cast('Item', item.get('Representation', {})) if part.role == 'representation' else item


def _codes(part: Part, item: Item) -> set[str]:
    return meaning_codes(item) if part.key == 'valueMeaning' else structured_codes(_holder(part, item))


def _view(part: Part, item: Item, release: Checked | None) -> dict[str, object]:
    """The item with the fields of its part, its concepts among them."""
    if part.key == 'valueMeaning':
        return meaning_view(item, release)
    held = cast('dict[str, object]', shaped(item, part.shape))
    if part.role is not None and (concepts := structured_view(_holder(part, item), part.role, release)):
        holder = held['representation'] if part.role == 'representation' else held
        cast('dict[str, object]', holder)['concepts'] = concepts
    return held


_USED: Final = re.compile(f'({"|".join(PARTS)})/{ITEM.pattern}')


def _continued(cursor: str, item: str, answer: dict[str, str]) -> str:
    """The user a cursor of this item (`<kind>/<id>@<version>`) and export names."""
    match cursor_parts(cursor):
        case [str(name), str(export), str(of), str(user)] if (
            name == _LIST and RELEASE.fullmatch(f'{REGISTRY}@{export}') and _USED.fullmatch(of) and ITEM.fullmatch(user)
        ):
            check_walk('uses', (of, export), item, answer)
            return user
        case _:
            raise ProblemError('invalid-request', NOT_ISSUED, answer)


class RegistryParts:
    """The two routes of one kind of part, `path` in the address, over the reader's store."""

    def __init__(self, reads: Store, path: str) -> None:
        self.reads: Final = reads
        self.path: Final = path
        self.part: Final = PARTS[path]
        self.item_query: Final = _item_query(self.part)
        self.head_query: Final = _head_query(self.part)
        self.users_query: Final = _users_query(self.part)

    async def get_item(
        self, request: Request, public_id: ItemParam, version: ItemVersionParam, terminology: ReleaseParam = None
    ) -> Response:
        """B3: the item `public_id@version` of the current export, its references to NCIt checked."""
        part = self.part
        check_query(request, frozenset() if part.role is None else frozenset({'terminology'}))
        refuse_registry(terminology)
        async with within(self.reads, 'B3') as read:
            state = await current_export(read)
            answer = state_answer(state)
            row = await read.connection.fetchrow(self.item_query.format(schema=state.schema), public_id, version)
            if row is None:
                raise unknown_item(part.name, f'{public_id}@{version}', answer)
            stored, values, *joined = cast('tuple[str, int, *tuple[str | None, ...]]', tuple(row))
            item = cast('Item', document_of(stored))
            for tag, document in zip(part.joined, joined, strict=True):
                if document is not None:
                    item[tag] = document_of(document)
            release = None if part.role is None else await chosen(read.connection, terminology)
            found = None if release is None else await checked(read.connection, release, _codes(part, item))
        view = _view(part, item, found) | ({'valueCount': values} if part.key == 'valueDomain' else {})
        said = {} if part.role is None else against(found)
        body = {'state': answer, 'license': registry_license(answer), **said, part.key: view}
        headers = {'Cache-Control': CURRENT_CACHE}
        if release is not None and (named := f'{release.source}@{release.version}') != terminology:
            path = f'/registry/{self.path}/{public_id}@{version}'
            headers['Content-Location'] = named_path(path, named, None)
        return tagged(request, body, headers)

    async def list_uses(
        self, request: Request, public_id: ItemParam, version: ItemVersionParam, cursor: CursorParam = None
    ) -> Response:
        """B3: a page of the items that use `public_id@version` in the current export."""
        part = self.part
        check_query(request, frozenset({'cursor'}))
        item = f'{public_id}@{version}'
        async with within(self.reads, 'B3') as read:
            state = await current_export(read)
            answer = state_answer(state)
            after = None if cursor is None else _continued(cursor, f'{self.path}/{item}', answer)
            place = (None, None) if after is None else after.split('@')
            query = self.head_query.format(schema=state.schema)
            head = await read.connection.fetchrow(query, public_id, version, *place)
            if head is None:
                raise unknown_item(part.name, item, answer)
            title, total, known = cast('tuple[str | None, int, bool]', tuple(head))
            query = self.users_query.format(schema=state.schema)
            rows = await read.connection.fetch(query, public_id, version, *place, PAGE + 1)
        if not known or (after is not None and not rows):
            raise ProblemError('invalid-request', NOT_ISSUED, answer)
        names = ('id', 'version', *part.user.fields)
        users = [
            {
                name: value
                for name, value in zip(names, cast('tuple[str | None, ...]', tuple(row)), strict=True)
                if value
            }
            for row in rows[:PAGE]
        ]
        following = None
        if len(rows) > PAGE:
            last = f'{users[-1]["id"]}@{users[-1]["version"]}'
            following = cursor_text([_LIST, state.version, f'{self.path}/{item}', last])
        path = f'/registry/{self.path}/{item}/{_LIST}'
        body = {
            'state': answer,
            'license': registry_license(answer),
            part.key: {'id': public_id, 'version': version} | ({} if title is None else {part.title[0]: title}),
            'total': total,
            'usedBy': users,
            'next': None if following is None else named_path(path, None, following),
            'nextCursor': following,
        }
        return tagged(request, body, {'Cache-Control': CURRENT_CACHE})
