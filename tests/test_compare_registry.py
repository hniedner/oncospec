# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of `scripts/compare_registry.py <export.zip> <cases.txt> <report.json> [--drawn N]` (#33): D6's content
comparison of the loaded registry state with the export it was built from.

The committed caDSR fixture is zipped, built and loaded; each failure the script must detect is shown by changing one
thing in the loaded tables (or the export given to it) and expecting exit 1 with a failure naming it. The expected
figures were counted from the fixture's XML, never read from the builder's output.

The report as these tests read it: `failures`, a list (a failure's form is free; its JSON text holds the pair as
`<id>@<version>`, the store's table, the path as the export's tags joined by `/`, the count or the limit it is
about); `counts`, shaped as the builder's `counted_by_builder`; `sample` and `drawn`, lists of pairs; `coverage`,
each limit with the sampled pairs that show it.

Not seen by these tests: the full export, licensed content beyond the fixture's, a report's wall time.
"""

from dataclasses import dataclass
import hashlib
import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
import zipfile

from defusedxml import ElementTree
import pytest

from oncospec import store
from scripts import compare_registry
from tests.store_support import CADSR_FIXTURE
from tests.store_support import REGISTRY_VERSION
from tests.store_support import build_registry_state
from tests.store_support import snapshot

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    import asyncpg

    from tests.store_support import Database

CASES: Final = CADSR_FIXTURE.parent / 'fixture-ids.txt'
MEMBERS: Final = sorted(CADSR_FIXTURE.glob('*.xml'), key=lambda path: int(path.stem.rsplit('_', 1)[1]))
ELEMENT: Final = '2184756@1'  # untrimmed text in its value domain
DOMAIN: Final = '2184752'  # the value domain of ELEMENT
VALUED: Final = '2984136@1'  # a data element with a repeated valid value
VALUED_DOMAIN: Final = '2984132'  # its value domain
MEANING: Final = '2982985'  # the value meaning of that domain's first permissible value
COMPOUND_MEANING: Final = '6769009'  # holds the compound code of 6762857@1
# Counted from the fixture's XML: 35 rows, 33 pairs, 6931104@1 and 7737858@1 twice; the distinct parts by id and
# version; the permissible values of the 30 distinct value domains and their distinct value meanings; over those
# meanings the lists of another length and the codes without origin or with a colon; the distinct concept uses.
COUNTS: Final[dict[str, Any]] = {
    'rows': 35,
    'distinct_pairs': 33,
    'repeated_pairs': 2,
    'items': {
        'data_elements.jsonl': 33,
        'data_element_concepts.jsonl': 33,
        'value_domains.jsonl': 30,
        'object_classes.jsonl': 30,
        'properties.jsonl': 31,
        'representations.jsonl': 23,
        'conceptual_domains.jsonl': 24,
        'classification_schemes.jsonl': 13,
        'value_meanings.jsonl': 65,
        'permissible_values.jsonl': 65,
    },
    'concept_usage': 278,
    'limits': {'unequal-lists': 4, 'no-origin': 6, 'compound': 33},
}
# Every fixture pair that shows each limit, read from its rows. 6132685@1 holds a CUI form in a value meaning whose
# one-entry origin list says NCI Thesaurus while its two codes leave that list unpaired.
COVERAGE: Final = {
    'repeated-pair': {'6931104@1', '7737858@1'},
    'no-primary': {'2458742@1', '3762375@1'},
    'unequal-lists': {'2007106@3', '2008504@1', '5035838@1', '6132685@1'},
    'no-origin-list': {'2007106@3', '2008504@1'},
    'compound-code': {'6762857@1', '7737858@1'},
    'cui-labelled-ncit': {'6132685@1'},
    'repeated-valid-value': {'2984136@1'},
    'derivation': {'2262145@1'},
    'Superceded': {'2006895@1', '2178126@1'},
    'Superseded': {'11524550@1'},
}


@dataclass(frozen=True)
class Run:
    """One run of the script: its exit code and the report file's text."""

    code: int
    text: str

    @property
    def report(self) -> dict[str, Any]:
        return json.loads(self.text)

    def naming(self, *words: str) -> list[Any]:
        """The failures whose JSON text holds every word."""
        return [
            failure
            for failure in self.report['failures']
            if all(word in json.dumps(failure, ensure_ascii=False) for word in words)
        ]

    def assert_found(self, *words: str) -> None:
        assert self.naming(*words), f'no failure names {words}: {self.report["failures"]}'
        assert self.code == 1


@dataclass(frozen=True)
class Loaded:
    """The fixture loaded into the test's database, and the zip it was built from."""

    database: Database
    directory: Path
    export: Path
    schema: str

    def compare(self, *, cases: Path = CASES, export: Path | None = None, options: Sequence[str] = ()) -> Run:
        report = self.directory / 'report.json'
        code = compare_registry.main([str(export or self.export), str(cases), str(report), *options])
        return Run(code, report.read_text(encoding='utf-8'))

    def change(self, statement: str, *, rows: int = 1) -> None:
        """Run a statement on the loaded state's tables (`{s}` its schema) and demand that it touched `rows` rows
        and left the store holding something else."""

        async def execute(connection: asyncpg.Connection) -> str:
            return await connection.execute(statement.replace('{s}', self.schema))

        before = self.database.run(snapshot)
        status = self.database.run(execute)
        assert int(status.rsplit(' ', 1)[1]) == rows, f'{status}: {statement}'
        assert self.database.run(snapshot) != before, f'nothing changed: {statement}'


@pytest.fixture
def loaded_registry(database: Database, tmp_path: Path) -> Loaded:
    state_dir = build_registry_state(tmp_path / 'registry')
    database.run(lambda connection: store.load(connection, state_dir))
    state = database.run(lambda connection: store.resolve(connection, 'cadsr', REGISTRY_VERSION, kind='registry'))
    assert state is not None
    return Loaded(database, tmp_path, tmp_path / 'registry.zip', state.schema)


def fixture_pairs() -> set[str]:
    return {
        f'{row.findtext("PUBLICID")}@{row.findtext("VERSION")}'
        for member in MEMBERS
        for row in ElementTree.fromstring(member.read_bytes())
    }


def lowest_digests(count: int) -> list[str]:
    return sorted(fixture_pairs(), key=lambda pair: hashlib.sha256(pair.encode()).hexdigest())[:count]


def cases_file(directory: Path, pairs: set[str]) -> Path:
    path = directory / 'cases.txt'
    _ = path.write_text(''.join(f'{pair}  # a case\n' for pair in sorted(pairs)), encoding='utf-8')
    return path


def cases_without(directory: Path, pair: str) -> Path:
    pairs = fixture_pairs()
    assert pair in pairs
    return cases_file(directory, pairs - {pair})


def zipped(path: Path, replaced: dict[str, bytes] | None = None, compression: int = zipfile.ZIP_DEFLATED) -> Path:
    with zipfile.ZipFile(path, 'w', compression) as archive:
        for member in MEMBERS:
            archive.writestr(member.name, (replaced or {}).get(member.name, member.read_bytes()))
    return path


def document_of(table: str, public_id: str, expression: str) -> str:
    """An update of the document of one item."""
    return f"update {{s}}.{table} set document = {expression} where public_id = '{public_id}'"  # noqa: S608


def set_text(table: str, public_id: str, tag: str, text: str) -> str:
    return document_of(table, public_id, f"""jsonb_set(document, '{{{tag}}}', '"{text}"', false)""")


# --- a faithful load -----------------------------------------------------------------------------------------------


def test_a_faithful_load_passes_with_the_counts_of_the_export(loaded_registry: Loaded) -> None:
    """Given the fixture loaded, then exit 0, no failures, and the report's own counts are the figures counted from
    the fixture's XML."""
    run = loaded_registry.compare()

    assert (run.code, run.report['failures']) == (0, [])
    assert run.report.get('counts') == COUNTS


def test_every_case_and_every_drawn_pair_is_sampled(loaded_registry: Loaded) -> None:
    """Given the 33 cases and the default draw, which exceeds them, then the sample is all 33 pairs, each once."""
    run = loaded_registry.compare()

    assert (run.code, run.report['failures']) == (0, [])
    assert sorted(run.report.get('sample', [])) == sorted(fixture_pairs())


def test_the_report_says_which_sampled_pairs_show_each_limit(loaded_registry: Loaded) -> None:
    """Given the fixture's cases, then each limit of the issue is listed with exactly the pairs whose rows show it."""
    run = loaded_registry.compare()

    assert (run.code, run.report['failures']) == (0, [])
    assert {limit: set(pairs) for limit, pairs in run.report.get('coverage', {}).items()} == COVERAGE


@pytest.mark.parametrize('count', [1, 5])
def test_the_drawn_pairs_are_those_with_the_lowest_digests(loaded_registry: Loaded, count: int) -> None:
    """Given one case and `--drawn N`, then the drawn pairs are the N whose SHA-256 of `<id>@<version>` is lowest and
    the sample is those and the case."""
    case = lowest_digests(len(fixture_pairs()))[-1]
    cases = cases_file(loaded_registry.directory, {case})

    run = loaded_registry.compare(cases=cases, options=['--drawn', str(count)])

    assert sorted(run.report.get('drawn', [])) == sorted(lowest_digests(count))
    assert sorted(run.report.get('sample', [])) == sorted([case, *lowest_digests(count)])


def test_a_drawn_pair_is_compared_field_by_field(loaded_registry: Loaded) -> None:
    """Given a changed leaf in the pair of lowest digest, which the cases list omits, when `--drawn 1`, then the
    difference is found."""
    [drawn] = lowest_digests(1)
    loaded_registry.change(set_text('data_elements', drawn.split('@')[0], 'LONGNAME', 'changed'))
    cases = cases_without(loaded_registry.directory, drawn)

    run = loaded_registry.compare(cases=cases, options=['--drawn', '1'])

    run.assert_found(drawn, 'LONGNAME')


# --- every key -----------------------------------------------------------------------------------------------------

_DELETE: Final = "delete from {s}.%s where public_id = '%s'"
_ADD: Final = (
    "insert into {s}.%s (document) select jsonb_set(document, '{%s}', '\"999999999\"') "
    "from {s}.%s where public_id = '%s'"
)


@pytest.mark.parametrize(
    ('statement', 'table', 'pair', 'omitted'),
    [
        pytest.param(_DELETE % ('data_elements', '2004415'), 'data_elements', '2004415@1', '2004415@1', id='element'),
        pytest.param(_DELETE % ('value_meanings', MEANING), 'value_meanings', f'{MEANING}@1', VALUED, id='meaning'),
        pytest.param(
            _ADD % ('data_elements', 'PUBLICID', 'data_elements', '2004415'),
            'data_elements',
            '999999999@1',
            '2004415@1',
            id='element-the-export-lacks',
        ),
    ],
)
def test_an_item_the_store_lacks_or_adds_is_named_though_no_sampled_pair_is_it(
    loaded_registry: Loaded, statement: str, table: str, pair: str, omitted: str
) -> None:
    """Given an item deleted from (or added to) its table, and the data element that reaches it left out of the
    sample, then the failure names the table and the item's pair."""
    loaded_registry.change(statement)

    run = loaded_registry.compare(cases=cases_without(loaded_registry.directory, omitted), options=['--drawn', '0'])

    run.assert_found(table, pair)


# --- field by field ------------------------------------------------------------------------------------------------

_SWAP: Final = f"""
with two as (
    select position, document from {{s}}.permissible_values
    where value_domain_id = '{VALUED_DOMAIN}' order by position limit 2
)
update {{s}}.permissible_values p set document = other.document
from two one join two other on one.position <> other.position
where p.position = one.position
"""  # noqa: S608
_FIRST_VALUE: Final = (
    'delete from {s}.permissible_values where position = (select min(position) from {s}.permissible_values '  # noqa: S608
    f"where value_domain_id = '{VALUED_DOMAIN}')"
)


@pytest.mark.parametrize(
    ('statement', 'rows', 'words'),
    [
        pytest.param(
            set_text('data_elements', '2184756', 'LONGNAME', 'changed'),
            1,
            (ELEMENT, 'LONGNAME'),
            id='leaf-changed',
        ),
        pytest.param(
            set_text('value_domains', DOMAIN, 'LongName', 'changed'),
            1,
            (ELEMENT, 'VALUEDOMAIN/LongName'),
            id='leaf-changed-in-a-part',
        ),
        pytest.param(
            set_text('value_meanings', MEANING, 'VALUEMEANING', 'changed'),
            1,
            (VALUED, 'VALUEDOMAIN/PermissibleValues', 'VALUEMEANING'),
            id='leaf-changed-in-a-value-meaning',
        ),
        pytest.param(
            document_of('data_elements', '2184756', "document - 'CONTEXTVERSION'"),
            1,
            (ELEMENT, 'CONTEXTVERSION'),
            id='leaf-removed',
        ),
        pytest.param(
            document_of('data_elements', '2184756', """document || '{"ORIGIN": "added"}'"""),
            1,
            (ELEMENT, 'ORIGIN'),
            id='leaf-added',
        ),
        pytest.param(_SWAP, 2, (VALUED, 'VALUEDOMAIN/PermissibleValues', 'VALIDVALUE'), id='values-swapped'),
        pytest.param(_FIRST_VALUE, 1, (VALUED, 'VALUEDOMAIN/PermissibleValues'), id='value-deleted'),
    ],
)
def test_a_field_that_differs_is_named_by_pair_and_path(
    loaded_registry: Loaded, statement: str, rows: int, words: tuple[str, ...]
) -> None:
    """Given one difference in what the store holds for a sampled data element, then the failure names its pair and
    the path of the field."""
    loaded_registry.change(statement, rows=rows)

    run = loaded_registry.compare()

    run.assert_found(*words)


def test_trimming_a_text_the_export_writes_with_spaces_is_a_difference(loaded_registry: Loaded) -> None:
    """Given the value domain definition the export ends with a space, stored without it, then it is a failure."""
    tag = 'PreferredDefinition'
    padded = f"public_id = '{DOMAIN}' and document->>'{tag}' like '% '"
    trimmed = f"jsonb_set(document, '{{{tag}}}', to_jsonb(btrim(document->>'{tag}')))"
    loaded_registry.change(f'update {{s}}.value_domains set document = {trimmed} where {padded}')  # noqa: S608

    run = loaded_registry.compare()

    run.assert_found(ELEMENT, f'VALUEDOMAIN/{tag}')


@pytest.mark.parametrize('which', [0, 1], ids=['first-row', 'second-row'])
def test_rows_of_a_repeated_pair_that_differ_are_named(loaded_registry: Loaded, which: int) -> None:
    """Given an export whose two rows of 6931104@1 differ in one leaf (whichever row it is), then a failure names the
    pair and the leaf."""
    marker = b'<PUBLICID>6931104</PUBLICID>'
    holders = [member for member in MEMBERS if marker in member.read_bytes()]
    assert len(holders) == 2
    text = holders[which].read_bytes()
    start = text.index(b'<LONGNAME>', text.index(marker)) + len(b'<LONGNAME>')
    assert start < text.index(b'</DataElement>', text.index(marker))
    export = zipped(
        loaded_registry.directory / 'altered.zip', {holders[which].name: text[:start] + b'X' + text[start:]}
    )

    run = loaded_registry.compare(export=export)

    run.assert_found('6931104@1', 'LONGNAME')


# --- derived content and counts ------------------------------------------------------------------------------------

_ONE_USE: Final = 'ctid = (select min(ctid) from {s}.concept_usage)'
_ADD_USE: Final = (
    "insert into {s}.concept_usage (document) select jsonb_set(document, '{code}', '\"C999999999\"') "
    + f'from {{s}}.concept_usage where {_ONE_USE}'
)
_FLIP_NCIT: Final = (
    "update {s}.concept_usage set document = jsonb_set(document, '{ncit}', to_jsonb(not ncit)) " + f'where {_ONE_USE}'  # noqa: S608
)


@pytest.mark.parametrize(
    'statement',
    [
        pytest.param(f'delete from {{s}}.concept_usage where {_ONE_USE}', id='deleted'),  # noqa: S608
        pytest.param(_ADD_USE, id='added'),
        pytest.param(_FLIP_NCIT, id='ncit-flipped'),
    ],
)
def test_concept_usage_that_is_not_the_exports_is_a_failure(loaded_registry: Loaded, statement: str) -> None:
    """Given one concept use deleted, added or with `ncit` flipped, then a failure names concept usage."""
    loaded_registry.change(statement)

    run = loaded_registry.compare()

    run.assert_found('concept_usage')


def test_a_reading_of_a_value_meanings_concept_lists_that_differs_is_named(loaded_registry: Loaded) -> None:
    """Given the compound code's limit removed from what the builder parsed, then the failure names the value
    meaning and `parsed_by_builder`."""
    loaded_registry.change(
        document_of('value_meanings', COMPOUND_MEANING, "document #- '{parsed_by_builder,concepts,1,limits}'")
        + " and document->'parsed_by_builder'->'concepts'->1 ? 'limits'"
    )

    run = loaded_registry.compare()

    run.assert_found(f'{COMPOUND_MEANING}@1', 'parsed_by_builder')


@pytest.mark.parametrize(
    ('path', 'wrong', 'name'),
    [('rows', 36, 'rows'), ('limits,compound', 34, 'compound'), ('concept_usage', 279, 'concept_usage')],
)
def test_a_count_of_the_builder_that_the_export_does_not_bear_out_is_named(
    loaded_registry: Loaded, path: str, wrong: int, name: str
) -> None:
    """Given one of `counted_by_builder` changed in the store, then the failure names the count and the figure."""
    loaded_registry.change(
        f"update {{s}}.export set document = jsonb_set(document, '{{counted_by_builder,{path}}}', '{wrong}', false)"  # noqa: S608
    )

    run = loaded_registry.compare()

    run.assert_found(name, str(wrong))


# --- identity ------------------------------------------------------------------------------------------------------


def test_the_same_members_in_another_zip_are_not_the_states_source(loaded_registry: Loaded) -> None:
    """Given the members zipped uncompressed, so the same content in other bytes, then a failure names the source."""
    export = zipped(loaded_registry.directory / 'stored.zip', compression=zipfile.ZIP_STORED)

    run = loaded_registry.compare(export=export)

    run.assert_found('source')


@pytest.mark.parametrize(('field', 'value'), [('sha256', f'"{"0" * 64}"'), ('bytes', '1')])
def test_a_manifest_that_records_another_source_is_a_failure(loaded_registry: Loaded, field: str, value: str) -> None:
    """Given the loaded manifest's source digest or size changed, then a failure names the source and the field."""
    loaded_registry.change(
        f"update oncospec.states set manifest = jsonb_set(manifest, '{{source,{field}}}', '{value}', false)"  # noqa: S608
    )

    run = loaded_registry.compare()

    run.assert_found('source', field)


@pytest.mark.parametrize(('field', 'value'), [('sha256', f'"{"0" * 64}"'), ('bytes', '1')])
def test_a_member_record_that_differs_from_the_export_is_named(loaded_registry: Loaded, field: str, value: str) -> None:
    """Given the store's record of the first member's digest or size changed, then a failure names the member."""
    loaded_registry.change(
        f"update {{s}}.export set document = jsonb_set(document, '{{members,0,{field}}}', '{value}', false)"  # noqa: S608
    )

    run = loaded_registry.compare()

    run.assert_found(MEMBERS[0].name)


def test_an_export_whose_state_is_not_loaded_stops_the_run(database: Database, tmp_path: Path) -> None:
    """Given an empty database, when the fixture's zip is compared, then the run stops with a message naming the
    state it looked for."""
    del database
    export = zipped(tmp_path / 'export.zip')

    with pytest.raises(SystemExit) as stopped:
        _ = compare_registry.main([str(export), str(CASES), str(tmp_path / 'report.json')])

    assert f'cadsr@{REGISTRY_VERSION}' in str(stopped.value.code)


# --- coverage and the report's content -----------------------------------------------------------------------------


@pytest.mark.parametrize(('pair', 'limit'), [('2262145@1', 'derivation'), ('11524550@1', 'Superseded')])
def test_a_limit_no_sampled_pair_shows_is_a_failure(loaded_registry: Loaded, pair: str, limit: str) -> None:
    """Given a faithful load and the cases without the only pair that shows a limit, and nothing drawn, then the one
    failure names that limit."""
    cases = cases_without(loaded_registry.directory, pair)

    run = loaded_registry.compare(cases=cases, options=['--drawn', '0'])

    run.assert_found(limit)
    assert len(run.report['failures']) == 1, run.report['failures']


_SENTINEL_USE: Final = """
update {s}.concept_usage set document = jsonb_set(document, '{code}', '"SENTINEL-CODE"')
where ctid = (select min(ctid) from {s}.concept_usage where code = 'C25488' and data_element_id = '2184756')
"""


def test_the_report_holds_no_text_of_the_export_or_of_the_store(loaded_registry: Loaded) -> None:
    """Given differences in a leaf, a value meaning, a concept use and a parsed reading, then the report names them
    and holds neither the export's text nor the store's."""
    loaded_registry.change(set_text('data_elements', '2184756', 'LONGNAME', 'SENTINEL-ELEMENT'))
    loaded_registry.change(set_text('value_meanings', MEANING, 'VALUEMEANING', 'SENTINEL-MEANING'))
    loaded_registry.change(_SENTINEL_USE)
    loaded_registry.change(
        document_of(
            'value_meanings',
            COMPOUND_MEANING,
            """jsonb_set(document, '{parsed_by_builder,concepts,0,code}', '"SENTINEL-PARSED"', false)""",
        )
    )

    run = loaded_registry.compare()

    run.assert_found(ELEMENT, 'LONGNAME')
    texts = ('Modified Dose Cycle Number', 'Stable Disease', 'C25488', 'C29848')
    sentinels = ('SENTINEL-ELEMENT', 'SENTINEL-MEANING', 'SENTINEL-CODE', 'SENTINEL-PARSED')
    assert [text for text in (*texts, *sentinels) if text in run.text] == []
