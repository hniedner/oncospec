"""What `oncospec load` derives from an NCIt state's `Maps_To` rows and statuses (A10, #205): the map sets, the
mappings, what is left out, and the concepts that are past use. Synthetic releases of invented codes (maps_support)."""

from typing import TYPE_CHECKING
from typing import Final

import pytest

from oncospec import cli
from oncospec import store
from tests.maps_support import built_release
from tests.maps_support import concept
from tests.maps_support import icdo
from tests.maps_support import load_maps
from tests.maps_support import mapping

if TYPE_CHECKING:
    from pathlib import Path

    import asyncpg

    from tests.store_support import Database


_OTHER_HISTORY_INDEXES: Final = """
select indexdef from pg_indexes
where schemaname = 'state_1' and tablename = 'history' and indexname <> 'history_pkey'
"""


def rows(database: Database, query: str) -> list[tuple[object, ...]]:
    async def fetch(connection: asyncpg.Connection) -> list[tuple[object, ...]]:
        return [tuple(row) for row in await connection.fetch(query)]

    return database.run(fetch)


def test_the_load_stores_the_two_sets_by_concept_code_and_counts_what_it_leaves_out(
    database: Database, tmp_path: Path
) -> None:
    state = built_release(
        tmp_path / 'maps',
        concept(
            'C1000',
            'Thousandth',
            mapping('Invented  Gland', code='invented_site'),
            icdo('Invented growth', '0000/0', relation='Related To', term_type=None),
        ),
        concept(
            'C900',
            'Ninth',
            mapping('Invented gland', code='invented_organ', relation=None),
            icdo('Older growth', '0000/1', version='3.1'),
            icdo('Unversioned growth', '0000/2', version=None),
            mapping('Invented word', terminology='MedDRA', code='1', version='28.0'),
            mapping('Invented other', terminology=None, code='x'),
        ),
    )

    said = load_maps(database, state)

    assert said == []
    assert rows(database, 'select id, target, target_version, rows from state_1.map_sets order by id') == [
        ('ncit-gdc', 'GDC', None, 2),
        ('ncit-icdo3-3.2', 'ICDO3', '3.2', 1),
    ]
    assert rows(
        database,
        'select set_id, position, source_code, target_code, target_name, relation, term_type '
        + 'from state_1.mappings order by set_id, position',
    ) == [
        ('ncit-gdc', 1, 'C900', 'invented_organ', 'Invented gland', None, 'PT'),
        ('ncit-gdc', 2, 'C1000', 'invented_site', 'Invented  Gland', 'Has Synonym', 'PT'),
        ('ncit-icdo3-3.2', 1, 'C1000', '0000/0', 'Invented growth', 'Related To', None),
    ]
    left = rows(database, 'select target, target_version, rows from state_1.maps_left_out order by 1, 2')
    assert left == [('ICDO3', '3.1', 1), ('ICDO3', None, 1), ('MedDRA', '28.0', 1), (None, None, 1)]


def test_the_concepts_past_use_are_stored_with_their_stage(database: Database, tmp_path: Path) -> None:
    state = built_release(
        tmp_path / 'maps',
        concept('C1', 'In use', status='Header_Concept'),
        concept('C2', 'Phased out', status='Deprecated_Concept'),
        concept('C3', 'Obsolete', status='Obsolete_Concept'),
        concept('C4', 'Gone', status='Retired_Concept'),
    )

    _ = load_maps(database, state)

    assert rows(database, 'select code, stage from state_1.past_concepts order by code') == [
        ('C2', 'deprecated'),
        ('C3', 'obsolete'),
        ('C4', 'retired'),
    ]


def test_the_history_is_indexed_by_the_concept_a_merge_went_into(database: Database, tmp_path: Path) -> None:
    _ = load_maps(database, built_release(tmp_path / 'maps', concept('C1', 'One')))

    [(definition,)] = rows(database, _OTHER_HISTORY_INDEXES)
    assert "(document ->> 'reference'::text)" in str(definition)
    assert "'merge'" in str(definition)


def test_one_gdc_version_on_every_row_is_the_sets_version(database: Database, tmp_path: Path) -> None:
    state = built_release(
        tmp_path / 'maps',
        concept('C1', 'One', mapping('Invented a', code='f', version='v9')),
        concept('C2', 'Two', mapping('Invented b', code='f', version='v9')),
    )

    _ = load_maps(database, state)

    assert rows(database, "select target_version from state_1.map_sets where id = 'ncit-gdc'") == [('v9',)]


@pytest.mark.parametrize('second', ['v10', None], ids=['another version', 'no version'])
def test_differing_gdc_versions_stop_the_load_and_leave_nothing(
    database: Database, tmp_path: Path, second: str | None
) -> None:
    state = built_release(
        tmp_path / 'maps',
        concept('C1', 'One', mapping('Invented a', code='f', version='v9')),
        concept('C2', 'Two', mapping('Invented b', code='f', version=second)),
    )

    with pytest.raises(store.StoreError, match='GDC rows of more than one version'):
        _ = load_maps(database, state)

    assert rows(database, "select nspname from pg_namespace where nspname like 'state%'") == []


def test_a_set_without_rows_is_said_at_the_load(
    database: Database, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state = built_release(tmp_path / 'maps', concept('C1', 'One', mapping('Invented a', code='f')))

    assert cli.main(['load', str(state)]) == 0

    assert capsys.readouterr().err == (
        'ncit@26.09d: the map set ncit-icdo3-3.2 has no rows: the release states no mapping to ICDO3 3.2\n'
    )
    assert rows(database, "select rows from state_1.map_sets where id = 'ncit-icdo3-3.2'") == [(0,)]
