# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false
# (schemathesis's loader is untyped)
"""Behaviour of B7, the closed lists of the current caDSR export (#164): `GET /registry/contexts`,
`/registry/workflow-statuses`, `/registry/registration-statuses` and `/registry/classification-schemes`: the values the
export's data elements carry, each with how many carry it, and how many carry none of the kind. The rules all registry
routes share are in test_service_registry_rules.py; the build's bound on each list is in test_build_cadsr.py.

`_reading` is a second reading of the committed fixture's XML, which shares no code with the service; the other
expected values are literals worked out from the rows written here.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import json
import threading
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast

import asyncpg
from defusedxml import ElementTree
import pytest
import schemathesis

from oncospec import service
from oncospec import store
from tests.service_support import CONTRACT
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import load_registry_state
from tests.service_support import sql
from tests.store_support import CADSR_FIXTURE
from tests.store_support import REGISTRY_VERSION
from tests.test_build_cadsr import bare_row
from tests.test_service_registry import STATE
from tests.test_service_registry import license_for
from tests.test_service_registry import load_export
from tests.test_service_registry import running_service

if TYPE_CHECKING:
    from collections.abc import Awaitable
    from collections.abc import Callable
    from collections.abc import Iterable
    from collections.abc import Iterator
    from pathlib import Path
    from xml.etree.ElementTree import Element

    from fastapi.testclient import TestClient

    from tests.service_support import Reader
    from tests.store_support import Database

CONTEXTS: Final = '/registry/contexts'
WORKFLOW: Final = '/registry/workflow-statuses'
REGISTRATION: Final = '/registry/registration-statuses'
SCHEMES: Final = '/registry/classification-schemes'
LISTS: Final = {
    CONTEXTS: 'contexts',
    WORKFLOW: 'workflowStatuses',
    REGISTRATION: 'registrationStatuses',
    SCHEMES: 'classificationSchemes',
}
"""Each route and the member of its answer that holds the list."""

type Entries = list[dict[str, Any]]


def listed(client: TestClient, path: str) -> tuple[Entries, int]:
    """The list at `path` and its `without`, the answer checked against the contract and for its other members."""
    response = client.get(path)
    assert response.status_code == 200, response.text
    _ = schemathesis.openapi.from_path(CONTRACT)[path]['GET'].validate_response(response)
    body = response.json()
    assert set(body) == {'state', 'license', 'note', LISTS[path], 'without'}
    assert isinstance(body['note'], str)
    assert body['note'].strip()
    return body[LISTS[path]], body['without']


def served(database: Database, directory: Path, *rows: str, day: str = '2026-07-02') -> dict[str, tuple[Entries, int]]:
    """The four lists of an export of `day` that holds `rows`, made current."""
    load_export(database, directory, *rows, day=day)
    with running_service() as client:
        return {path: listed(client, path) for path in LISTS}


def tags(**held: str) -> str:
    """One element per argument, the export's tag as its name."""
    return ''.join(f'<{tag}>{text}</{tag}>\n' for tag, text in held.items())


def scheme(
    public_id: str, version: str = '1', name: str | None = 'scheme', context: tuple[str, str] | None = None
) -> str:
    """One classification item of a data element, in the scheme given."""
    held = {'PublicId': public_id, 'Version': version}
    if name is not None:
        held['PreferredName'] = name
    if context is not None:
        held |= {'ContextName': context[0], 'ContextVersion': context[1]}
    return (
        f'<CLASSIFICATIONSLIST_ITEM>\n<ClassificationScheme>\n{tags(**held)}</ClassificationScheme>\n'
        '<CsiPublicId>8800</CsiPublicId>\n</CLASSIFICATIONSLIST_ITEM>\n'
    )


NO_SCHEME: Final = '<CLASSIFICATIONSLIST_ITEM>\n<CsiPublicId>8800</CsiPublicId>\n</CLASSIFICATIONSLIST_ITEM>\n'
"""A classification item that names no scheme."""


def classified(*items: str) -> str:
    return f'<CLASSIFICATIONSLIST>\n{"".join(items)}</CLASSIFICATIONSLIST>\n'


# --- the committed fixture, counted from its files -------------------------------------------------------------------

type Pair = tuple[str, str]


def _context(name: str | None, version: str | None) -> dict[str, str]:
    held = {'name': name, 'version': version}
    return {member: text for member, text in held.items() if text is not None}


def _carried_by(row: Element) -> Iterator[tuple[str, dict[str, Any]]]:
    """Each value one row carries, under its list's path, as its entry without the count."""
    context = _context(row.findtext('CONTEXTNAME'), row.findtext('CONTEXTVERSION'))
    if context:
        yield CONTEXTS, context
    for path, tag in ((WORKFLOW, 'WORKFLOWSTATUS'), (REGISTRATION, 'REGISTRATIONSTATUS')):
        if (value := row.findtext(tag)) is not None and value.strip():
            yield path, {'value': value}
    for found in row.findall('CLASSIFICATIONSLIST/CLASSIFICATIONSLIST_ITEM/ClassificationScheme'):
        yield SCHEMES, _scheme_read(found)


def _scheme_read(found: Element) -> dict[str, Any]:
    entry: dict[str, Any] = {
        'id': found.findtext('PublicId'),
        'version': found.findtext('Version'),
        'name': found.findtext('PreferredName'),
    }
    context = _context(found.findtext('ContextName'), found.findtext('ContextVersion'))
    return entry | ({'context': context} if context else {})


def _reading() -> dict[str, tuple[Entries, int]]:
    """The four lists as the requirement words them, counted over the XML of the committed fixture."""
    elements: set[Pair] = set()
    carried: dict[str, dict[str, set[Pair]]] = {path: {} for path in LISTS}
    for member_path in CADSR_FIXTURE.glob('*.xml'):
        for row in ElementTree.parse(member_path).findall('DataElement'):
            element = (row.findtext('PUBLICID') or '', row.findtext('VERSION') or '')
            elements.add(element)
            for path, entry in _carried_by(row):
                carried[path].setdefault(json.dumps(entry), set()).add(element)
    lists: dict[str, tuple[Entries, int]] = {}
    for path, values in carried.items():
        entries = [json.loads(entry) | {'count': len(who)} for entry, who in values.items()]
        lists[path] = (sorted(entries, key=_order), len(elements - set[Pair]().union(*values.values())))
    return lists


def _order(entry: dict[str, Any]) -> tuple[object, ...]:
    if 'value' in entry:
        return (entry['value'],)
    version = cast('str', entry['version'])
    return (entry['name'], int(entry.get('id', 0)), Decimal(version), version)


@pytest.mark.parametrize('path', LISTS, ids=LISTS.values())
def test_each_list_of_the_fixture_export_is_the_count_over_its_files(
    database: Database, reader: Reader, tmp_path: Path, path: str
) -> None:
    del reader
    _ = load_registry_state(database, tmp_path)
    expected = _reading()
    # The reading itself, against figures taken from the files by hand: 36 data elements in 38 rows, 15 schemes.
    assert [(entry['value'], entry['count']) for entry in expected[WORKFLOW][0]] == [
        ('DRAFT MOD', 1),
        ('DRAFT NEW', 3),
        ('RELEASED', 24),
        ('RETIRED ARCHIVED', 8),
    ]
    assert len(expected[SCHEMES][0]) == 15

    with running_service() as client:
        entries, without = listed(client, path)
        body = answered(client, path)

    assert (body['state'], body['license']) == (STATE, license_for(REGISTRY_VERSION))
    assert (entries, without) == expected[path]


# --- what counts as carrying a value ---------------------------------------------------------------------------------


def test_a_count_is_of_distinct_data_elements_retired_ones_included_and_the_rest_are_without(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given one element in two versions, one of them retired, a row the export writes twice, an element that names a
    scheme twice and by two of its items and has one more item that names none, and one with nothing, then each counts
    once for what it carries, and each list says how many carry none of its kind."""
    del reader
    context = tags(CONTEXTNAME='CTEP', CONTEXTVERSION='2.31')
    released = context + tags(WORKFLOWSTATUS='RELEASED', REGISTRATIONSTATUS='Standard')
    retired = context + tags(WORKFLOWSTATUS='RETIRED ARCHIVED', REGISTRATIONSTATUS='Standard')
    one = scheme('7700', context=('NCIP', '1'))
    other_item = one.replace('<CsiPublicId>8800<', '<CsiPublicId>8801<')
    twice = bare_row(released + classified(one, one, other_item, NO_SCHEME), '9001')

    lists = served(
        database,
        tmp_path / 'counted',
        twice,
        twice,
        bare_row(retired + classified(one), '9001', '2'),
        bare_row(released, '9002'),
        bare_row('', '9003'),
    )

    assert lists[CONTEXTS] == ([{'name': 'CTEP', 'version': '2.31', 'count': 3}], 1)
    assert lists[WORKFLOW] == ([{'value': 'RELEASED', 'count': 2}, {'value': 'RETIRED ARCHIVED', 'count': 1}], 1)
    assert lists[REGISTRATION] == ([{'value': 'Standard', 'count': 3}], 1)
    scheme_entry = {'id': '7700', 'version': '1', 'name': 'scheme', 'context': {'name': 'NCIP', 'version': '1'}}
    assert lists[SCHEMES] == ([scheme_entry | {'count': 2}], 2)


def test_a_value_is_listed_as_the_export_writes_it_neither_trimmed_nor_corrected(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    del reader
    written = ['Superceded', 'Superseded', 'superseded', 'Superseded ', ' Superseded']
    rows = [
        bare_row(tags(WORKFLOWSTATUS=value, REGISTRATIONSTATUS=value, CONTEXTNAME=value), str(9001 + place))
        for place, value in enumerate(written)
    ]

    lists = served(database, tmp_path / 'spelled', *rows)

    by_code_point = [' Superseded', 'Superceded', 'Superseded', 'Superseded ', 'superseded']
    for path in (WORKFLOW, REGISTRATION):
        assert lists[path] == ([{'value': value, 'count': 1} for value in by_code_point], 0)
    assert lists[CONTEXTS] == ([{'name': name, 'count': 1} for name in by_code_point], 0)


def test_a_member_the_export_lacks_is_absent_from_its_entry(database: Database, reader: Reader, tmp_path: Path) -> None:
    """Given a context without a version, and schemes without a context and without a name, then no entry holds a
    member in their place; an item that names no scheme counts for none."""
    del reader

    lists = served(
        database,
        tmp_path / 'lacking',
        bare_row(tags(CONTEXTNAME='Alone') + classified(scheme('7700', name='bare')), '9001'),
        bare_row(classified(NO_SCHEME), '9002'),
    )
    nameless = served(
        database, tmp_path / 'nameless', bare_row(classified(scheme('7701', name=None)), '9003'), day='2026-07-03'
    )

    assert lists[CONTEXTS] == ([{'name': 'Alone', 'count': 1}], 1)
    assert lists[SCHEMES] == ([{'id': '7700', 'version': '1', 'name': 'bare', 'count': 1}], 1)
    assert nameless[SCHEMES] == ([{'id': '7701', 'version': '1', 'count': 1}], 0)


def test_a_kind_no_data_element_carries_is_an_empty_list_and_all_are_without_it(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    del reader

    lists = served(database, tmp_path / 'none', bare_row('', '9001'), bare_row('', '9002'))

    assert lists == {path: ([], 2) for path in LISTS}


# --- the order -------------------------------------------------------------------------------------------------------


def test_statuses_are_in_the_order_of_their_code_points(database: Database, reader: Reader, tmp_path: Path) -> None:
    del reader
    given = ['b', 'Ä', 'a', 'Z', 'A B', 'AA']
    rows = [
        bare_row(tags(WORKFLOWSTATUS=value, REGISTRATIONSTATUS=value), str(9001 + place))
        for place, value in enumerate(given)
    ]

    lists = served(database, tmp_path / 'statuses', *rows)

    for path in (WORKFLOW, REGISTRATION):
        assert [entry['value'] for entry in lists[path][0]] == ['A B', 'AA', 'Z', 'a', 'b', 'Ä']


def test_contexts_and_schemes_are_by_name_then_id_as_a_number_then_version_as_a_decimal_then_its_text(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    del reader
    contexts = [('a', '1'), ('n', '10'), ('n', '2.4'), ('Ä', '1'), ('n', '1.0'), ('n', '2.31'), ('Z', '1')]
    alike = ['1.000', '1.00', '1', '1.0000']  # one number with 1.0, so that only their text orders them
    contexts += [('n', version) for version in alike]
    schemes = [
        ('a', '1', '1'),
        ('n', '1000', '1'),
        ('n', '999', '10'),
        ('n', '999', '2.4'),
        ('Ä', '2', '1'),
        ('n', '999', '1.0'),
        ('n', '999', '2.31'),
        ('Z', '5000', '1'),
        *(('n', '999', version) for version in alike),
        (None, '3', '1'),  # without a name, last
    ]
    rows = [
        bare_row(tags(CONTEXTNAME=name, CONTEXTVERSION=version), str(9001 + place))
        for place, (name, version) in enumerate(contexts)
    ]
    items = [scheme(public_id, version, name) for name, public_id, version in schemes]

    lists = served(database, tmp_path / 'ordered', *rows, bare_row(classified(*items), '9100'))

    versions = ['1', '1.0', '1.00', '1.000', '1.0000', '2.31', '2.4', '10']
    assert [(entry['name'], entry['version']) for entry in lists[CONTEXTS][0]] == [
        ('Z', '1'),
        ('a', '1'),
        *(('n', version) for version in versions),
        ('Ä', '1'),
    ]
    assert [(entry.get('name'), entry['id'], entry['version']) for entry in lists[SCHEMES][0]] == [
        ('Z', '5000', '1'),
        ('a', '1', '1'),
        *(('n', '999', version) for version in versions),
        ('n', '1000', '1'),
        ('Ä', '2', '1'),
        (None, '3', '1'),
    ]


def test_a_thousand_values_of_each_kind_are_built_and_listed_whole(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given 1,000 distinct values of each kind, the most the build takes, carried by 1,001 data elements, then each
    list holds all of them in one answer."""
    del reader

    def row(place: int, value: int) -> str:
        held = tags(
            CONTEXTNAME='C', CONTEXTVERSION=str(value + 1), WORKFLOWSTATUS=f'W{value}', REGISTRATIONSTATUS=f'R{value}'
        )
        return bare_row(held + classified(scheme(str(30_000 + value))), str(20_000 + place))

    lists = served(database, tmp_path / 'full', *(row(place, place) for place in range(1000)), row(1000, 0))

    for path, (entries, without) in lists.items():
        assert (len(entries), sum(entry['count'] for entry in entries), without) == (1000, 1001, 0), path


# --- two exports, and many requests ----------------------------------------------------------------------------------


def _first_export_and_second(database: Database, directory: Path) -> None:
    """The export of 2 July (made current), then that of 3 July (not yet); they share no value."""
    for day, mark, count in (('2026-07-02', 'old', 1), ('2026-07-03', 'new', 2)):
        held = tags(CONTEXTNAME=mark, WORKFLOWSTATUS=mark, REGISTRATIONSTATUS=mark)
        rows = [bare_row(held + classified(scheme('7700', name=mark)), str(9001 + place)) for place in range(count)]
        load_export(database, directory / mark, *rows, day=day, activate=mark == 'old')


def test_after_an_activation_each_list_is_the_new_exports_and_an_old_tag_gets_it_in_full(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given one running service that has answered from one export, when another is activated, then each list is the
    other's, also to the old tag; and the first's again once it is current again (D26: two data sources, one cache)."""
    del reader
    _first_export_and_second(database, tmp_path)

    def seen(client: TestClient, tag: str = '"none"') -> dict[str, tuple[int, str, str, int]]:
        found: dict[str, tuple[int, str, str, int]] = {}
        for path, member in LISTS.items():
            response = client.get(path, headers={'If-None-Match': tag})
            assert response.status_code == 200, response.text
            body = response.json()
            [entry] = body[member]
            found[path] = (
                response.status_code,
                body['state']['version'],
                entry.get('value') or entry['name'],
                entry['count'],
            )
        return found

    with running_service() as client:
        before = seen(client)
        old = {path: client.get(path).headers['etag'] for path in LISTS}
        database.run(lambda connection: store.activate(connection, 'cadsr', '2026-07-03'))
        conditional = {path: client.get(path, headers={'If-None-Match': old[path]}).status_code for path in LISTS}
        after = seen(client)
        database.run(lambda connection: store.activate(connection, 'cadsr', '2026-07-02'))
        again = seen(client)

    assert before == dict.fromkeys(LISTS, (200, '2026-07-02', 'old', 1))
    assert conditional == dict.fromkeys(LISTS, 200)
    assert after == dict.fromkeys(LISTS, (200, '2026-07-03', 'new', 2))
    assert again == before


def test_a_corrected_export_in_the_place_of_the_first_is_counted_anew_and_an_old_tag_gets_it_in_full(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a running service that has answered, when the store is emptied and a corrected build of the same export is
    loaded, whose schema gets the same name, then each list is the corrected one's, also to the old tag."""
    del reader
    corrected = tags(CONTEXTNAME='new', WORKFLOWSTATUS='new', REGISTRATIONSTATUS='new')
    first = tags(CONTEXTNAME='old', WORKFLOWSTATUS='old', REGISTRATIONSTATUS='old')
    load_export(database, tmp_path / 'first', bare_row(first + classified(scheme('7700', name='old'))))

    with running_service() as client:
        old = {path: client.get(path).headers['etag'] for path in LISTS}
        sql(database, 'drop schema state_1 cascade; truncate oncospec.states, oncospec.current restart identity')
        load_export(database, tmp_path / 'corrected', bare_row(corrected + classified(scheme('7700', name='new'))))

        for path, member in LISTS.items():
            response = client.get(path, headers={'If-None-Match': old[path]})
            assert response.status_code == 200, path
            [entry] = response.json()[member]
            assert (entry.get('value') or entry['name']) == 'new'


@pytest.mark.parametrize(
    ('before', 'day'),
    [('data_elements', '2026-07-02'), ('manifest_sha256', '2026-07-03')],
    ids=['before the count, by a build of the same export', 'before the look for its digest, by another export'],
)
def test_an_export_replaced_while_it_is_read_is_not_answered_nor_kept_as_the_first(  # noqa: PLR0913, PLR0917
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, before: str, day: str
) -> None:
    """Given a first request for a list, when the store is emptied and another content is loaded in its place before
    the query that names `before`, then the request is 503, for its counts would not be those of the export it names;
    and when the first build is loaded again, then the list is the first one's."""
    del reader
    monkeypatch.setitem(service.TIME_LIMITS, 'B7', 20.0)  # the load is not to pass it
    first, second = (bare_row(tags(CONTEXTNAME=name)) for name in ('first', 'second'))
    replaced = False

    def replace(directory: Path, row: str, day: str = '2026-07-02') -> None:
        sql(database, 'drop schema state_1 cascade; truncate oncospec.states, oncospec.current restart identity')
        load_export(database, directory, row, day=day)

    load_export(database, tmp_path / 'first', first)
    execute = cast('Callable[..., Awaitable[object]]', getattr(asyncpg.Connection, '_execute'))  # noqa: B009

    async def meanwhile(connection: object, query: str, *args: object, **kwargs: object) -> object:
        nonlocal replaced
        if before in query and not replaced:
            replaced = True
            await asyncio.to_thread(replace, tmp_path / 'second', second, day)
        return await execute(connection, query, *args, **kwargs)

    with running_service() as client:
        with monkeypatch.context() as patched:
            patched.setattr(asyncpg.Connection, '_execute', meanwhile)
            during = client.get(CONTEXTS)
        now = answered(client, CONTEXTS)
        replace(tmp_path / 'again', first)
        again = answered(client, CONTEXTS)

    assert replaced
    _ = assert_problem(during, '/problems/store-unavailable')
    assert during.headers['retry-after'].isdigit()
    assert [entry['name'] for entry in now['contexts']] == ['second']
    assert [entry['name'] for entry in again['contexts']] == ['first']


def _data_element_queries(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """From now on, every query of any asyncpg connection that names the table of data elements, each held up for 0.3 s
    so that requests sent together meet. Patched under `fetch`, `fetchrow` and `fetchval`; a cursor's or a prepared
    statement's reads are not seen (the test then fails, having counted none)."""
    read: list[str] = []
    execute = cast('Callable[..., Awaitable[object]]', getattr(asyncpg.Connection, '_execute'))  # noqa: B009

    async def counted(connection: object, query: str, *args: object, **kwargs: object) -> object:
        if 'data_elements' in query:
            read.append(query)
            await asyncio.sleep(0.3)
        return await execute(connection, query, *args, **kwargs)

    monkeypatch.setattr(asyncpg.Connection, '_execute', counted)
    return read


def _answers(client: TestClient, paths: Iterable[str]) -> set[tuple[int, str]]:
    with ThreadPoolExecutor(8) as pool:
        return {(answer.status_code, answer.text) for answer in pool.map(client.get, paths)}


@pytest.mark.parametrize('path', LISTS, ids=LISTS.values())
def test_eight_first_requests_at_once_read_the_data_elements_once_and_later_ones_not_at_all(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    """Given what one first request reads of the data elements, when a service that has not been asked yet gets eight
    reads of a list at once, then they read no more than that one, and a later read reads nothing of them (D31)."""
    del reader
    _ = load_registry_state(database, tmp_path)
    read = _data_element_queries(monkeypatch)
    with running_service() as client:
        _ = answered(client, path)
    alone = len(read)
    assert alone > 0
    read.clear()

    with running_service() as client:
        together = _answers(client, [path] * 8)
        at_once = len(read)
        _ = answered(client, path)

    assert [status for status, _ in together] == [200]
    assert (at_once, len(read)) == (alone, alone)


def test_while_one_list_is_counted_the_others_are_answered_counted_before_or_not(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a count of the schemes that does not end, when the other lists are read, one of them counted before, then
    each is answered in its time, and the schemes once their count ends."""
    del reader
    _ = load_registry_state(database, tmp_path)
    begun, ended = threading.Event(), threading.Event()
    execute = cast('Callable[..., Awaitable[object]]', getattr(asyncpg.Connection, '_execute'))  # noqa: B009

    async def held(connection: object, query: str, *args: object, **kwargs: object) -> object:
        if 'classification_schemes' in query:
            begun.set()
            while not ended.is_set():
                await asyncio.sleep(0.01)
        return await execute(connection, query, *args, **kwargs)

    monkeypatch.setattr(asyncpg.Connection, '_execute', held)
    with running_service() as client, ThreadPoolExecutor(1) as pool:
        _ = answered(client, CONTEXTS)
        schemes = pool.submit(client.get, SCHEMES)
        assert begun.wait(5)
        others = {path: client.get(path).status_code for path in (CONTEXTS, WORKFLOW)}
        ended.set()

        assert others == {CONTEXTS: 200, WORKFLOW: 200}
        assert schemes.result().status_code == 200
