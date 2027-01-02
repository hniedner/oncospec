# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of A10, the maps carried in the NCIt release (#205; docs/DECISIONS.md, D51), through the service:
`GET /terminology/maps/{id}@{v}`, `.../maps?source=&target=&targetTerm=&cursor=` and
`GET /terminology/{t}@{v}/concepts/{code}/maps`, and what the list of states says of them. Every code, field and term
is invented (maps_support).

Expected values are literals written by hand; none is computed by the service's code.
"""

from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from urllib.parse import urlencode

import asyncpg
from fastapi.testclient import TestClient
import pytest

from oncospec import cli
from oncospec import service
from oncospec.service import ServiceError
from oncospec.service import create_app
from tests.maps_support import built_release
from tests.maps_support import concept
from tests.maps_support import icdo
from tests.maps_support import load_maps
from tests.maps_support import mapping
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import cursor_holding
from tests.service_support import cursor_of
from tests.service_support import parts_of
from tests.service_support import rows_read
from tests.service_support import sql
from tests.service_support import walk

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from tests.service_support import Reader
    from tests.store_support import Database

GDC: Final = '/terminology/maps/ncit-gdc@26.09d'
ICDO: Final = '/terminology/maps/ncit-icdo3-3.2@26.09d'
STATES: Final = '/platform/states'
STATE: Final = {'terminology': 'ncit', 'version': '26.09d', 'date': 'September 28, 2026'}
LEFT_OUT: Final = [
    {
        'target': 'ICDO3',
        'targetVersion': '3.1',
        'rows': 1,
        'why': 'this version of the terminology is not in the first version',
    },
    {
        'target': 'MedDRA',
        'targetVersion': '28.0',
        'rows': 1,
        'why': 'this terminology is not in the first version',
    },
]

CONCEPTS: Final = (
    concept(
        'C10',
        'Invented Gland Concept',
        mapping('Invented gland', code='invented_site'),
        mapping('Invented gland', code='invented_origin', relation='Related To'),
        icdo('Invented growth', '0000/0', relation=None, term_type=None),
        icdo('Older growth', '0000/0', version='3.1'),
        mapping('Invented word', terminology='MedDRA', code='1', version='28.0'),
    ),
    concept(
        'C20', 'Second Invented Concept', mapping('INVENTED  GLAND', code='invented_site'), status='Retired_Concept'
    ),
    concept('C30', 'Third Invented Concept', mapping('Invented gland duct', code='invented_site')),
    concept('C40', 'Concept without maps'),
    concept('C50', 'Wide Concept', *(mapping(f'Wide value {n:03}', code='wide_field') for n in range(101))),
)


def gdc(code: str, name: str, field: str, term: str, relation: str = 'Has Synonym', **more: object) -> dict[str, Any]:
    stage = {'stage': 'active'} | more
    return {
        'set': 'ncit-gdc',
        'setVersion': '26.09d',
        'target': 'GDC',
        'concept': {'code': code, 'name': name, **stage},
        'targetCode': field,
        'targetName': term,
        'relation': relation,
        'termType': 'PT',
    }


SITE: Final = gdc('C10', 'Invented Gland Concept', 'invented_site', 'Invented gland')
ORIGIN: Final = gdc('C10', 'Invented Gland Concept', 'invented_origin', 'Invented gland', 'Related To')
UPPER: Final = gdc(
    'C20', 'Second Invented Concept', 'invented_site', 'INVENTED  GLAND', stage='retired', status=['Retired_Concept']
)
GROWTH: Final = {
    'set': 'ncit-icdo3-3.2',
    'setVersion': '26.09d',
    'target': 'ICDO3',
    'targetVersion': '3.2',
    'concept': {'code': 'C10', 'name': 'Invented Gland Concept', 'stage': 'active'},
    'targetCode': '0000/0',
    'targetName': 'Invented growth',
}


def found(path: str, **query: str) -> str:
    return f'{path}/maps?{urlencode(query)}'


@pytest.fixture
def release(database: Database, reader: Reader, tmp_path: Path) -> Path:
    del reader
    state = built_release(tmp_path / 'maps', *CONCEPTS)
    _ = load_maps(database, state)
    return state


@pytest.fixture
def client(release: Path) -> Iterator[TestClient]:
    del release
    with TestClient(create_app(), follow_redirects=False) as running:
        yield running


def serving_without(*sets: str) -> TestClient:
    return TestClient(create_app(without_maps=frozenset(sets)), follow_redirects=False)


def test_a_set_says_its_target_its_rows_and_what_is_left_out(client: TestClient) -> None:
    body = answered(client, ICDO)

    assert body['state'] == STATE
    assert body['license']['spdx'] == 'CC-BY-4.0'
    assert body['set'] == {
        'id': 'ncit-icdo3-3.2',
        'version': '26.09d',
        'target': 'ICDO3',
        'targetVersion': '3.2',
        'rows': 1,
    }
    assert body['leftOut'] == LEFT_OUT
    assert answered(client, GDC)['set'] == {'id': 'ncit-gdc', 'version': '26.09d', 'target': 'GDC', 'rows': 105}


def test_each_row_of_both_lists_names_its_set_set_version_target_system_and_target_version(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a release whose GDC rows state a version, then the rows of that set carry it too."""
    del reader
    maps = (mapping('Invented gland', code='invented_site', version='3.1.1'), icdo('Invented growth', '0000/0'))
    state = built_release(tmp_path / 'maps', concept('C10', 'One', *maps), version='26.09e')
    _ = load_maps(database, state, version='26.09e')
    gdc_named = ('ncit-gdc', '26.09e', 'GDC', '3.1.1')
    icdo_named = ('ncit-icdo3-3.2', '26.09e', 'ICDO3', '3.2')

    with TestClient(create_app(), follow_redirects=False) as running:
        paths = (
            '/terminology/maps/ncit-gdc@26.09e/maps?source=C10',
            '/terminology/maps/ncit-icdo3-3.2@26.09e/maps?source=C10',
            '/terminology/ncit@26.09e/concepts/C10/maps',
        )
        rows = [
            [tuple(row.get(name) for name in ('set', 'setVersion', 'target', 'targetVersion')) for row in found]
            for found in (answered(running, path)['maps'] for path in paths)
        ]

    assert rows == [[gdc_named], [icdo_named], [gdc_named, icdo_named]]


@pytest.mark.parametrize('path', [GDC, ICDO], ids=['GDC', 'ICD-O'])
def test_a_set_says_the_release_states_neither_a_value_to_store_nor_whether_letter_case_matters(
    client: TestClient, path: str
) -> None:
    notes = answered(client, path)['notes']

    assert all(isinstance(note, str) for note in notes)
    said = ' '.join(notes).lower()
    assert [word for word in ('store', 'label', 'case') if word not in said] == []


def test_current_names_the_release_it_read(client: TestClient) -> None:
    response = client.get('/terminology/maps/ncit-gdc@current/maps?source=C30')

    assert response.json()['state'] == STATE
    assert response.headers['content-location'] == f'{GDC}/maps?source=C30'


def test_the_maps_of_a_source_code_and_what_a_release_does_not_state_is_absent(client: TestClient) -> None:
    assert answered(client, found(GDC, source='C10'))['maps'] == [SITE, ORIGIN]
    assert answered(client, found(ICDO, source='C10'))['maps'] == [GROWTH]
    assert answered(client, found(ICDO, target='0000/0'))['maps'] == [GROWTH]
    assert answered(client, found(ICDO, source='C30')) | {'state': None, 'license': None} == {
        'state': None,
        'license': None,
        'id': 'ncit-icdo3-3.2',
        'maps': [],
        'total': 0,
        'next': None,
        'nextCursor': None,
    }


def test_a_target_is_a_field_matched_exactly(client: TestClient) -> None:
    assert answered(client, found(GDC, target='invented_origin'))['maps'] == [ORIGIN]
    assert answered(client, found(GDC, target='INVENTED_ORIGIN'))['maps'] == []


def test_a_term_is_one_whole_written_value_whatever_its_letter_case_and_blanks(client: TestClient) -> None:
    """Rows written as the term was typed come first, then the others; a part of a value finds nothing."""
    body = answered(client, found(GDC, targetTerm='  INVENTED gland '))

    assert (body['total'], body['maps']) == (3, [SITE, ORIGIN, UPPER])
    assert answered(client, found(GDC, targetTerm='INVENTED GLAND'))['maps'] == [UPPER, SITE, ORIGIN]
    assert answered(client, found(GDC, targetTerm='Invented'))['maps'] == []
    assert answered(client, found(GDC, targetTerm='Invented gland', target='invented_origin'))['maps'] == [ORIGIN]
    assert answered(client, found(GDC, targetTerm='Invented gland', source='C20'))['maps'] == [UPPER]


def test_a_list_is_walked_a_hundred_at_a_time(client: TestClient) -> None:
    url = found(GDC, target='wide_field')

    maps = walk(client, url, 'maps', 101)

    assert [row['targetName'] for row in maps] == [f'Wide value {n:03}' for n in range(101)]
    first = answered(client, url)
    assert len(first['maps']) == 100
    assert first['next'] == f'{GDC}/maps?target=wide_field&cursor={first["nextCursor"]}'


def test_a_walk_with_the_terms_written_so_first_goes_on_across_pages(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    del reader
    maps = [mapping('SAME', code=f'f{n:03}') for n in range(60)] + [mapping('same', code=f'g{n:03}') for n in range(60)]
    _ = load_maps(database, built_release(tmp_path / 'maps', concept('C1', 'One', *maps)))

    with TestClient(create_app(), follow_redirects=False) as running:
        walked = walk(running, found(GDC, targetTerm='same'), 'maps', 120)

    assert [row['targetCode'] for row in walked] == [f'g{n:03}' for n in range(60)] + [f'f{n:03}' for n in range(60)]


def test_a_cursor_continues_only_the_list_it_was_issued_for(client: TestClient) -> None:
    cursor = cursor_of(client, found(GDC, target='wide_field'))
    other_place = [*parts_of(cursor)[:-1], 9999]

    for url in (
        found(GDC, source='C50', cursor=cursor),
        found(ICDO, target='wide_field', cursor=cursor),
        found(GDC, target='wide_field', cursor=cursor_holding(other_place)),
        f'/terminology/ncit@26.09d/concepts/C50/maps?cursor={cursor}',
    ):
        _ = assert_problem(client.get(url), '/problems/invalid-request')


def test_at_least_one_filter_is_needed(client: TestClient) -> None:
    body = assert_problem(client.get(f'{GDC}/maps'), '/problems/invalid-request')

    assert body['detail'] == 'the list needs source, target or targetTerm'


@pytest.mark.parametrize(
    'url',
    [
        f'{GDC}?term=x',
        f'{GDC}/maps?source=C10&term=x',
        '/terminology/ncit@26.09d/concepts/C10/maps?term=x',
    ],
)
def test_an_unknown_parameter_is_refused_by_name(client: TestClient, url: str) -> None:
    body = assert_problem(client.get(url), '/problems/invalid-request')

    assert body['detail'].startswith('term is not a parameter of this route')


@pytest.mark.parametrize('path', ['ncit-mesh@26.09d', 'ncit-mesh@26.09d/maps?source=C10'])
def test_an_unknown_set_is_unknown(client: TestClient, path: str) -> None:
    body = assert_problem(client.get(f'/terminology/maps/{path}'), '/problems/unknown-map-set')

    assert body['detail'] == 'ncit@26.09d holds no map set ncit-mesh'


def test_an_unloaded_release_is_an_unknown_state(client: TestClient) -> None:
    _ = assert_problem(client.get('/terminology/maps/ncit-gdc@1.0'), '/problems/unknown-state')


def test_a_concepts_maps_are_those_of_every_set(client: TestClient) -> None:
    body = answered(client, '/terminology/ncit@26.09d/concepts/C10/maps')

    assert body['code'] == 'C10'
    assert (body['total'], body['setsWithheld'], body['next']) == (3, False, None)
    assert body['maps'] == [SITE, ORIGIN, GROWTH]
    assert answered(client, '/terminology/ncit@26.09d/concepts/C40/maps')['maps'] == []


def test_a_concepts_maps_are_paged_like_the_other_lists(client: TestClient) -> None:
    url = '/terminology/ncit@26.09d/concepts/C50/maps'

    maps = walk(client, url, 'maps', 101)

    assert [row['targetName'] for row in maps] == [f'Wide value {n:03}' for n in range(101)]


def test_the_maps_of_a_concept_the_release_lacks_are_asked_in_vain(client: TestClient) -> None:
    _ = assert_problem(client.get('/terminology/ncit@26.09d/concepts/C99/maps'), '/problems/unknown-concept')


def test_a_mapping_whose_concept_is_missing_stands_with_its_code_alone(client: TestClient, database: Database) -> None:
    """As after a fault in the store (D49): the row is still listed."""
    sql(database, "delete from state_1.concepts where code = 'C30'")

    body = answered(client, found(GDC, source='C30'))

    assert [row['concept'] for row in body['maps']] == [{'code': 'C30'}]


def test_the_states_name_the_sets_that_are_served_and_what_is_left_out(client: TestClient) -> None:
    [state] = answered(client, STATES)['states']

    assert state['maps'] == [
        {'id': 'ncit-gdc', 'version': '26.09d', 'target': 'GDC', 'rows': 105},
        {'id': 'ncit-icdo3-3.2', 'version': '26.09d', 'target': 'ICDO3', 'targetVersion': '3.2', 'rows': 1},
    ]
    assert state['mapsLeftOut'] == LEFT_OUT
    assert state['setsWithheld'] is False


@pytest.mark.usefixtures('release')
def test_a_reader_of_the_states_or_of_a_withheld_set_learns_that_a_set_is_withheld() -> None:
    with serving_without('ncit-icdo3-3.2') as running:
        [state] = answered(running, STATES)['states']
        refused = assert_problem(running.get(ICDO), '/problems/unknown-map-set')

    assert (state['setsWithheld'], len(state['maps'])) == (True, 1)
    assert 'withholds' in refused['detail']


@pytest.mark.usefixtures('release')
def test_a_withheld_set_is_nowhere_in_the_maps_and_still_in_the_full_view() -> None:
    with serving_without('ncit-icdo3-3.2') as running:
        [state] = answered(running, STATES)['states']
        for url in (ICDO, f'{ICDO}/maps?source=C10'):
            _ = assert_problem(running.get(url), '/problems/unknown-map-set')
        concept_maps = answered(running, '/terminology/ncit@26.09d/concepts/C10/maps')
        full = answered(running, '/terminology/ncit@26.09d/concepts/C10?view=full')['concept']

    assert [each['id'] for each in state['maps']] == ['ncit-gdc']
    assert concept_maps['setsWithheld'] is True
    assert (concept_maps['total'], [row['set'] for row in concept_maps['maps']]) == (2, ['ncit-gdc', 'ncit-gdc'])
    assert 'Invented growth' in [entry['value'] for entry in full['properties']]


@pytest.mark.usefixtures('release')
def test_with_every_set_withheld_a_concept_lists_none() -> None:
    with serving_without('ncit-gdc', 'ncit-icdo3-3.2') as running:
        body = answered(running, '/terminology/ncit@26.09d/concepts/C10/maps')
        [state] = answered(running, STATES)['states']

    assert (body['total'], body['maps'], body['setsWithheld']) == (0, [], True)
    assert state['maps'] == []


def test_a_name_that_is_no_set_refuses_the_start() -> None:
    """A mistyped name would otherwise publish the set it was meant to withhold."""
    with pytest.raises(ServiceError, match=r'ncit-icdo: no such map set; the sets are ncit-gdc, ncit-icdo3-3\.2'):
        _ = create_app(without_maps=frozenset({'ncit-icdo'}))


@pytest.mark.parametrize(
    ('options', 'variable', 'withheld'),
    [
        ([], None, set[str]()),
        (['--without-maps', 'ncit-gdc', '--without-maps', 'ncit-icdo3-3.2'], None, {'ncit-gdc', 'ncit-icdo3-3.2'}),
        ([], 'ncit-gdc, ncit-icdo3-3.2', {'ncit-gdc', 'ncit-icdo3-3.2'}),
        (['--without-maps', 'ncit-gdc'], 'ncit-icdo3-3.2', {'ncit-gdc', 'ncit-icdo3-3.2'}),
        ([], '', set[str]()),
    ],
)
def test_serve_withholds_the_sets_of_its_option_and_of_its_variable(
    monkeypatch: pytest.MonkeyPatch, options: list[str], variable: str | None, withheld: set[str]
) -> None:
    if variable is None:
        monkeypatch.delenv('ONCOSPEC_WITHOUT_MAPS', raising=False)
    else:
        monkeypatch.setenv('ONCOSPEC_WITHOUT_MAPS', variable)
    asked: list[object] = []

    def served(*_args: object, **kwargs: object) -> None:
        asked.append(kwargs['without_maps'])

    monkeypatch.setattr(service, 'serve', served)

    assert cli.main(['serve', *options]) == 0

    assert asked == [frozenset(withheld)]


def test_one_page_costs_the_same_statements_however_many_rows_match(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    urls = (
        found(GDC, source='C30'),
        found(GDC, target='wide_field'),
        '/terminology/ncit@26.09d/concepts/C30/maps',
        '/terminology/ncit@26.09d/concepts/C50/maps',
    )
    _ = [answered(client, url) for url in urls]
    handed = rows_read(monkeypatch)
    statements: list[int] = []
    for url in urls:
        before = len(handed)
        _ = answered(client, url)
        statements.append(len(handed) - before)
        assert max(handed[before:]) <= 101

    assert statements[0] == statements[1]
    assert statements[2] == statements[3]


def test_a_page_reads_a_concepts_document_once_however_many_of_its_rows_it_holds(
    client: TestClient, database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A concept with many rows has a large document (D26): 101 copies of it would be read for one page."""
    stored: list[str] = []
    held = database.run(
        lambda connection: connection.fetchval("select document from state_1.concepts where code='C50'")
    )
    execute = getattr(asyncpg.Connection, '_execute')  # noqa: B009

    async def counted(*args: object, **kwargs: object) -> list[asyncpg.Record]:
        found = await execute(*args, **kwargs)
        stored.extend(value for row in found for value in row if isinstance(value, str))
        return found

    monkeypatch.setattr(asyncpg.Connection, '_execute', counted)

    for url in (found(GDC, source='C50'), '/terminology/ncit@26.09d/concepts/C50/maps'):
        stored.clear()
        maps = answered(client, url)['maps']
        assert {row['concept']['name'] for row in maps} == {'Wide Concept'}
        assert stored.count(held) == 1


def test_no_tag_of_one_release_validates_a_read_of_the_maps_of_another(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given two loaded releases, when a read of `current` or of the first is repeated with its tag after the second is
    made current or against the second, then it is answered in full, from the second."""
    del reader
    rows = mapping('Invented gland', code='invented_site')
    _ = load_maps(database, built_release(tmp_path / 'first', concept('C10', 'One', rows)))
    reads = ('/terminology/maps/ncit-gdc@{}', '/terminology/maps/ncit-gdc@{}/maps?source=C10')
    reads += ('/terminology/ncit@{}/concepts/C10/maps',)

    with TestClient(create_app(), follow_redirects=False) as running:
        before = [running.get(read.format('current')).headers['etag'] for read in reads]
        second = built_release(tmp_path / 'second', concept('C10', 'One', rows), version='26.09e')
        _ = load_maps(database, second, version='26.09e')
        for read, tag in zip(reads, before, strict=True):
            for url in (read.format('current'), read.format('26.09e')):
                answer = running.get(url, headers={'If-None-Match': tag})
                assert (answer.status_code, answer.json()['state']['version']) == (200, '26.09e'), url
            assert running.get(read.format('26.09d'), headers={'If-None-Match': tag}).status_code == 304
