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
import re
from types import SimpleNamespace
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
import zipfile

from defusedxml import ElementTree
import pytest

from oncospec import cadsr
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
# Counted from the fixture's XML: 38 rows, 36 pairs, 6931104@1 and 7737858@1 twice; the distinct parts by id and
# version; the permissible values of the 31 distinct value domains and their distinct value meanings; over those
# meanings the lists of another length and the codes without origin or with a colon; the distinct concept uses.
COUNTS: Final[dict[str, Any]] = {
    'rows': 38,
    'distinct_pairs': 36,
    'repeated_pairs': 2,
    'items': {
        'data_elements.jsonl': 36,
        'data_element_concepts.jsonl': 36,
        'value_domains.jsonl': 31,
        'object_classes.jsonl': 33,
        'properties.jsonl': 33,
        'representations.jsonl': 24,
        'conceptual_domains.jsonl': 24,
        'classification_schemes.jsonl': 15,
        'value_meanings.jsonl': 110,
        'permissible_values.jsonl': 112,
    },
    'concept_usage': 457,
    'limits': {'unequal-lists': 4, 'no-origin': 4, 'compound': 33, 'other-source': 1},
}
ITEM_TABLES: Final = tuple(
    name.removesuffix('.jsonl') for name in COUNTS['items'] if not name.startswith('permissible')
)
# Every fixture pair that shows each limit, read from its rows. No limit is named for a CUI-form code labelled NCI
# Thesaurus by place: the script's cases do not include it.
COVERAGE: Final = {
    'repeated-pair': {'6931104@1', '7737858@1'},
    'no-primary': {'2458742@1', '3762375@1'},
    'unequal-lists': {'2007106@3', '2008504@1', '5035838@1', '6132685@1'},
    'no-origin-list': {'2007106@3', '2008504@1'},
    'compound-code': {'6762857@1', '7737858@1'},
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


def first_pair_in_file_order() -> str:
    row = ElementTree.fromstring(MEMBERS[0].read_bytes())[0]
    return f'{row.findtext("PUBLICID")}@{row.findtext("VERSION")}'


def spliced(public_id: str, anchors: tuple[bytes, ...], text: bytes, *, replacing: bytes = b'') -> dict[str, bytes]:
    """The member holding the row of `public_id`, altered: in that row, after the anchors found one after another,
    `replacing` (which must stand there) gives way to `text`."""
    marker = f'<PUBLICID>{public_id}</PUBLICID>'.encode()
    [member] = [each for each in MEMBERS if marker in each.read_bytes()]
    data = member.read_bytes()
    found = data.index(marker)
    start, end = data.rindex(b'<DataElement ', 0, found), data.index(b'</DataElement>', found)
    for anchor in anchors:
        start = data.index(anchor, start, end) + len(anchor)
    assert data[start : start + len(replacing)] == replacing
    return {member.name: data[:start] + text + data[start + len(replacing) :]}


def adopted(loaded: Loaded, replaced: dict[str, bytes]) -> Path:
    """The members zipped with `replaced`, and the store's record of its source and members rewritten to match, so
    that identity says nothing and every failure is about content."""
    export = zipped(loaded.directory / 'adopted.zip', replaced)
    data = export.read_bytes()
    source = f'{{"name": "{export.name}", "bytes": {len(data)}, "sha256": "{hashlib.sha256(data).hexdigest()}"}}'
    loaded.change(f"update oncospec.states set manifest = jsonb_set(manifest, '{{source}}', '{source}')")  # noqa: S608
    for place, member in enumerate(MEMBERS):
        if member.name in replaced:
            held = replaced[member.name]
            record = json.dumps({'name': member.name, 'bytes': len(held), 'sha256': hashlib.sha256(held).hexdigest()})
            loaded.change(f"update {{s}}.export set document = jsonb_set(document, '{{members,{place}}}', '{record}')")  # noqa: S608
    return export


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


def test_every_case_is_sampled(loaded_registry: Loaded) -> None:
    """Given the 36 pairs as cases, then the sample is all 36 pairs, each once."""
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
    the sample is those and the case, though the case is the export's first pair, drawn until lower ones are read."""
    case = first_pair_in_file_order()
    assert case not in lowest_digests(count)
    cases = cases_file(loaded_registry.directory, {case})

    run = loaded_registry.compare(cases=cases, options=['--drawn', str(count)])

    assert run.report.get('drawn') == lowest_digests(count)  # lowest digest first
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


_HELD_TWICE: Final = f"""
update {{s}}.permissible_values set document = document || '{{"VALUEMEANING": "held twice"}}'
where position = (
    select min(position) from {{s}}.permissible_values where value_domain_id = '{VALUED_DOMAIN}'
)
"""  # noqa: S608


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
        pytest.param(
            document_of('value_domains', DOMAIN, "jsonb_set(document, '{MaximumLength}', '3', false)"),
            1,
            (ELEMENT, 'VALUEDOMAIN/MaximumLength'),
            id='text-stored-as-a-number-in-a-part',
        ),
        pytest.param(
            document_of('data_elements', '2184756', "jsonb_set(document, '{CONTEXTVERSION}', '2.31', false)"),
            1,
            (ELEMENT, 'CONTEXTVERSION'),
            id='text-stored-as-a-number',
        ),
        pytest.param(
            document_of('data_elements', '2184756', """document || '{"EMPTYLIST": []}'"""),
            1,
            (ELEMENT, 'EMPTYLIST'),
            id='empty-list-added',
        ),
        pytest.param(
            document_of('value_domains', DOMAIN, """document || '{"EMPTYOBJECT": {}}'"""),
            1,
            (ELEMENT, 'VALUEDOMAIN/EMPTYOBJECT'),
            id='empty-object-added-to-a-part',
        ),
        pytest.param(
            _HELD_TWICE, 1, (VALUED, 'VALUEDOMAIN/PermissibleValues', 'VALUEMEANING'), id='meaning-in-a-value'
        ),
        pytest.param(
            document_of('value_domains', VALUED_DOMAIN, """document || '{"PermissibleValues": ["held twice"]}'"""),
            1,
            (VALUED, 'VALUEDOMAIN/PermissibleValues'),
            id='values-in-a-value-domain-row',
        ),
        pytest.param(
            f"delete from {{s}}.value_meanings where public_id = '{MEANING}'",  # noqa: S608
            1,
            (VALUED, 'VALUEDOMAIN/PermissibleValues', 'VALUEMEANING'),
            id='value-meaning-row-deleted',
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


_ELEMENT_SAYS: Final = f'data element {ELEMENT}: '
_VALUED_SAYS: Final = f'data element {VALUED}: /VALUEDOMAIN/PermissibleValues'


def keys_added(count: int) -> str:
    """An update giving ELEMENT `count` leaves the export lacks, `N01` onwards."""
    added = json.dumps({f'N{number:02}': 'x' for number in range(1, count + 1)})
    return document_of('data_elements', '2184756', f"document || '{added}'")


def only_in_store(path: str) -> str:
    return f'{_ELEMENT_SAYS}{path} is in the store, not in the export'


@pytest.mark.parametrize(
    ('statement', 'failures'),
    [
        pytest.param(
            set_text('data_elements', '2184756', 'LONGNAME', 'changed'),
            [f'{_ELEMENT_SAYS}/LONGNAME has another text in the store'],
            id='another-text',
        ),
        pytest.param(
            document_of('data_elements', '2184756', "document - 'CONTEXTVERSION'"),
            [f'{_ELEMENT_SAYS}/CONTEXTVERSION is missing from the store'],
            id='missing',
        ),
        pytest.param(
            document_of('data_elements', '2184756', """document || '{"ORIGIN": "added"}'"""),
            [only_in_store('/ORIGIN')],
            id='only-in-the-store',
        ),
        pytest.param(
            document_of('value_domains', DOMAIN, "jsonb_set(document, '{MaximumLength}', '3', false)"),
            [
                f'{_ELEMENT_SAYS}/VALUEDOMAIN/MaximumLength is missing from the store',
                only_in_store('/VALUEDOMAIN/MaximumLength#int'),
            ],
            id='a-number-is-marked',
        ),
        pytest.param(
            document_of('data_elements', '2184756', """document || '{"X": {"PublicId": "1", "Version": "1"}}'"""),
            [only_in_store('/X/PublicId'), only_in_store('/X/Version')],
            id='a-key-under-a-tag-that-is-no-part-stays',
        ),
        pytest.param(keys_added(20), [only_in_store(f'/N{number:02}') for number in range(1, 21)], id='twenty-paths'),
        pytest.param(
            keys_added(21),
            [only_in_store(f'/N{number:02}') for number in range(1, 21)] + [f'{_ELEMENT_SAYS}1 more paths differ'],
            id='twenty-one-paths',
        ),
    ],
)
def test_a_field_failure_says_how_the_store_differs(
    loaded_registry: Loaded, statement: str, failures: list[str]
) -> None:
    """Given a difference in a sampled data element, then the failures are these, in path order, at most 20 paths and
    then how many more."""
    loaded_registry.change(statement)

    run = loaded_registry.compare()

    assert run.report['failures'] == failures


@pytest.mark.parametrize(
    ('statement', 'path'),
    [
        pytest.param('HELD_TWICE', '/0/VALUEMEANING#permissible-value', id='a-value-meaning-field-in-a-value-row'),
        pytest.param('VALUES_IN_DOMAIN', '#value-domain/0', id='values-in-a-value-domain-row'),
    ],
)
def test_a_field_the_reassembly_would_overwrite_is_named_with_where_it_stood(
    loaded_registry: Loaded, statement: str, path: str
) -> None:
    """Given a row holding a field that another row supplies, then the one failure names it, marked with its row."""
    held = document_of('value_domains', VALUED_DOMAIN, """document || '{"PermissibleValues": ["held twice"]}'""")
    loaded_registry.change(_HELD_TWICE if statement == 'HELD_TWICE' else held)

    run = loaded_registry.compare()

    assert run.report['failures'] == [f'{_VALUED_SAYS}{path} is in the store, not in the export']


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


# --- content the store cannot hold ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('anchors', 'text', 'held'),
    [
        pytest.param((b'<LONGNAME',), b' extra="STRAY"', 'an attribute', id='attribute-on-an-inner-element'),
        pytest.param((b'<LONGNAME',), b' num="STRAY"', 'an attribute', id='num-on-an-inner-element'),
        pytest.param((b'<VALUEDOMAIN>',), b'STRAY', 'text beside elements', id='text-beside-child-elements'),
        pytest.param(
            (b'</LONGNAME>',), b'<ONE>STRAY<TWO/></ONE>', 'text beside elements', id='text-beside-a-single-child'
        ),
        pytest.param((b'</LONGNAME>',), b'STRAY', 'text after an element', id='text-between-siblings'),
        pytest.param(
            (b'<LONGNAME',),
            b' extra="STRAY">STRAY<STRAY/',
            'an attribute, text after an element, text beside elements',
            id='three-kinds',
        ),
    ],
)
def test_content_no_state_can_hold_is_named_though_its_row_is_not_sampled(
    loaded_registry: Loaded, anchors: tuple[bytes, ...], text: bytes, held: str
) -> None:
    """Given an export with content beyond elements and their texts in the row of a pair neither listed nor drawn,
    then the one failure names the pair and the kinds of content, without the content."""
    export = adopted(loaded_registry, spliced('2004415', anchors, text))
    cases = cases_without(loaded_registry.directory, '2004415@1')

    run = loaded_registry.compare(cases=cases, export=export, options=['--drawn', '0'])

    assert run.report['failures'] == [f'data element 2004415@1: holds {held}, which no state can hold']
    assert run.code == 1
    assert 'STRAY' not in run.text


def test_an_element_that_is_no_row_among_the_rows_names_its_member(loaded_registry: Loaded) -> None:
    """Given a member with another element beside its `DataElement` rows, then a failure names the member."""
    member = MEMBERS[0]
    data = member.read_bytes()
    place = data.index(b'<DataElement ')
    export = adopted(loaded_registry, {member.name: data[:place] + b'<Other>STRAY</Other>' + data[place:]})

    run = loaded_registry.compare(export=export)

    assert run.report['failures'] == [f'{member.name}: a Other among the rows']
    assert 'STRAY' not in run.text


@pytest.mark.parametrize(
    ('public_id', 'anchors', 'empty'),
    [
        pytest.param('2984136', (b'<PermissibleValues>',), b'<PermissibleValues_ITEM/>', id='permissible-value'),
        pytest.param('2184756', (b'<ObjectClass>', b'<ConceptDetails>'), b'<ConceptDetails_ITEM/>', id='concept'),
    ],
)
def test_a_list_item_that_holds_nothing_changes_nothing(
    loaded_registry: Loaded, public_id: str, anchors: tuple[bytes, ...], empty: bytes
) -> None:
    """Given an export with an empty item first in a list of a sampled pair, then nothing but identity differs: the
    items are numbered among those that hold a leaf, and an item without a code is no concept use."""
    export = adopted(loaded_registry, spliced(public_id, anchors, empty))

    run = loaded_registry.compare(export=export)

    assert (run.code, run.report['failures']) == (0, [])


# --- derived content and counts ------------------------------------------------------------------------------------

_ONE_USE: Final = (  # one use by ELEMENT
    "ctid = (select min(ctid) from {s}.concept_usage where data_element_id = '2184756' and code = 'C25488')"
)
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
    """Given one concept use deleted, added or with `ncit` flipped, then a failure names concept usage and the data
    element."""
    loaded_registry.change(statement)

    run = loaded_registry.compare()

    run.assert_found('concept_usage', ELEMENT)


_OTHER_ORIGIN: Final = """
update {s}.concept_usage set document = document || '{"origin": "Another origin", "ncit": NCIT}'
where data_element_id = '2184756' and role = 'object class'
"""


@pytest.mark.parametrize('ncit', [True, False])
def test_a_structured_concept_is_checked_against_ncit_only_with_the_ncit_origin(
    loaded_registry: Loaded, ncit: bool
) -> None:
    """Given an `NCI_CONCEPT_CODE` concept whose origin, in the export and in the store's use of it, is another one,
    then the use marked `ncit` is a concept usage failure and the use not so marked is none."""
    anchors = (b'<ObjectClass>', b'<ORIGIN>')
    export = adopted(loaded_registry, spliced('2184756', anchors, b'Another origin', replacing=b'NCI Thesaurus'))
    loaded_registry.change(_OTHER_ORIGIN.replace('NCIT', 'true' if ncit else 'false'))

    run = loaded_registry.compare(export=export)

    assert bool(run.naming('concept_usage', ELEMENT)) is ncit, run.report['failures']


OTHER_SOURCE_PAIR: Final = '16318830@1'  # its object class holds C86041, of NCI Thesaurus by its origin and CTCAE_CODE


@pytest.mark.parametrize(
    'change',
    ["(document - 'limits') || '{\"ncit\": false}'", "document - 'limits'"],
    ids=['as before D4 was corrected', 'without its limit'],
)
def test_a_reference_of_another_source_is_ncit_by_its_origin_and_named(loaded_registry: Loaded, change: str) -> None:
    """Given a use whose origin is NCI Thesaurus and whose source is another, when the store says it is none, or leaves
    out its limit, then a failure names concept usage and the data element."""
    loaded_registry.change(
        f"update {{s}}.concept_usage set document = {change} where code = 'C86041'"  # noqa: S608 - a test's own text
    )

    run = loaded_registry.compare()

    assert run.naming('concept_usage', OTHER_SOURCE_PAIR)


STANDALONE_PAIR: Final = '6762857@1'  # no other data element has its property, representation or meanings


@dataclass(frozen=True)
class Form:
    """A concept of `STANDALONE_PAIR` whose code `replaced` the export writes as `written`: D4's line for it, and the
    update that turns that line back into the one read without the standalone-code test."""

    role: str
    replaced: str
    written: str
    code: str
    ncit: bool
    limits: list[str]
    reverted: str
    source: str = 'NCI_CONCEPT_CODE'


FORMS: Final = [
    pytest.param(
        Form('property', 'C25150', 'C25150 ', 'C25150', True, [], """jsonb_set(document, '{code}', '"C25150 "')"""),
        id='padded',
    ),
    pytest.param(
        Form(
            'property',
            'C25150',
            'C25150',
            'C25150',
            True,
            ['other-source'],
            "document - 'limits'",
            source='RADLEX_CODE',
        ),
        id='of-another-source',
    ),
    pytest.param(
        Form('property', 'C25150', 'C25150', 'C25150', True, ['other-source'], "document - 'limits'", source=''),
        id='of-no-source',
    ),
    pytest.param(
        Form(
            'property',
            'C15220',
            'C45255::24',
            'C45255::24',
            False,
            ['compound'],
            """(document - 'limits') || '{"ncit": true}'""",
        ),
        id='compound',
    ),
    pytest.param(
        Form(
            'property',
            'C15220',
            'C45255::24',
            'C45255::24',
            False,
            ['compound'],
            """document || '{"limits": ["compound", "other-source"]}'""",
            source='CTCAE_CODE',
        ),
        id='compound-of-another-source',
    ),
    pytest.param(
        Form(
            'representation',
            'C25712',
            'Exemption',
            'Exemption',
            False,
            [],
            """jsonb_set(document, '{ncit}', 'true')""",
        ),
        id='free-text',
    ),
    pytest.param(
        Form(
            'value meaning',
            'C61583',
            'Exemption',
            'Exemption',
            False,
            [],
            """jsonb_set(document, '{ncit}', 'true')""",
        ),
        id='value-meaning-free-text',
    ),
]


def load_with_form(database: Database, directory: Path, form: Form) -> Loaded:
    """The fixture with the form's code written into the row of `STANDALONE_PAIR`, built by the builder and loaded;
    the store must hold D4's line for it, so that the comparison is asked about that line."""
    public_id = STANDALONE_PAIR.split('@')[0]
    [(member, start, end)] = rows_of(public_id)
    data = member.read_bytes()
    # a value meaning's code stands among others in one list, a structured concept's alone in its element
    around = '{}' if form.role == 'value meaning' else '<PREFERRED_NAME>{}</PREFERRED_NAME>'
    old, new = (around.format(code).encode() for code in (form.replaced, form.written))
    assert data[start:end].count(old) == 1
    before, after = data[start:end].split(old)
    if form.source != 'NCI_CONCEPT_CODE':  # the source of the same concept, which follows its code
        after = after.replace(b'>NCI_CONCEPT_CODE<', f'>{form.source}<'.encode(), 1)
    export = zipped(directory / 'form.zip', {member.name: data[:start] + before + new + after + data[end:]})
    state_dir = directory / 'form-state'
    cadsr.build(export, state_dir)
    database.run(lambda connection: store.load(connection, state_dir))
    state = database.run(lambda connection: store.resolve(connection, 'cadsr', REGISTRY_VERSION, kind='registry'))
    assert state is not None

    async def lines(connection: asyncpg.Connection) -> list[str]:
        query = f'select document::text from {state.schema}.concept_usage where data_element_id = $1'  # noqa: S608
        return [row[0] for row in await connection.fetch(query, public_id)]

    held = [json.loads(each) for each in database.run(lines)]
    read = [(each['code'], each['ncit'], each.get('limits', [])) for each in held if each['role'] == form.role]
    assert (form.code, form.ncit, form.limits) in read, f'the builder does not read the {form.role} code by D4: {read}'
    return Loaded(database, directory, export, state.schema)


@pytest.mark.parametrize('form', FORMS)
def test_a_code_read_by_the_standalone_rule_is_no_failure(database: Database, tmp_path: Path, form: Form) -> None:
    """Given an export whose structured concept has a padded, compound or free-text code, or a source that is another
    (not CTCAE alone) or none, or whose value meaning has a free-text code, and the store built from it, then there is
    no failure, and a compound code is counted among the compound ones, never among the references of another source."""
    loaded = load_with_form(database, tmp_path, form)

    run = loaded.compare()

    assert (run.code, run.report['failures']) == (0, [])
    assert run.report['counts']['limits']['compound'] == COUNTS['limits']['compound'] + form.limits.count('compound')
    others = COUNTS['limits']['other-source'] + form.limits.count('other-source')
    assert run.report['counts']['limits']['other-source'] == others


@pytest.mark.parametrize('form', FORMS)
def test_a_use_read_without_the_standalone_rule_is_a_failure(database: Database, tmp_path: Path, form: Form) -> None:
    """Given the store's line for such a concept turned back into the untrimmed code, into an NCIt reference, or into
    one without its limit, then a failure names concept usage and the data element."""
    loaded = load_with_form(database, tmp_path, form)
    loaded.change(
        f'update {{s}}.concept_usage set document = {form.reverted} '  # noqa: S608
        + f"where data_element_id = '{STANDALONE_PAIR.split('@')[0]}' and code = '{form.code}'"
    )

    run = loaded.compare()

    run.assert_found('concept_usage', STANDALONE_PAIR)


@pytest.mark.parametrize(
    ('table', 'order', 'said'),
    [
        ('concept_usage', 'ctid', 'count concept_usage: the table holds 458 rows, the export 457'),
        ('permissible_values', 'position', 'count permissible_values: the table holds 113 rows, the export 112'),
    ],
    ids=['usage', 'value'],
)
def test_a_row_held_twice_is_a_count_failure_and_no_key_failure(
    loaded_registry: Loaded, table: str, order: str, said: str
) -> None:
    """Given one line of a table without keys inserted a second time, then a failure names the table's count and none
    reports an item as missing or extra."""
    loaded_registry.change(
        f'insert into {{s}}.{table} (document) select document from {{s}}.{table} order by {order} limit 1'  # noqa: S608
    )

    run = loaded_registry.compare()

    assert said in run.report['failures']
    assert run.code == 1
    keyed = [failure for failure in run.report['failures'] if str(failure).split(':')[0] in ITEM_TABLES]
    assert keyed == []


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
    ('change', 'said'),
    [
        pytest.param(
            """jsonb_set(document, '{counted_by_builder,rows}', '39', false)""",
            'count rows: the builder counted 39, the export holds 38',
            id='rows',
        ),
        pytest.param(
            """jsonb_set(document, '{counted_by_builder,limits,compound}', '34', false)""",
            'count limits.compound: the builder counted 34, the export holds 33',
            id='compound',
        ),
        pytest.param(
            """jsonb_set(document, '{counted_by_builder,limits,other-source}', '0', false)""",
            'count limits.other-source: the builder counted 0, the export holds 1',
            id='other-source',
        ),
        pytest.param(
            """jsonb_set(document, '{counted_by_builder,concept_usage}', '458', false)""",
            'count concept_usage: the builder counted 458, the export holds 457',
            id='concept-usage',
        ),
        pytest.param(
            """jsonb_set(document, '{counted_by_builder,extra}', '1')""",
            'count extra: the builder counted 1, the export holds None',
            id='a-count-the-export-has-not',
        ),
        pytest.param(
            """document #- '{counted_by_builder,rows}'""",
            'count rows: the builder counted None, the export holds 38',
            id='a-count-the-builder-lacks',
        ),
    ],
)
def test_a_count_of_the_builder_that_the_export_does_not_bear_out_is_named(
    loaded_registry: Loaded, change: str, said: str
) -> None:
    """Given one of `counted_by_builder` changed, added or removed in the store, then the one failure names the count
    and both figures."""
    loaded_registry.change(f'update {{s}}.export set document = {change}')  # noqa: S608

    run = loaded_registry.compare()

    assert run.report['failures'] == [said]
    assert run.code == 1


# --- identity ------------------------------------------------------------------------------------------------------


def test_the_same_members_in_another_zip_are_not_the_states_source(loaded_registry: Loaded) -> None:
    """Given the members zipped uncompressed, so the same content in other bytes, then a failure names the source."""
    export = zipped(loaded_registry.directory / 'stored.zip', compression=zipfile.ZIP_STORED)

    run = loaded_registry.compare(export=export)

    run.assert_found('source')


@pytest.mark.parametrize(('field', 'value'), [('sha256', f'"{"0" * 64}"'), ('bytes', '1')])
def test_a_manifest_that_records_another_source_is_a_failure(loaded_registry: Loaded, field: str, value: str) -> None:
    """Given the loaded manifest's source digest or size changed, then the failure says both figures."""
    data = loaded_registry.export.read_bytes()
    held = {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}[field]
    loaded_registry.change(
        f"update oncospec.states set manifest = jsonb_set(manifest, '{{source,{field}}}', '{value}', false)"  # noqa: S608
    )

    run = loaded_registry.compare()

    said = f'source: the loaded state was built from a zip whose {field} is {value.strip(chr(34))}, not {held}'
    assert run.report['failures'] == [said]
    assert run.code == 1


@pytest.mark.parametrize(('field', 'value'), [('sha256', f'"{"0" * 64}"'), ('bytes', '1')])
def test_a_member_record_that_differs_from_the_export_is_named(loaded_registry: Loaded, field: str, value: str) -> None:
    """Given the store's record of the first member's digest or size changed, then a failure names the member."""
    loaded_registry.change(
        f"update {{s}}.export set document = jsonb_set(document, '{{members,0,{field}}}', '{value}', false)"  # noqa: S608
    )

    run = loaded_registry.compare()

    assert run.report['failures'] == [f'export.json: member {MEMBERS[0].name} is not recorded as the zip holds it']
    assert run.code == 1


def test_an_export_whose_state_is_not_loaded_stops_the_run(database: Database, tmp_path: Path) -> None:
    """Given an empty database, when the fixture's zip is compared, then the run stops with a message naming the
    state it looked for."""
    del database
    export = zipped(tmp_path / 'export.zip')

    with pytest.raises(SystemExit) as stopped:
        _ = compare_registry.main([str(export), str(CASES), str(tmp_path / 'report.json')])

    assert stopped.value.code == f'cadsr@{REGISTRY_VERSION} is not loaded in this database in table layout 6'


def test_a_state_in_another_table_layout_stops_the_run(loaded_registry: Loaded) -> None:
    """Given the loaded state recorded as of another layout, then the run stops, naming the state."""
    loaded_registry.change('update oncospec.states set layout = 2')

    with pytest.raises(SystemExit) as stopped:
        _ = loaded_registry.compare()

    assert stopped.value.code == f'cadsr@{REGISTRY_VERSION} is not loaded in this database in table layout 6'


# --- coverage and the report's content -----------------------------------------------------------------------------


@pytest.mark.parametrize(('pair', 'limit'), [('2262145@1', 'derivation'), ('11524550@1', 'Superseded')])
def test_a_limit_no_sampled_pair_shows_is_a_failure(loaded_registry: Loaded, pair: str, limit: str) -> None:
    """Given a faithful load and the cases without the only pair that shows a limit, and nothing drawn, then the one
    failure names that limit."""
    cases = cases_without(loaded_registry.directory, pair)

    run = loaded_registry.compare(cases=cases, options=['--drawn', '0'])

    run.assert_found(limit)
    assert len(run.report['failures']) == 1, run.report['failures']


def test_a_listed_pair_the_export_lacks_is_named(loaded_registry: Loaded) -> None:
    """Given a cases list with a pair the export does not hold, then a failure names the list and the pair."""
    cases = cases_file(loaded_registry.directory, fixture_pairs() | {'999999999@1'})

    run = loaded_registry.compare(cases=cases)

    run.assert_found('cases', '999999999@1')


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


# --- what a failure says, and in which order -----------------------------------------------------------------------


def number_order(pair: str) -> tuple[int, list[int]]:
    public_id, version = pair.split('@')
    return int(public_id), [int(number) for number in version.split('.')]


def rows_of(public_id: str) -> list[tuple[Path, int, int]]:
    """Each row of `public_id` in the fixture, in file order: its member and where it starts and ends."""
    marker = f'<PUBLICID>{public_id}</PUBLICID>'.encode()
    found: list[tuple[Path, int, int]] = []
    for member in MEMBERS:
        data = member.read_bytes()
        for match in re.finditer(re.escape(marker), data):
            start = data.rindex(b'<DataElement ', 0, match.start())
            found.append((member, start, data.index(b'</DataElement>', match.start())))
    return found


def second_row_of_the_repeated_pair(added: bytes, *, longname: bytes = b'') -> dict[str, bytes]:
    """The member with the second row of 6931104@1, that row given `added` before its end and `longname` before its
    long name's text."""
    [_, (member, start, end)] = rows_of('6931104')
    data = member.read_bytes()
    row = data[start:end].replace(b'<LONGNAME>', b'<LONGNAME>' + longname, 1)
    return {member.name: data[:start] + row + added + data[end:]}


def numbered(count: int) -> bytes:
    return b''.join(f'<N{number:02}>x</N{number:02}>'.encode() for number in range(1, count + 1))


_TWENTY: Final = ', '.join(f'/N{number:02}' for number in range(1, 21))


@pytest.mark.parametrize(
    ('added', 'longname', 'paths'),
    [
        pytest.param(b'<ADDED>x</ADDED>', b'', '/ADDED', id='a-leaf-only-added'),
        pytest.param(b'<ADDED>x</ADDED>', b'X', '/ADDED, /LONGNAME', id='two-paths'),
        pytest.param(numbered(20), b'', _TWENTY, id='twenty-paths'),
        pytest.param(numbered(21), b'', f'{_TWENTY} and 1 more', id='twenty-one-paths'),
    ],
)
def test_a_repeat_failure_names_the_paths_that_differ(
    loaded_registry: Loaded, added: bytes, longname: bytes, paths: str
) -> None:
    """Given an export whose second row of a sampled pair differs from its first, then the one failure names the
    paths, at most 20 and then how many more."""
    export = adopted(loaded_registry, second_row_of_the_repeated_pair(added, longname=longname))

    run = loaded_registry.compare(export=export)

    assert run.report['failures'] == [f'data element 6931104@1: a repeat of the row differs at {paths}']


# Pairs whose order as numbers is not their order as text, nor the order of their versions alone.
_ADDED_MEANINGS: Final = [('990', '2'), ('991', '1'), ('992', '1'), ('992', '2'), ('992', '2.1'), ('992', '10')] + [
    (str(number), '1') for number in (*range(995, 1000), *range(1000, 1011))
]


_ADD_MEANINGS: Final = """
insert into {s}.value_meanings (document)
select jsonb_set(jsonb_set(document, '{VMPUBLICID}', to_jsonb(added.id)), '{VMVERSION}', to_jsonb(added.version))
from {s}.value_meanings, (values VALUES_LIST) as added (id, version) where public_id = 'MEANING'
"""


@pytest.mark.parametrize(('count', 'more'), [(20, ''), (21, ' and 1 more')])
def test_a_key_failure_lists_pairs_in_number_order_and_at_most_twenty(
    loaded_registry: Loaded, count: int, more: str
) -> None:
    """Given value meanings the export lacks, each with a parsed reading, then the key failure and the reading
    failure name them by id and then version as numbers, the first 20 and then how many more."""
    pairs = _ADDED_MEANINGS[:count]
    values = ', '.join(f"('{public_id}', '{version}')" for public_id, version in pairs)
    statement = _ADD_MEANINGS.replace('VALUES_LIST', values).replace('MEANING', COMPOUND_MEANING)
    loaded_registry.change(statement, rows=count)

    run = loaded_registry.compare()

    named = ', '.join(f'{public_id}@{version}' for public_id, version in pairs[:20]) + more
    assert run.report['failures'] == [
        f'value_meanings: {count} in the store, not in the export: {named}',
        f'count value_meanings: the table holds {110 + count} rows, the export 110',
        f"value_meanings: parsed_by_builder is not the export's reading for {count}: {named}",
    ]


_ADD_FOREIGN_USE: Final = """
insert into {s}.concept_usage (document)
select jsonb_set(document, '{data_element}', '["999999999", "1"]') from {s}.concept_usage
where ctid = (select min(ctid) from {s}.concept_usage where data_element_id = '2184756' and code = 'C25488')
"""


@pytest.mark.parametrize(
    ('statement', 'rows', 'failures'),
    [
        pytest.param(
            "delete from {s}.concept_usage where data_element_id = '2184756'",
            3,
            [
                'count concept_usage: the table holds 454 rows, the export 457',
                'concept_usage: differs for 1 data elements (3 lines missing from the store, '
                + f'0 in the store, not in the export): {ELEMENT}',
            ],
            id='three-lines-missing',
        ),
        pytest.param(
            _ADD_FOREIGN_USE,
            1,
            [
                'count concept_usage: the table holds 458 rows, the export 457',
                'concept_usage: differs for 1 data elements (0 lines missing from the store, '
                + '1 in the store, not in the export): 999999999@1',
            ],
            id='a-data-element-the-export-lacks',
        ),
    ],
)
def test_a_concept_usage_failure_counts_the_lines_and_names_the_data_elements(
    loaded_registry: Loaded, statement: str, rows: int, failures: list[str]
) -> None:
    """Given concept uses missing from or added to the store, then the failures say the table's rows, how many lines
    differ each way and for which data element."""
    loaded_registry.change(statement, rows=rows)

    run = loaded_registry.compare()

    assert run.report['failures'] == failures


_SWAP_LIMITS: Final = """
update {s}.concept_usage set document = jsonb_set(document, '{limits}', '["unequal-lists", "no-origin"]', false)
where data_element_id = '6132685' and code = 'C0449788'
"""


def test_the_limits_of_a_concept_use_are_compared_as_a_set(loaded_registry: Loaded) -> None:
    """Given a use's two limits stored in the other order, then there is no failure."""
    loaded_registry.change(_SWAP_LIMITS)

    run = loaded_registry.compare()

    assert (run.code, run.report['failures']) == (0, [])


def test_sample_failures_are_in_number_order_and_go_on_past_a_missing_data_element(loaded_registry: Loaded) -> None:
    """Given the sampled pair of lowest id deleted and a later one (whose id sorts first as text) changed, then the
    first is said to be sampled and not in the store and the second is still compared."""
    loaded_registry.change("delete from {s}.data_elements where public_id = '2004415'")
    loaded_registry.change(set_text('data_elements', '11524550', 'LONGNAME', 'changed'))

    run = loaded_registry.compare()

    assert run.report['failures'] == [
        'data_elements: 1 missing from the store: 2004415@1',
        'count data_elements: the table holds 35 rows, the export 36',
        'data element 2004415@1: sampled, not in the store',
        'data element 11524550@1: /LONGNAME has another text in the store',
    ]


def test_the_sample_and_the_pairs_that_show_a_limit_are_listed_in_number_order(loaded_registry: Loaded) -> None:
    """Given a second data element made `Superseded`, of a lower id that sorts later as text, then the sample and
    the pairs of that limit are by id as a number."""
    export = zipped(
        loaded_registry.directory / 'superseded.zip',
        spliced('2006895', (b'<REGISTRATIONSTATUS>',), b'Superseded', replacing=b'Superceded'),
    )

    run = loaded_registry.compare(export=export)

    assert run.report['sample'] == sorted(fixture_pairs(), key=number_order)
    assert run.report['coverage']['Superseded'] == ['2006895@1', '11524550@1']


# --- the report ----------------------------------------------------------------------------------------------------


def test_the_report_says_what_was_compared_and_how_long_each_part_took(
    loaded_registry: Loaded, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a clock that reads 100.0 at the start, 101.26 after the export and 103.64 at the end, then the report
    holds the zip, the state and those two times to 0.1 s, as indented JSON with a final line feed."""
    clock = iter([100.0, 101.26, 103.64])
    monkeypatch.setattr(compare_registry, 'time', SimpleNamespace(monotonic=lambda: next(clock)))
    data = loaded_registry.export.read_bytes()

    run = loaded_registry.compare()

    report = run.report
    assert report['export'] == {
        'sha256': hashlib.sha256(data).hexdigest(),
        'bytes': len(data),
        'version': REGISTRY_VERSION,
        'members': 13,
    }
    assert report['state'] == {'source': 'cadsr', 'version': REGISTRY_VERSION, 'layout': 6}
    assert report['seconds'] == {'export': 1.3, 'store': 2.4}
    assert run.text == json.dumps(report, indent=2) + '\n'


def test_the_help_says_what_the_script_is_for(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv('COLUMNS', '200')

    with pytest.raises(SystemExit) as stopped:
        _ = compare_registry.main(['--help'])

    assert stopped.value.code == 0
    assert "D6's comparison of the loaded registry state with its export." in capsys.readouterr().out.splitlines()


# --- content and identity ------------------------------------------------------------------------------------------


def test_a_member_with_another_root_is_named(loaded_registry: Loaded) -> None:
    """Given a member whose root is not `DataElementsList`, then the one failure names the member and its root."""
    member = MEMBERS[0]
    data = member.read_bytes()
    for tag in (b'<DataElementsList>', b'</DataElementsList>'):
        assert data.count(tag) == 1
        data = data.replace(tag, tag.replace(b'DataElementsList', b'Other'))
    export = adopted(loaded_registry, {member.name: data})

    run = loaded_registry.compare(export=export)

    assert run.report['failures'] == [f'{member.name}: the root is a Other, not a DataElementsList']


def test_a_row_written_without_space_between_its_elements_is_the_same_content(loaded_registry: Loaded) -> None:
    """Given a row with no whitespace between its elements, then nothing but identity differs."""
    [(member, start, end)] = rows_of('2004415')
    data = member.read_bytes()
    packed = re.sub(rb'>\s+<', b'><', data[start:end])
    assert packed != data[start:end]
    export = adopted(loaded_registry, {member.name: data[:start] + packed + data[end:]})

    run = loaded_registry.compare(export=export)

    assert (run.code, run.report['failures']) == (0, [])


def test_a_concept_field_holding_only_spaces_is_absent(loaded_registry: Loaded) -> None:
    """Given a concept's empty origin written as spaces, then nothing but identity differs."""
    replaced = spliced('2184859', (b'<Property>', b'<ORIGIN'), b'>   </ORIGIN>', replacing=b'/>')
    export = adopted(loaded_registry, replaced)

    run = loaded_registry.compare(export=export)

    assert (run.code, run.report['failures']) == (0, [])


def test_an_origin_list_of_a_value_meaning_without_codes_counts_as_no_unequal_lists(loaded_registry: Loaded) -> None:
    """Given an origin where a value meaning has no codes, then the counts are unchanged, as the builder, which reads
    no lists without codes, would count them."""
    replaced = spliced(
        '2007106', (b'<MEANINGCONCEPTORIGIN',), b'>NCI Thesaurus</MEANINGCONCEPTORIGIN>', replacing=b'/>'
    )
    export = adopted(loaded_registry, replaced)

    run = loaded_registry.compare(export=export)

    assert run.report['counts'] == COUNTS


@pytest.mark.parametrize('tag', [b'DATAELEMENTCONCEPT', b'VALUEDOMAIN'])
def test_a_row_without_a_part_is_compared_like_any_other(loaded_registry: Loaded, tag: bytes) -> None:
    """Given a row of the export without its data element concept or value domain, then the run ends with failures
    naming the pair."""
    [(member, start, end)] = rows_of('2004415')
    data = member.read_bytes()
    opening, closing = b'<' + tag + b'>', b'</' + tag + b'>'
    cut, resume = data.index(opening, start, end), data.index(closing, start, end) + len(closing)
    export = adopted(loaded_registry, {member.name: data[:cut] + data[resume:]})

    run = loaded_registry.compare(export=export)

    run.assert_found('2004415@1')


@pytest.mark.parametrize(
    ('added', 'place'),
    [pytest.param(True, 13, id='one-more'), pytest.param(False, 12, id='one-fewer')],
)
def test_an_export_record_of_another_number_of_members_is_named(
    loaded_registry: Loaded, added: bool, place: int
) -> None:
    """Given `export.json` recording one member more, or one fewer, than the zip holds, then the one failure says
    which."""
    assert len(MEMBERS) == 13
    change = "jsonb_set(document, '{members,13}', document->'members'->0)" if added else "document #- '{members,12}'"
    loaded_registry.change(f'update {{s}}.export set document = {change}')  # noqa: S608

    run = loaded_registry.compare()

    more = 'export.json: records 14 members, the zip holds 13'
    fewer = f'export.json: member {MEMBERS[place - 1 if added else place].name} is not recorded as the zip holds it'
    assert run.report['failures'] == [more if added else fewer]


# --- what stops the run --------------------------------------------------------------------------------------------


def renamed(path: Path, names: list[str]) -> Path:
    """A zip of as many fixture members as there are `names`, under those names."""
    with zipfile.ZipFile(path, 'w') as archive:
        for member, name in zip(MEMBERS, names, strict=False):
            archive.writestr(name, member.read_bytes())
    return path


@pytest.mark.parametrize(
    'names',
    [
        pytest.param(['cde_xml_20260701193858_1.xml', 'cde_xml_20260702193858_2.xml'], id='two-days'),
        pytest.param(['cde_xml_20260701193858_1.xml', 'notes.xml'], id='one-name-of-another-form'),
        pytest.param(['notes.xml'], id='no-name-of-the-form'),
    ],
)
def test_member_names_that_do_not_name_one_day_stop_the_run(
    database: Database, tmp_path: Path, names: list[str]
) -> None:
    del database
    export = renamed(tmp_path / 'export.zip', names)

    with pytest.raises(SystemExit) as stopped:
        _ = compare_registry.main([str(export), str(CASES), str(tmp_path / 'report.json')])

    assert stopped.value.code == (
        f'{export}: the member names do not name one day (cde_xml_<yyyymmdd><hhmmss>_<n>.xml)'
    )


def test_a_cases_line_that_is_no_pair_stops_the_run(database: Database, tmp_path: Path) -> None:
    del database
    cases = tmp_path / 'cases.txt'
    _ = cases.write_text('2004415@1\nnonsense here\n', encoding='utf-8')
    export = zipped(tmp_path / 'export.zip')

    with pytest.raises(SystemExit) as stopped:
        _ = compare_registry.main([str(export), str(cases), str(tmp_path / 'report.json')])

    assert stopped.value.code == f'{cases}: not <public id>@<version>: nonsense'


def test_comment_and_blank_lines_of_the_cases_are_passed_over(loaded_registry: Loaded) -> None:
    """Given a comment line and a blank line before the cases, then every case after them is sampled."""
    cases = loaded_registry.directory / 'cases.txt'
    listed = ''.join(f'{pair}\n' for pair in sorted(fixture_pairs()))
    _ = cases.write_text(f'# the cases\n\n{listed}', encoding='utf-8')

    run = loaded_registry.compare(cases=cases, options=['--drawn', '0'])

    assert run.report['failures'] == []
    assert run.report['sample'] == sorted(fixture_pairs(), key=number_order)
