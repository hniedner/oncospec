"""The data elements related to one, as a list and as counts (B14, D39): worked out by OncoSpec from the caDSR export
that is current and, for the narrower and broader ones, the hierarchy of one NCIt release, both named in the answer.

`oncospec.related` holds the words and the query; `references` says how the release is chosen.
"""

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
from fastapi import Request
from fastapi.responses import Response  # noqa: TC002 (FastAPI resolves a route's annotations at run time)

from oncospec import related
from oncospec.contract import max_length
from oncospec.contract import pattern
from oncospec.queries import document_of
from oncospec.service.answers import CursorParam
from oncospec.service.answers import check_query
from oncospec.service.answers import tagged
from oncospec.service.hierarchy import NOT_ISSUED
from oncospec.service.hierarchy import cursor_parts
from oncospec.service.hierarchy import cursor_text
from oncospec.service.problems import ProblemError
from oncospec.service.reads import state_answer
from oncospec.service.reads import within
from oncospec.service.references import Item
from oncospec.service.references import ReleaseParam
from oncospec.service.references import checked
from oncospec.service.references import chosen
from oncospec.service.references import continued
from oncospec.service.references import refuse_registry
from oncospec.service.references import structured_codes
from oncospec.service.references import structured_view
from oncospec.service.registry import ITEM
from oncospec.service.registry import REFERENCE
from oncospec.service.registry import REGISTRY
from oncospec.service.registry import RELEASE
from oncospec.service.registry import ItemParam
from oncospec.service.registry import ItemVersionParam
from oncospec.service.registry import check_walk
from oncospec.service.registry import current_export
from oncospec.service.registry import registry_license
from oncospec.service.registry import shaped
from oncospec.service.registry import unknown_item

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterable

    from oncospec import store
    from oncospec.service.reads import Read
    from oncospec.service.reads import Store
    from oncospec.service.references import Checked

PAGE: Final = 100
COMMON_MEANING: Final = 1000
"""A meaning on more elements than this ties no two of them, as Yes, No and Unknown would."""

_LIST: Final = 'related'
_KIND: Final = 'data element'
_NAME: Final = """select document->>'LONGNAME' from "{schema}".data_elements where public_id = $1 and version = $2"""
_ENTRY: Final = {
    'id': 'PUBLICID',
    'version': 'VERSION',
    'longName': 'LONGNAME',
    'workflowStatus': 'WORKFLOWSTATUS',
    'registrationStatus': 'REGISTRATIONSTATUS',
}
_DOMAIN: Final = {
    **REFERENCE,
    'type': 'ValueDomainType',
    'datatype': 'Datatype',
    'unitOfMeasure': 'UnitOfMeasure',
    'referenceTerminology': 'ReferenceTerminology',
}

_RetiredParam = Annotated[Literal['include'] | None, Query()]
_ComponentParam = Annotated[Literal['object-class', 'property', 'value-domain'] | None, Query()]
_PrimaryParam = Annotated[str | None, Query(pattern=pattern('groupPrimary'), max_length=max_length('groupPrimary'))]
_ConceptsParam = Annotated[str | None, Query(pattern=pattern('groupConcepts'), max_length=max_length('groupConcepts'))]
_DomainParam = Annotated[str | None, Query(pattern=pattern('groupDomain'), max_length=max_length('groupDomain'))]

# For each parameter that names a group of a component: the places of the words whose groups it names.
_GROUP_WORDS: Final = {
    'primary': [related.COMPONENT_WORDS.index(word) for word in ('narrower', 'broader')],
    'concepts': [related.COMPONENT_WORDS.index('same-primary-concept')],
}


def _own() -> dict[str, str]:
    return {
        'rule': 'related data elements',
        'version': '1',
        'note': (
            'Worked out by OncoSpec, not stated by caDSR. Listed is an element that the registry ties to this one, one '
            'whose object class and property are both related to it, one with the same concepts in either, or one that '
            'shares at least half of the meanings of both value domains, one of them on at most '
            f'{COMMON_MEANING} elements that are not retired. A retired concept is compared as it is, not by the '
            'concept that replaced it, so the two can be called not related.'
        ),
    }


@dataclass(frozen=True)
class _Group:
    """A group of the related elements, as the list's filter names it: its component, the parameter and its value."""

    component: str
    name: str
    value: str


@dataclass(frozen=True)
class _Asked:
    """What a list is asked for: the element, the words of each component (as places), whether the retired too and the
    group."""

    item: str
    words: tuple[list[int], list[int], list[int]]
    retired: bool
    group: _Group | None = None

    def filters(self) -> tuple[list[list[int]], list[str | None]]:
        """The words and the group of each component, as the query takes them."""
        words, keys = [*self.words], cast('list[str | None]', [None, None, None])
        if self.group is not None:
            place = ('object-class', 'property', 'value-domain').index(self.group.component)
            keys[place] = self.group.value
            if (named := _GROUP_WORDS.get(self.group.name)) is not None:
                words[place] = [word for word in words[place] if word in named]
        return words, keys

    def of_whole(self, route: str, release: str | None) -> str:
        """The path of a read that has no pages, of the whole list."""
        query = 'retired=include' if self.retired else ''
        return _located(f'/registry/data-elements/{self.item}/{route}', release, query, None)


@dataclass(frozen=True)
class _Read:
    """What every answer of B14 begins with, and the release its hierarchy is from."""

    export: store.State
    release: store.State | None
    head: dict[str, object]

    @property
    def named(self) -> str | None:
        return None if self.release is None else f'{self.release.source}@{self.release.version}'

    @property
    def schemas(self) -> tuple[str, str | None]:
        return f'"{self.export.schema}"', None if self.release is None else f'"{self.release.schema}"'


def _places(name: str, asked: str | None, words: tuple[str, ...]) -> list[int]:
    """The places in `words` of those asked for, in the order of `words`; all of them where none was."""
    if asked is None:
        return list(range(len(words)))
    given = asked.split(',')
    if len(set(given)) != len(given) or not set(given) <= set(words):
        raise ProblemError('invalid-request', f'{name} takes one or more of {", ".join(words)}, each once')
    return [place for place, word in enumerate(words) if word in given]


def _group(component: str | None, given: dict[str, str | None]) -> _Group | None:
    """The group the filter names, from `component` and the parameters that go with it."""
    named = [(name, value) for name, value in given.items() if value is not None]
    match component, named:
        case None, []:
            return None
        case 'value-domain', [('domain', value)]:
            return _Group(component, 'domain', value)
        case 'object-class' | 'property', [('primary' | 'concepts' as name, value)]:
            codes = value.split('|')
            if name == 'concepts' and codes != sorted(set(codes)):
                raise ProblemError('invalid-request', 'concepts takes a set of codes as the groups give it, in order')
            return _Group(component, name, value)
        case _:
            raise ProblemError(
                'invalid-request',
                'component takes primary or concepts (object-class, property) or domain (value-domain), one of them',
            )


def _query(asked: _Asked) -> str:
    """The filters as the route's path names them, every one that leaves a word out."""
    named = (
        ('objectClass', related.COMPONENT_WORDS),
        ('property', related.COMPONENT_WORDS),
        ('valueDomain', related.DOMAIN_WORDS),
    )
    parts = [
        f'{name}={",".join(words[place] for place in places)}'
        for (name, words), places in zip(named, asked.words, strict=True)
        if len(places) < len(words)
    ]
    if (group := asked.group) is not None:
        parts.append(urlencode({'component': group.component, group.name: group.value}, quote_via=quote))
    return '&'.join([*parts, *(['retired=include'] if asked.retired else [])])


def _digest(asked: _Asked) -> str:
    """The filters in a cursor: always of one length, so that no cursor grows past what the contract takes."""
    return hashlib.sha256(_query(asked).encode()).hexdigest()[:32]


def _continued(cursor: str, asked: _Asked, answer: dict[str, str]) -> tuple[str | None, str]:
    """The release a walk began with, and the element it has come to."""
    match cursor_parts(cursor):
        case [str(name), str(export), str(of), str(filters), str() | None as release, str(last)] if (
            name == _LIST
            and RELEASE.fullmatch(f'{REGISTRY}@{export}')
            and ITEM.fullmatch(of)
            and (release is None or RELEASE.fullmatch(release))
            and ITEM.fullmatch(last)
        ):
            check_walk('related elements', (of, export), asked.item, answer)
            if filters != _digest(asked):
                raise ProblemError('invalid-request', 'the cursor continues a list with other filters', answer)
            return release, last
        case _:
            raise ProblemError('invalid-request', NOT_ISSUED, answer)


def _document(row: Item, name: str) -> Item:
    return document_of(cast('str | None', row[f'{name}_document'])) or {}


def _component(row: Item, name: str, role: str, found: Checked | None) -> dict[str, object]:
    held = _document(row, name)
    fields = cast('dict[str, object]', shaped(held, {**REFERENCE}))
    fields['word'] = related.COMPONENT_WORDS[cast('int', row[f'{name}_word'])]
    besides = {'steps': row[f'{name}_steps'], 'concepts': structured_view(held, role, found)}
    return fields | {field: value for field, value in besides.items() if value}


def _codes(rows: list[Item]) -> set[str]:
    """The codes of NCIt that the object classes and properties of `rows` name."""
    return {code for row in rows for name in ('class', 'property') for code in structured_codes(_document(row, name))}


def _entry(row: Item, found: Checked | None) -> dict[str, object]:
    """An element of the list, from its row of the page's query, its concepts checked as `found` says."""
    ties = [
        name
        for name, column in zip(related.TIES, ('other_version', 'same_concept', 'divided'), strict=True)
        if row[column]
    ]
    value_domain = cast('dict[str, object]', shaped(_document(row, 'domain'), {**_DOMAIN}))
    value_domain['word'] = related.DOMAIN_WORDS[cast('int', row['domain_word'])]
    if row['held'] is not None:  # else the element has no value domain
        value_domain['valueCount'] = row['held']
    if row['shared'] is not None:
        value_domain['meanings'] = {'common': row['shared'], 'together': row['meanings']}
        value_domain['written'] = {'common': row['alike'], 'together': row['written']}
    return {
        **cast('dict[str, object]', shaped(_document(row, 'element'), {**_ENTRY})),
        **({'ties': ties} if ties else {}),
        'objectClass': _component(row, 'class', 'object class', found),
        'property': _component(row, 'property', 'property', found),
        'valueDomain': value_domain,
    }


def _grouped(rows: list[Item], part: str, side: str) -> list[Item]:
    return [row for row in rows if (row['part'], row['side']) == (part, side)]


def _counted(rows: list[Item]) -> int:
    return sum(cast('int', row['count']) for row in rows)


def _capped(rows: list[Item], group: Callable[[Item], dict[str, object]]) -> dict[str, object]:
    """The groups of one place, from their rows, and how much there is besides them."""
    held = (cast('int', rows[0]['groups']), cast('int', rows[0]['elements'])) if rows else (0, 0)
    more = {'groups': held[0] - len(rows), 'elements': held[1] - _counted(rows)}
    return {'groups': [group(row) for row in rows], 'more': more}


def _concept_group(row: Item) -> dict[str, object]:
    concepts = cast('list[dict[str, str]]', json.loads(cast('str', row['concepts'])))
    if row['side'] == 'samePrimary':
        return {'concepts': concepts, 'count': row['count']}
    return {'concept': concepts[0], 'steps': row['steps'], 'count': row['count']}


def _domain_group(row: Item) -> dict[str, object]:
    group: dict[str, object] = {
        'valueDomain': shaped(_document(row, 'domain'), {**REFERENCE}),
        'word': related.DOMAIN_WORDS[cast('int', row['word'])],
        'count': row['count'],
    }
    if row['common'] is not None:
        group['meanings'] = {'common': row['common'], 'together': row['together']}
    return group


def _groups(rows: list[Item]) -> dict[str, object]:
    """The total and the three components of the groups' answer, from the query's rows."""
    body: dict[str, object] = {'total': rows[0]['total'] if rows else 0}
    for part in ('objectClass', 'property'):
        body[part] = {
            **{side: _counted(_grouped(rows, part, side)) for side in ('sameConcepts', 'otherwise')},
            **{
                side: _capped(_grouped(rows, part, side), _concept_group)
                for side in ('broader', 'narrower', 'samePrimary')
            },
        }
    body['valueDomain'] = _capped(_grouped(rows, 'valueDomain', 'groups'), _domain_group) | {
        side: _counted(_grouped(rows, 'valueDomain', side)) for side in ('sameValueDomain', 'otherwise')
    }
    return body


class RelatedElements:
    """The three routes over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def list_related(  # noqa: PLR0913 (one argument for each parameter of the route)
        self,
        request: Request,
        public_id: ItemParam,
        version: ItemVersionParam,
        *,
        terminology: ReleaseParam = None,
        object_class: Annotated[str | None, Query(alias='objectClass')] = None,
        property_: Annotated[str | None, Query(alias='property')] = None,
        value_domain: Annotated[str | None, Query(alias='valueDomain')] = None,
        component: _ComponentParam = None,
        primary: _PrimaryParam = None,
        concepts: _ConceptsParam = None,
        domain: _DomainParam = None,
        retired: _RetiredParam = None,
        cursor: CursorParam = None,
    ) -> Response:
        """B14: a page of the data elements related to `public_id@version`."""
        words_named = {'objectClass', 'property', 'valueDomain'}
        group_named = {'component', 'primary', 'concepts', 'domain'}
        check_query(request, frozenset({'terminology', 'retired', 'cursor'} | words_named | group_named))
        refuse_registry(terminology)
        group = _group(component, {'primary': primary, 'concepts': concepts, 'domain': domain})
        words = (
            _places('objectClass', object_class, related.COMPONENT_WORDS),
            _places('property', property_, related.COMPONENT_WORDS),
            _places('valueDomain', value_domain, related.DOMAIN_WORDS),
        )
        asked = _Asked(f'{public_id}@{version}', words, retired is not None, group)
        taken, keys = asked.filters()
        async with within(self.reads, 'B14') as read:
            begun, last = await self._begin(read, asked, terminology, cursor)
            place = (None, None) if last is None else last.split('@')
            rows = await read.connection.fetch(
                related.page_query(*begun.schemas, PAGE + 1),
                public_id,
                version,
                COMMON_MEANING,
                asked.retired,
                *taken,
                *place,
                *keys,
            )
            found: list[Item] = [dict(row) for row in rows]
            listed = [row for row in found if row['place'] is not None]  # with none, one row that holds the total
            head, release = await _against(read, begun, _codes(listed[:PAGE]))
        answer = cast('dict[str, str]', head['state'])
        if not found[0]['known'] or (last is not None and not listed):
            raise ProblemError('invalid-request', NOT_ISSUED, answer)
        entries = [_entry(row, release) for row in listed[:PAGE]]
        following = None
        if len(listed) > PAGE:
            reached = f'{entries[-1]["id"]}@{entries[-1]["version"]}'
            following = cursor_text([_LIST, begun.export.version, asked.item, _digest(asked), begun.named, reached])
        path = f'/registry/data-elements/{asked.item}/{_LIST}'
        body = {
            **head,
            'total': found[0]['total'],
            _LIST: entries,
            'next': None if following is None else _located(path, begun.named, _query(asked), following),
            'nextCursor': following,
        }
        located = _located(path, begun.named, _query(asked), cursor)
        return _tagged(request, body, begun, terminology, located)

    async def count_related(
        self,
        request: Request,
        public_id: ItemParam,
        version: ItemVersionParam,
        terminology: ReleaseParam = None,
        retired: _RetiredParam = None,
    ) -> Response:
        """B14: how many data elements stand to `public_id@version` in each combination of the three words."""
        check_query(request, frozenset({'terminology', 'retired'}))
        refuse_registry(terminology)
        asked = _Asked(f'{public_id}@{version}', ([], [], []), retired is not None)
        async with within(self.reads, 'B14') as read:
            begun, _ = await self._begin(read, asked, terminology, None)
            query = related.counts_query(*begun.schemas)
            rows = await read.connection.fetch(query, public_id, version, COMMON_MEANING, asked.retired)
            head, _ = await _against(read, begun, ())
        found = [cast('tuple[int, int, int, int]', tuple(row)) for row in rows]
        counts = [
            {
                'objectClass': related.COMPONENT_WORDS[class_word],
                'property': related.COMPONENT_WORDS[property_word],
                'valueDomain': related.DOMAIN_WORDS[domain_word],
                'count': count,
            }
            for class_word, property_word, domain_word, count in found
        ]
        body = {**head, 'total': sum(count for *_, count in found), 'counts': counts}
        return _tagged(request, body, begun, terminology, asked.of_whole('related-counts', begun.named))

    async def group_related(
        self,
        request: Request,
        public_id: ItemParam,
        version: ItemVersionParam,
        terminology: ReleaseParam = None,
        retired: _RetiredParam = None,
    ) -> Response:
        """B14: the data elements related to `public_id@version` in groups, by each component."""
        check_query(request, frozenset({'terminology', 'retired'}))
        refuse_registry(terminology)
        asked = _Asked(f'{public_id}@{version}', ([], [], []), retired is not None)
        async with within(self.reads, 'B14') as read:
            begun, _ = await self._begin(read, asked, terminology, None)
            query = related.groups_query(*begun.schemas)
            rows = await read.connection.fetch(query, public_id, version, COMMON_MEANING, asked.retired)
            head, _ = await _against(read, begun, ())
        body = {**head, **_groups([dict(row) for row in rows])}
        return _tagged(request, body, begun, terminology, asked.of_whole('related-groups', begun.named))

    async def _begin(
        self, read: Read, asked: _Asked, terminology: str | None, cursor: str | None
    ) -> tuple[_Read, str | None]:
        """What the answer begins with, but for the release of its hierarchy, and the element its page comes after."""
        state = await current_export(read)
        answer = state_answer(state)
        public_id, version = asked.item.split('@')
        row = await read.connection.fetchrow(_NAME.format(schema=state.schema), public_id, version)
        if row is None:
            raise unknown_item(_KIND, asked.item, answer)
        last = None
        if cursor is None:
            release = await chosen(read.connection, terminology)
        else:
            began, last = _continued(cursor, asked, answer)
            release = await continued(read.connection, terminology, began, answer)
        hierarchy: dict[str, object] = {}
        if release is None:
            there = 'is there' if cursor is None else 'was there when this walk began'
            hierarchy = {'noHierarchy': f'no NCIt release {there} to say what is narrower or broader'}
        name = cast('str | None', row[0])
        head = {
            'state': answer,
            'license': registry_license(answer),
            'own': _own(),
            **hierarchy,
            'dataElement': {'id': public_id, 'version': version} | ({} if name is None else {'longName': name}),
        }
        return _Read(state, release, head), last


async def _against(read: Read, begun: _Read, codes: Iterable[str]) -> tuple[dict[str, object], Checked | None]:
    """The whole of what the answer begins with, and what the release of its hierarchy says of `codes`, where there is
    one."""
    if begun.release is None:
        return begun.head, None
    found = await checked(read.connection, begun.release, codes)
    return begun.head | {'hierarchyOf': {**found.answer, 'license': found.license}}, found


def _located(path: str, release: str | None, query: str, cursor: str | None) -> str:
    """The route's path with the release, the filters and the cursor, those there are."""
    parts = (f'terminology={release}' if release else '', query, f'cursor={cursor}' if cursor else '')
    return f'{path}?{"&".join(part for part in parts if part)}'


def _tagged(request: Request, body: dict[str, object], begun: _Read, terminology: str | None, located: str) -> Response:
    location = {} if begun.named in {None, terminology} else {'Content-Location': located}
    return tagged(request, body, location)
