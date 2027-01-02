"""What a stored value means (S5): for each question of a body, a data element, its version and a value as a data file
holds it, the permissible values of the element's value domain that are written exactly so, each with its meaning and
the concepts of the meaning checked against one NCIt release (`references`).

The body's size and form are `keys`' rules; what a question may hold is checked here. Every question gets a result at
its position. A value that differs only in letter case or in blanks is named beside `no-such-value`, never taken.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

from fastapi import Request  # noqa: TC002 (FastAPI resolves a route's annotations at run time)
from fastapi.responses import JSONResponse

from oncospec.contract import max_length
from oncospec.queries import document_of
from oncospec.service.answers import check_query
from oncospec.service.keys import MAX_ITEMS
from oncospec.service.keys import invalid
from oncospec.service.keys import only
from oncospec.service.keys import posted
from oncospec.service.permissible_values import value_view
from oncospec.service.reads import state_answer
from oncospec.service.reads import within
from oncospec.service.references import against
from oncospec.service.references import checked
from oncospec.service.references import chosen
from oncospec.service.references import meaning_codes
from oncospec.service.references import refuse_registry
from oncospec.service.registry import RELEASE
from oncospec.service.registry import current_export
from oncospec.service.registry import registry_license

if TYPE_CHECKING:
    from collections.abc import Sequence

    import asyncpg

    from oncospec.service.reads import Store
    from oncospec.service.references import Checked

type _Item = dict[str, object]
type _Like = tuple[bool, _Item, _Item]
"""A value of a domain that differs from the one asked for at most in letter case and blanks: whether it is written
exactly so, its row and its meaning."""

ROUTE: Final = '/semantic/values:resolve'
_MAX_KEY: Final = 64
"""The longest public id and the longest version a question may name, in characters (the contract's `maxLength`)."""
_MAX_VALUE: Final = 1000
"""The longest value, likewise; the longest of the export of 1 July 2026 has 255."""
_PRIMARY: Final = {
    'stated': False,
    'note': 'The export does not state which concept of a meaning is the main one and which qualify it.',
}

_FOLDED: Final = r"""lower(regexp_replace({} collate "pg_c_utf8", '\s', '', 'g'))"""
"""A text without its blanks and its letter case, by Unicode's rules whatever the database's locale is."""
_ELEMENTS: Final = """with asked as materialized (
    select a.place, a.id, e.public_id, e.document->'VALUEDOMAIN'->>'PublicId' as domain_id,
        e.document->'VALUEDOMAIN'->>'Version' as domain_version
    from unnest($1::text[], $2::text[]) with ordinality a(id, version, place)
    left join "{schema}".data_elements e on e.public_id = a.id and e.version = a.version
), domains as materialized (
    select each.*, d.document->>'LongName' as name, d.document->>'ValueDomainType' as type,
        (select count(*) from "{schema}".permissible_values p
            where p.value_domain_id = each.domain_id and p.value_domain_version = each.domain_version) as held
    from (select distinct domain_id, domain_version from asked where public_id is not null) each
    left join "{schema}".value_domains d on d.public_id = each.domain_id and d.version = each.domain_version
)
select domain_id, domain_version, name, type, held,
    case when public_id is null then array(select other.version from "{schema}".data_elements other
        where other.public_id = asked.id order by other.version::numeric, other.version) end
from asked left join domains using (domain_id, domain_version)
order by place"""
# One row for each question: the element's domain with the number of its values, or the versions the element has. Each
# domain is counted once, however many questions ask for it.
_VALUES: Final = r"""with asked as materialized (
    select place, domain_id, domain_version, value, FOLDED(value) as folded
    from unnest($1::text[], $2::text[], $3::text[]) with ordinality a(domain_id, domain_version, value, place)
), held as materialized (
    select p.position, domain_id, domain_version, FOLDED(p.document->>'VALIDVALUE') as folded
    from (select distinct domain_id, domain_version from asked) domains
    join "{schema}".permissible_values p on p.value_domain_id = domain_id and p.value_domain_version = domain_version
), alike as materialized (
    select * from held where (folded in (select folded from asked)) is true
)
select a.place - 1, p.document->>'VALIDVALUE' = a.value, p.document, m.document
from asked a
join alike using (domain_id, domain_version, folded)
join "{schema}".permissible_values p on p.position = alike.position
left join "{schema}".value_meanings m on m.public_id = p.value_meaning_id and m.version = p.value_meaning_version
order by a.place, p.position""".replace('FOLDED(value)', _FOLDED.format('value')).replace(
    "FOLDED(p.document->>'VALIDVALUE')", _FOLDED.format("p.document->>'VALIDVALUE'")
)
# The values like each question's, whether written exactly so, with their meanings. Each domain is read once, however
# many questions ask for it. `is true` keeps the planner from a join that compares every value with every question: it
# expects a handful of rows here, and there are up to 75,000 (D57).


@dataclass(frozen=True)
class _Question:
    """A data element by public id and version, and the value to look up in its domain."""

    public_id: str
    version: str
    value: str

    def view(self) -> _Item:
        return {'dataElement': {'id': self.public_id, 'version': self.version}, 'value': self.value}


@dataclass(frozen=True)
class _Domain:
    """The domain a question's value is looked up in, as the answer shows it."""

    public_id: str
    version: str
    view: _Item


def _text(value: object, longest: int, name: str, at: str) -> str:
    """`value`, a text the store can be asked for; else a problem naming the place, never the text."""
    if not isinstance(value, str):
        raise invalid(f'{at}: its {name} is not a string')
    if len(value) > longest:
        raise invalid(f'{at}: its {name} is longer than {longest} characters')
    if any(character == '\0' or '\ud800' <= character <= '\udfff' for character in value):
        raise invalid(f'{at}: its {name} holds U+0000 or a lone surrogate')
    return value


def _question(held: object, at: str) -> _Question:
    members = only(held, ('dataElement', 'value'), of=at)
    element = only(members['dataElement'], ('id', 'version'), of=f'{at}: its dataElement')
    return _Question(
        _text(element['id'], _MAX_KEY, 'id', at),
        _text(element['version'], _MAX_KEY, 'version', at),
        _text(members['value'], _MAX_VALUE, 'value', at),
    )


def _questions(body: object) -> list[_Question]:
    """The body's `questions`, 1 to `MAX_ITEMS`, each once; else a problem naming the fault."""
    held = only(body, ('questions',), of='the body')['questions']
    if not isinstance(held, list):
        raise invalid("the body's questions is not a list")
    listed = cast('list[object]', held)
    if not 1 <= len(listed) <= MAX_ITEMS:
        raise invalid(f"the body's questions holds {len(listed)} questions; it takes 1 to {MAX_ITEMS}")
    seen: dict[_Question, int] = {}
    for position, each in enumerate(listed):
        question = _question(each, f'the question at position {position}')
        if question in seen:
            raise invalid(f'the question at position {position} repeats the question at position {seen[question]}')
        seen[question] = position
    return list(seen)


def _terminology(request: Request) -> str | None:
    """The release the query names, read here and not by FastAPI, which would check it before the body."""
    check_query(request, frozenset({'terminology'}))
    asked = request.query_params.get('terminology')
    if asked is not None and (len(asked) > max_length('release') or not RELEASE.fullmatch(asked)):
        raise invalid("the query's terminology is not a release, such as ncit@current")
    refuse_registry(asked)
    return asked


def _domain(row: asyncpg.Record) -> _Domain | list[str]:
    """What the export has of a question's data element: the domain, or the versions that are there instead."""
    public_id, version, name, kind, count, versions = cast(
        'tuple[str, str, str | None, str | None, int, list[str] | None]', tuple(row)
    )
    if versions is not None:
        return versions
    shown = {'id': public_id, 'version': version, 'longName': name, 'type': kind, 'valueCount': count}
    return _Domain(public_id, version, {name: value for name, value in shown.items() if value is not None})


def _result(question: _Question, domain: _Domain | list[str], like: list[_Like], release: Checked | None) -> _Item:
    """The question's result; `like` as `_VALUES` finds them."""
    asked = {'question': question.view()}
    if isinstance(domain, list):
        return {**asked, 'outcome': 'unknown-data-element', **({'versions': domain} if domain else {})}
    exact = [value_view(value, meaning, release) for same, value, meaning in like if same]
    if exact:
        outcome = 'found' if len(exact) == 1 else 'ambiguous'
        return {**asked, 'outcome': outcome, 'valueDomain': domain.view, 'permissibleValues': exact}
    alike = list(dict.fromkeys(value['VALIDVALUE'] for _, value, _ in like))
    return {
        **asked,
        'outcome': 'no-such-value',
        'valueDomain': domain.view,
        **({'alike': alike} if alike else {}),
    }


def _by_question(rows: Sequence[asyncpg.Record], places: list[int]) -> dict[int, list[_Like]]:
    """The rows of `_VALUES` by the position of their question, which is `places` at the position the row names."""
    found: dict[int, list[_Like]] = {place: [] for place in places}
    for row in rows:
        place, same, value, meaning = cast('tuple[int, bool, str, str | None]', tuple(row))
        found[places[place]].append((same, cast('_Item', document_of(value)), document_of(meaning) or {}))
    return found


class StoredValues:
    """The route over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def resolve(self, request: Request) -> JSONResponse:
        """S5: one result for each of the body's `questions`, at its position, from the current export."""
        questions = _questions(await posted(request))
        asked = _terminology(request)
        async with within(self.reads, 'S5') as read:
            state = await current_export(read)
            release = await chosen(read.connection, asked)
            query = _ELEMENTS.format(schema=state.schema)
            ids, versions = [each.public_id for each in questions], [each.version for each in questions]
            domains = [_domain(row) for row in await read.connection.fetch(query, ids, versions)]
            placed = [(place, domain) for place, domain in enumerate(domains) if isinstance(domain, _Domain)]
            rows = await read.connection.fetch(
                _VALUES.format(schema=state.schema),
                [domain.public_id for _, domain in placed],
                [domain.version for _, domain in placed],
                [questions[place].value for place, _ in placed],
            )
            like = _by_question(rows, [place for place, _ in placed])
            codes = {code for each in like.values() for same, _, held in each if same for code in meaning_codes(held)}
            found = None if release is None else await checked(read.connection, release, codes)
        answer = state_answer(state)
        body = {
            'state': answer,
            'license': registry_license(answer),
            **against(found),
            'primaryConcept': _PRIMARY,
            'results': [
                _result(question, domain, like.get(place, []), found)
                for place, (question, domain) in enumerate(zip(questions, domains, strict=True))
            ],
        }
        return JSONResponse(body, headers={'Cache-Control': 'no-store'})
