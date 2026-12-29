# pyright: reportAny=false, reportExplicitAny=false
"""`scripts/check_d5.py <state-dir> <recordings-dir> <cut.json> <report.json> [--base-url URL] [--passes N]
[--untimed]`: D5's check of the store against its reference evaluation, the closure, the recordings and A2 over HTTP
(M0.3 PR F), run here on the committed fixture, loaded, with `--untimed --passes 1`.

Each failure the check must detect is shown by changing one thing and expecting exit 1 with the failure naming it:
the store or the reference answers differently (patched in this process), the descendants' pages do not add up or
repeat a code, a closure row of the loaded state is altered, a recorded concept is absent from our results with no
reason, an A2 answer over HTTP is not 200. What the run measures and reports is pinned too: the depth and filters of
the timed requests, the passes and percentiles, and the order of the recordings. No test asserts a real time: limits
are judged on the full run only, and `--untimed` is what most tests use.

Not seen by these tests: the full release (the run on it is recorded by hand), the limits themselves.
"""

import asyncio
from collections import Counter
from dataclasses import replace
import gc
import json
from pathlib import Path
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import NamedTuple
from typing import Protocol
from typing import cast
from typing import final

import pytest

from oncospec import hierarchy
from oncospec import queries
from oncospec import store
from oncospec.hierarchy import Reached
from oncospec.hierarchy import ReachedPage
from oncospec.queries import Hit
from oncospec.queries import QueryError
from oncospec.service import create_app
from scripts import check_d5
from scripts import reports
from scripts.check_d5 import A8Request
from scripts.reference_queries import Reference
from tests.service_support import ROOT
from tests.service_support import serving
from tests.service_support import sql
from tests.store_support import build_state

if TYPE_CHECKING:
    from collections.abc import Awaitable
    from collections.abc import Callable
    from collections.abc import Iterator

    from starlette.types import ASGIApp
    from starlette.types import Receive
    from starlette.types import Scope
    from starlette.types import Send

    from oncospec.queries import Connection
    from oncospec.queries import SearchKey
    from oncospec.queries import SearchPage
    from oncospec.store import State
    from tests.store_support import Database

COMMITTED_CUT: Final = ROOT / 'tests' / 'fixtures' / 'recorded' / 'evs-26.09d-concepts.json'
PARTS: Final = {'A15', 'A8', 'A4', 'A2', 'closure'}
NOT_A_CONCEPT_OF_THE_FIXTURE: Final = 'C99999999'
# The fixture's concepts by the length of their line in concepts.jsonl, longest first: the ten largest (the 11th,
# C15368, is 150 bytes shorter than the 10th, so no tie decides the set).
TEN_LARGEST: Final = {'C2991', 'C27291', 'C9292', 'C3810', 'C4835', 'C99211', 'C6622', 'C118464', 'C165258', 'C200419'}


class Search(NamedTuple):
    """One recorded EVS search: its term, EVS `type`, the concepts it returned and the subset it was limited to."""

    term: str | None
    kind: str
    codes: list[str]
    subset: str | None = None


def write_search(directory: Path, name: str, search: Search) -> None:
    """A recording of one EVS search in nci-sip-mcp's shape (`request.params`, `response.body.concepts`)."""
    params: dict[str, list[str]] = {'type': [search.kind], 'fromRecord': ['0'], 'pageSize': ['10']}
    if search.term is not None:
        params['term'] = [search.term]
    if search.subset is not None:
        params['subset'] = [search.subset]
    body: dict[str, Any] = {'total': len(search.codes), 'parameters': {}}
    if search.codes:
        body['concepts'] = [
            {'code': code, 'name': code, 'terminology': 'ncit', 'version': '26.09d'} for code in search.codes
        ]
    recording = {
        'kind': 'recorded',
        'request': {'surface': 'evs', 'method': 'GET', 'path': '/api/v1/concept/ncit_26.09d/search', 'params': params},
        'response': {'status': 200, 'body': body},
    }
    _ = (directory / f'{name}.json').write_text(json.dumps(recording), encoding='utf-8')


@pytest.fixture
def recordings(tmp_path: Path) -> Path:
    """A recordings directory with the one search EVS answered with nothing: the fixture's own answers are mostly
    empty, and so is this recording's."""
    directory = tmp_path / 'evs'
    directory.mkdir()
    write_search(directory, 'search-no-match', Search('qqxyzzyqq', 'contains', []))
    return directory


def run(tmp_path: Path, recordings: Path, *extra: str, cut: Path = COMMITTED_CUT) -> tuple[int, dict[str, Any]]:
    """The script's exit status and its report, for the state `loaded` put in `tmp_path / 'state'`."""
    report = tmp_path / 'report.json'
    options = ['--untimed', '--passes', '1', *extra]
    args = [*options, str(tmp_path / 'state'), str(recordings), str(cut), str(report)]
    status = check_d5.main(args)
    written = json.loads(report.read_text(encoding='utf-8'))
    assert {'parts', 'failures', 'machine'} <= set(written), f'the report holds {sorted(written)}'
    return status, written


def synthetic_cut(directory: Path, codes: list[str]) -> Path:
    cut: dict[str, Any] = {
        'concepts': {code: {'recorded_on': '2026-10-02', 'path': f'/c/{code}', 'body': {}} for code in codes}
    }
    path = directory / 'synthetic-cut.json'
    _ = path.write_text(json.dumps(cut), encoding='utf-8')
    return path


# --- the run as a whole ---


def test_an_untimed_run_on_the_loaded_fixture_exits_zero_and_reports_every_part(
    loaded: State, tmp_path: Path, recordings: Path
) -> None:
    """Given the fixture loaded, when the check runs untimed with one pass, then every part is in the report with its
    p50, p95 and max (times are recorded though no limit is judged), the machine is named, no failure is listed and
    the exit status is 0."""
    del loaded
    status, report = run(tmp_path, recordings)
    assert report['failures'] == []
    assert set(report['parts']) == PARTS
    for part in ('A15', 'A8', 'A4'):
        assert {'n', 'p50', 'p95', 'p99', 'max'} <= set(report['parts'][part]), part
    assert status == 0


def test_the_report_names_the_server_the_state_and_the_passes_and_says_a2_was_skipped(
    loaded: State, tmp_path: Path, recordings: Path
) -> None:
    """What a reader of the recorded run needs to know it by: the machine and PostgreSQL it ran on, the state checked
    (with its table layout), the passes, whether limits were judged, and that A2 was not run without `--base-url`."""
    _, report = run(tmp_path, recordings)
    assert set(report['machine']) == {'platform', 'cpus', 'postgresql'}
    assert report['machine']['postgresql'].startswith('PostgreSQL')
    assert report['state'] == {'terminology': 'ncit', 'version': '26.09d', 'layout': loaded.layout}
    assert (report['passes'], report['timed']) == (1, False)
    assert report['parts']['A2'] == {'skipped': 'no --base-url'}


def test_the_timed_queries_are_every_prefix_of_the_recorded_terms_every_match_type_and_both_depths(
    loaded: State, tmp_path: Path, recordings: Path
) -> None:
    """A15 is timed on each prefix, from one character, of each recorded term (and not on the empty text); a search
    with a text on each match type, one without a text once; A4 on C3262 whole and C4817 to depth 2; and A8's
    property searches run on the P-code the release gives FDA_UNII_Code, so neither side refuses them (the one with a
    subset the state lacks is refused alike)."""
    del loaded
    _, report = run(tmp_path, recordings)
    terms = ('ewing sarcoma', 'transgender identity', 'acetylation', 'aspirin')
    typed = set(report['parts']['A15']['queries'])
    assert {term[:end] for term in terms for end in range(1, len(term) + 1)} <= typed
    assert '' not in typed
    a8 = set(report['parts']['A8']['queries'])
    assert {f'A8 search-contains {match}' for match in ('exact', 'phrase', 'words', 'prefix')} <= a8
    assert {query for query in a8 if query.startswith('A8 search-property-value ')} == {
        'A8 search-property-value words'
    }
    refused = ' '.join(report['parts']['A8']['refused'])
    assert not {'search-property-value', 'search-property-no-match', 'search-property-typeahead'} & set(refused.split())
    assert {'A4 C3262 depth None page 1', 'A4 C4817 depth 2 page 1'} <= set(report['parts']['A4']['queries'])


def load_changed_fixture(database: Database, tmp_path: Path, old: str, new: str) -> None:
    """The committed fixture with `old` replaced by `new`, built into `tmp_path / 'state'` (where `run` reads it) and
    loaded."""
    state_dir = build_state(tmp_path / 'state', replace=(old, new))
    database.run(lambda connection: store.load(connection, state_dir))


def _class(code: str, parent: str | None = None) -> str:
    iri = 'http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#'
    above = '' if parent is None else f'<rdfs:subClassOf rdf:resource="{iri}{parent}"/>'
    return f'<owl:Class rdf:about="{iri}{code}"><NHC0>{code}</NHC0><P108>{code}</P108>{above}</owl:Class>'


def test_a4_walks_c4817_only_to_depth_2_and_c3262_to_its_last_page(
    database: Database, tmp_path: Path, recordings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given C3262 and C4817 made concepts, C3262 put below C4817, so that C4817 has six descendants, one of them
    (C3810) at depth 3, when the check walks them one a page, then the report times five pages of C4817 (those within
    depth 2) and two of C3262 (all it has)."""
    classes = _class('C4817') + _class('C3262', 'C4817')
    load_changed_fixture(database, tmp_path, '</rdf:RDF>', f'{classes}</rdf:RDF>')
    monkeypatch.setattr(check_d5, 'A4_PAGE', 1)
    status, report = run(tmp_path, recordings)
    assert set(report['parts']['A4']['queries']) == {
        *(f'A4 C3262 depth None page {page}' for page in (1, 2)),
        *(f'A4 C4817 depth 2 page {page}' for page in (1, 2, 3, 4, 5)),
    }
    assert report['failures'] == []
    assert status == 0


WITHOUT_RETIRED: Final = (
    "update {release} set document = jsonb_set(document, '{{conceptStatuses}}',"
    " (document->'conceptStatuses') - 'Retired_Concept')"
)


def test_each_recorded_searchs_status_and_value_set_narrow_its_timed_query(
    database: Database, loaded: State, tmp_path: Path, recordings: Path
) -> None:
    """Given a release without the concept status Retired_Concept (and, as the fixture, without the subset C157225),
    when the check runs, then exactly the searches recorded with one of the two are refused alike and listed as such,
    on each match type: a search that lost its filter would be answered and timed as a different query. The subset
    search for any value set and the retired term searched without a status are still answered."""
    sql(database, WITHOUT_RETIRED.format(release=f'"{loaded.schema}".release'))
    release = tmp_path / 'state' / 'release.json'
    document = json.loads(release.read_text(encoding='utf-8'))
    document['conceptStatuses'].remove('Retired_Concept')
    _ = release.write_text(json.dumps(document), encoding='utf-8')
    status, report = run(tmp_path, recordings)
    refused = {entry for entry in report['parts']['A8']['refused'] if entry.endswith(': refused')}
    with_text = (
        'search-retired-only',
        'search-retired-typeahead',
        'search-subset-page-1',
        'search-subset-typeahead',
    )
    assert refused == {f'A8 {name} {match}: refused' for name in with_text for match in queries.MATCHES} | {
        'A8 search-property-subset-empty words: refused'
    }
    assert report['failures'] == []
    assert status == 0


# --- a store function differs from the reference evaluation ---


type Found = list[Hit] | SearchPage


def _first_hits_dropped(result: Found) -> Found:
    return result[1:] if isinstance(result, list) else replace(result, hits=result.hits[1:])


def _extra_hit(result: Found) -> Found:
    extra = Hit('C13111', None)
    return [*result, extra] if isinstance(result, list) else replace(result, hits=[*result.hits, extra])


def _hits_reversed(result: Found) -> Found:
    return result[::-1] if isinstance(result, list) else replace(result, hits=result.hits[::-1])


def _total_one_more(result: Found) -> Found:
    assert not isinstance(result, list)
    return replace(result, total=result.total + 1)


DIFFERENCES: Final[dict[str, tuple[str, Callable[[Found], Found]]]] = {
    'complete, one code dropped': ('complete', _first_hits_dropped),
    'complete, order reversed': ('complete', _hits_reversed),
    'search, one code dropped': ('search', _first_hits_dropped),
    'search, one code added': ('search', _extra_hit),
    'search, order reversed': ('search', _hits_reversed),
    'search, total one more': ('search', _total_one_more),
}


@pytest.mark.parametrize('difference', list(DIFFERENCES))
def test_a_store_answer_that_differs_from_the_reference_in_set_order_or_total_fails_naming_the_query(
    loaded: State,
    tmp_path: Path,
    recordings: Path,
    monkeypatch: pytest.MonkeyPatch,
    difference: str,
) -> None:
    """Given the reference answering the queries of 'ewing' otherwise than the store (one code fewer or more, another
    order, another total), when the check runs, then it exits 1 and a failure names the query. The unchanged run
    passes (above), so the failure is the difference."""
    del loaded
    method, change = DIFFERENCES[difference]
    original = getattr(Reference, method)

    def patched(self: Reference, *args: object, **kwargs: object) -> Found:
        result: Found = original(self, *args, **kwargs)
        text = kwargs.get('text', args[0] if args else '')
        return change(result) if 'ewing' in str(text).lower() and result else result

    monkeypatch.setattr(Reference, method, patched)
    status, report = run(tmp_path, recordings)
    part = 'A15' if method == 'complete' else 'A8'
    named = [failure for failure in report['failures'] if failure.startswith(part) and 'ewing' in failure.lower()]
    assert named, report['failures']
    assert status == 1


# --- descendants paged to the end ---


def _same(page: ReachedPage) -> ReachedPage:
    return page


def _total_one_more_than_the_pages(page: ReachedPage) -> ReachedPage:
    return replace(page, total=page.total + 1)


def _first_descendant_twice(page: ReachedPage) -> ReachedPage:
    reached = [page.reached[0], *page.reached]
    return replace(page, reached=reached, total=len(reached))


type Tamper = Callable[[ReachedPage], ReachedPage]


STORE_CALLS_AT_MOST: Final = 100
"""A walk of two codes of two pages, each asked twice (warm-up and one pass), is eight calls: a walk that does not end
fails here instead of hanging."""


class Installer(Protocol):
    def __call__(self, tamper: Tamper, reference_tamper: Tamper | None = None) -> None: ...


@pytest.fixture
def descendants_of_the_fixtures_c4835(monkeypatch: pytest.MonkeyPatch) -> Installer:  # noqa: C901 - the two patched functions
    """Make A4's two codes (C3262 and C4817, which the fixture lacks) answer as C4835 (two descendants), in the store
    and in the reference alike, each page passed through `tamper`: so store and reference agree and only the pages'
    own consistency is left to fail (or, given `reference_tamper`, only the reference is passed through that one
    instead). It patches the attributes `oncospec.hierarchy.descendants` and `Reference.descendants`: the script must
    call both through them."""

    def install(tamper: Tamper, reference_tamper: Tamper | None = None) -> None:
        def mapped(code: str) -> str:
            return 'C4835' if code in {'C3262', 'C4817'} else code

        stored = hierarchy.descendants
        referenced = Reference.descendants
        asked = 0

        async def store(  # noqa: PLR0913 - the parameters of `hierarchy.descendants`
            connection: Connection,
            state: State,
            code: str,
            *,
            max_depth: int | None = None,
            after: tuple[int, str] | None = None,
            limit: int,
        ) -> ReachedPage:
            nonlocal asked
            asked += 1
            if asked > STORE_CALLS_AT_MOST:
                pytest.fail('the check keeps asking the store for pages: its walk does not end')
            page = await stored(connection, state, mapped(code), max_depth=max_depth, after=after, limit=limit)
            return tamper(page)

        def reference(
            self: Reference,
            code: str,
            *,
            max_depth: int | None = None,
            after: tuple[int, str] | None = None,
            limit: int,
        ) -> ReachedPage:
            page = referenced(self, mapped(code), max_depth=max_depth, after=after, limit=limit)
            return (reference_tamper or tamper)(page)

        monkeypatch.setattr(hierarchy, 'descendants', store)
        monkeypatch.setattr(Reference, 'descendants', reference)

    return install


@pytest.mark.parametrize('tamper', [_total_one_more_than_the_pages, _first_descendant_twice])
def test_descendants_that_do_not_add_up_to_the_total_or_repeat_a_code_fail(
    loaded: State,
    tmp_path: Path,
    recordings: Path,
    descendants_of_the_fixtures_c4835: Installer,
    tamper: Tamper,
) -> None:
    """Given pages of descendants whose codes number one less than their total, or whose first code comes twice (the
    reference answering alike, so the store agrees with it), when the check runs, then it exits 1 and a failure names
    the code A4 asked for."""
    del loaded
    descendants_of_the_fixtures_c4835(tamper)
    status, report = run(tmp_path, recordings)
    assert any('C3262' in failure or 'C4817' in failure for failure in report['failures']), report['failures']
    assert status == 1


def _second_page_lost(page: ReachedPage) -> ReachedPage:
    """The page holding C6622, the second of one a page, comes back empty and last."""
    if [row.code for row in page.reached] != ['C6622']:
        return page
    return replace(page, reached=[], after=None)


def test_descendants_paged_one_a_page_are_walked_to_the_end_and_agree(
    loaded: State,
    tmp_path: Path,
    recordings: Path,
    monkeypatch: pytest.MonkeyPatch,
    descendants_of_the_fixtures_c4835: Installer,
) -> None:
    """Given A4 asking one descendant a page (C3262 answers as C4835's two), when the check runs, then it asks for a
    second page, finds the store and the reference agreeing on both, and passes: the control of the two tests that
    tamper with the pages (above), whose failures are then the tamper and not the setup."""
    del loaded
    monkeypatch.setattr(check_d5, 'A4_PAGE', 1)
    descendants_of_the_fixtures_c4835(_same)
    status, report = run(tmp_path, recordings)
    assert {'A4 C3262 depth None page 1', 'A4 C3262 depth None page 2'} <= set(report['parts']['A4']['queries'])
    assert report['failures'] == []
    assert status == 0


def test_a_store_that_skips_a_page_of_descendants_fails_naming_the_page(
    loaded: State,
    tmp_path: Path,
    recordings: Path,
    monkeypatch: pytest.MonkeyPatch,
    descendants_of_the_fixtures_c4835: Installer,
) -> None:
    """Given the store losing the second page of C3262's descendants (the reference answering it), when the check runs
    one a page, then it exits 1 and a failure names page 2 of C3262."""
    del loaded
    monkeypatch.setattr(check_d5, 'A4_PAGE', 1)
    descendants_of_the_fixtures_c4835(_second_page_lost, _same)
    status, report = run(tmp_path, recordings)
    assert any('A4 C3262 page 2' in failure for failure in report['failures']), report['failures']
    assert status == 1


LONG: Final = 70
"""Pages of the long list below, one descendant each."""


def _long_page(after: tuple[int, str] | None) -> ReachedPage:
    """The page after `after` of `LONG` descendants at depth 1, C1 on, one a page."""
    number = 1 if after is None else int(after[1][1:]) + 1
    following = (1, f'C{number}') if number < LONG else None
    return ReachedPage(LONG, [Reached(f'C{number}', 1, None)], following)


def test_the_last_page_of_a_long_list_of_descendants_is_compared_like_the_first(
    loaded: State, tmp_path: Path, recordings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given descendants of 70 pages, store and reference alike but for the code on the 70th, when the check runs, then
    it walks to the end, exits 1 and a failure names that page."""
    del loaded

    async def stored(*_args: object, after: tuple[int, str] | None = None, **_kwargs: object) -> ReachedPage:
        page = _long_page(after)
        return replace(page, reached=[Reached('C999', 1, None)]) if page.after is None else page

    def referenced(*_args: object, after: tuple[int, str] | None = None, **_kwargs: object) -> ReachedPage:
        return _long_page(after)

    monkeypatch.setattr(check_d5, 'A4_PAGE', 1)
    monkeypatch.setattr(hierarchy, 'descendants', stored)
    monkeypatch.setattr(Reference, 'descendants', referenced)

    status, report = run(tmp_path, recordings)

    assert any(f'A4 C3262 page {LONG}' in failure for failure in report['failures']), report['failures']
    assert all(f'page {LONG}' in failure for failure in report['failures']), report['failures']
    assert status == 1


# --- the closure, checked independently in PostgreSQL ---

ALTERATIONS: Final = {
    'a depth changed': (
        "update {closure} set document = jsonb_set(document, '{{depth}}', '5')"
        " where ancestor = 'C4835' and descendant = 'C6621'"
    ),
    'a row deleted': "delete from {closure} where ancestor = 'C4835' and descendant = 'C6621'",
    'a row inserted': (
        'insert into {closure} (document) values (\'{{"ancestor":"C4835","descendant":"C3810","depth":1}}\')'
    ),
}


@pytest.mark.parametrize('alteration', list(ALTERATIONS))
def test_a_closure_row_altered_in_the_loaded_state_fails_the_closure_check(
    database: Database, loaded: State, tmp_path: Path, recordings: Path, alteration: str
) -> None:
    """Given the loaded closure altered (a depth, a row gone, a row more) where the recursive query over `parents`
    says otherwise, when the check runs, then it exits 1 and a failure names the closure. The unaltered run lists no
    failure (above)."""
    sql(database, ALTERATIONS[alteration].format(closure=f'"{loaded.schema}".closure'))
    status, report = run(tmp_path, recordings)
    assert any('closure' in failure.lower() for failure in report['failures']), report['failures']
    assert status == 1


C3262_DEPTH_CHANGED: Final = (
    "update {closure} set document = jsonb_set(document, '{{depth}}', '5')"
    " where ancestor = 'C3262' and descendant = 'C3810'"
)
C3262_ALTERATIONS: Final = {
    'a row deleted': (
        "delete from {closure} where ancestor = 'C3262' and descendant = 'C3263'",
        'closure, descendants of C3262: 0 stored rows not derived, 1 derived rows not stored',
    ),
    'a depth changed': (
        C3262_DEPTH_CHANGED,
        'closure, descendants of C3262: 1 stored rows not derived, 1 derived rows not stored',
    ),
}


@pytest.mark.parametrize('alteration', list(C3262_ALTERATIONS))
def test_a_closure_row_of_c3262s_descendants_altered_fails_the_closure_check_naming_them(
    database: Database, loaded: State, tmp_path: Path, recordings: Path, alteration: str
) -> None:
    """C3262 is no concept of the fixture but its descendants' closure rows are in the state: the check reads them by
    the code, so a row gone from them, or a row whose depth is not the shortest path over `parents`, is found."""
    statement, failure = C3262_ALTERATIONS[alteration]
    sql(database, statement.format(closure=f'"{loaded.schema}".closure'))
    status, report = run(tmp_path, recordings)
    assert failure in report['failures'], report['failures']
    assert status == 1


def test_the_closure_part_counts_the_rows_it_checked_in_each_of_its_two_checks(
    loaded: State, tmp_path: Path, recordings: Path
) -> None:
    del loaded
    _, report = run(tmp_path, recordings)
    checked = report['parts']['closure']
    assert set(checked) == {'descendants of C3262', 'ancestors of the recorded concepts'}
    assert all(count > 0 for count in checked.values()), checked


# --- "explained": every recorded concept is in our results or its absence has a reason ---

# The reason, the recorded request (term, EVS type, subset) and the one recorded concept our results lack, each read
# off the built fixture: C4835 'Bone Ewing Sarcoma' has P363 'Malignant' and no such name; C12578 'Epithelial Cell'
# holds 'pithel' inside a word; 'ewing' is a word of C4835's names, 'carcinoma' none; C6621 matches 'bone ewing
# sarcoma' but is not a member of C126659, which C4835 is; 'epithelioid' is in no annotation of C12578, whose name
# word 'epithelial' shares its first five characters.


class Explained(NamedTuple):
    """One case of an absence: the reason the report must give and the recorded search whose concept we lack."""

    reason: str
    search: Search
    words: list[str] | None = None


EXPLAINED: Final = {
    'definition-or-other-property': Explained(
        'definition-or-other-property', Search('malignant', 'contains', ['C4835'])
    ),
    'similar-word': Explained(
        'similar-word', Search('epithelioid', 'contains', ['C12578']), ['epithelioid', 'epithelial']
    ),
    'any-one-word': Explained('any-one-word', Search('ewing carcinoma', 'contains', ['C4835'])),
    'computed-subset': Explained('computed-subset', Search('bone ewing sarcoma', 'contains', ['C6621'], 'C126659')),
    # C12578 is no member of C126659 and does not match without it either: the word reasons decide.
    'a subset the concept is not matched without': Explained(
        'part-of-word', Search('pithel', 'contains', ['C12578'], 'C126659')
    ),
}


@pytest.mark.parametrize('case', list(EXPLAINED))
def test_a_recorded_concept_we_lack_is_explained_by_its_reason_and_the_report_lists_it(
    loaded: State, tmp_path: Path, recordings: Path, case: str
) -> None:
    """Given a recording whose concept our whole result set lacks, for a reason the state's files show, when the check
    runs, then it exits 0 and the report lists exactly that absence: the recording, the code, the reason, and for
    `similar-word` the two words."""
    del loaded
    reason, search, similar = EXPLAINED[case]
    write_search(recordings, 'search-explained', search)
    status, report = run(tmp_path, recordings)
    assert report['failures'] == []
    assert report['parts']['A8']['explained'] == [
        {'recording': 'search-explained', 'code': search.codes[0], 'reason': reason}
        | ({} if similar is None else {'words': similar})
    ]
    assert status == 0


def test_a_recorded_concept_we_lack_with_no_reason_fails_naming_it(
    loaded: State, tmp_path: Path, recordings: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given a recording of 'ewing sarcoma' whose concepts are C4835 (we have it) and C13111 ('Retired Anatomy
    Concepts': no word of it is in any of its names or values), when the check runs, then it exits 1 and the failure
    names C13111 and not C4835."""
    del loaded
    write_search(recordings, 'search-unexplained', Search('ewing sarcoma', 'contains', ['C4835', 'C13111']))
    status, report = run(tmp_path, recordings)
    assert report['failures']
    assert all('C13111' in failure for failure in report['failures']), report['failures']
    assert capsys.readouterr().err.splitlines() == report['failures']  # an operator sees them on the terminal
    assert status == 1


def test_contains_is_run_as_words_and_starts_with_as_prefix(loaded: State, tmp_path: Path, recordings: Path) -> None:
    """Given 'ewing sarc' recorded with C4835 ('Bone Ewing Sarcoma'): as EVS `contains` it is run as `words`, which
    lacks C4835 ('sarc' is not a word), so the absence is listed as part of a word; as `startsWith` it is run as
    `prefix`, which has it, so nothing is listed."""
    del loaded
    write_search(recordings, 'search-contains', Search('ewing sarc', 'contains', ['C4835']))
    status, report = run(tmp_path, recordings)
    assert 'part-of-word' in json.dumps(report['parts']['A8'])
    assert status == 0

    (recordings / 'search-contains.json').unlink()
    write_search(recordings, 'search-starts-with', Search('ewing sarc', 'startsWith', ['C4835']))
    status, report = run(tmp_path, recordings)
    assert 'part-of-word' not in json.dumps(report)
    assert status == 0


# --- A2 over HTTP ---


@final
class Served:
    """The service on a real port of 127.0.0.1, wrapped to log each request it is asked for and to refuse the codes
    in `refused` with a 503 before the service sees them."""

    def __init__(self) -> None:
        self.seen: list[tuple[str, str]] = []  # (concept code, query string) of each read of a concept
        self.refused: set[str] = set()
        self.url: str = ''

    def wrap(self, app: ASGIApp) -> Callable[[Scope, Receive, Send], Awaitable[None]]:
        async def logged(scope: Scope, receive: Receive, send: Send) -> None:
            path = str(scope.get('path', ''))
            if scope['type'] == 'http' and '/concepts/' in path:
                code = path.rsplit('/', 1)[-1]
                self.seen.append((code, scope['query_string'].decode()))
                if code in self.refused:
                    headers = [(b'content-type', b'text/plain')]
                    await send({'type': 'http.response.start', 'status': 503, 'headers': headers})
                    await send({'type': 'http.response.body', 'body': b'refused'})
                    return
            await app(scope, receive, send)

        return logged


@pytest.fixture
def served(loaded: State) -> Iterator[Served]:
    del loaded
    served = Served()
    with serving(served.wrap(create_app())) as port:
        served.url = f'http://127.0.0.1:{port}'
        yield served


def test_a2_over_http_reads_the_cuts_codes_and_the_ten_largest_concepts_in_the_full_view(
    served: Served, tmp_path: Path, recordings: Path
) -> None:
    """Given a cut of two small concepts and a code the fixture lacks, when the check runs with `--base-url`, then the
    service is asked, in view `full`, for exactly those two codes and the ten largest concepts of the state (by the
    length of their line in concepts.jsonl), never for the code the fixture lacks, and every answer being 200 the exit
    status is 0."""
    cut = synthetic_cut(tmp_path, ['C15368', 'C13111', NOT_A_CONCEPT_OF_THE_FIXTURE])
    status, report = run(tmp_path, recordings, '--base-url', served.url, cut=cut)
    assert {code for code, _ in served.seen} == {'C15368', 'C13111', *TEN_LARGEST}
    assert {query for _, query in served.seen} == {'view=full'}
    assert report['failures'] == []
    assert status == 0


# --- what the check must not excuse or hide (review of 2026-12-20) ---


def _with_params(recordings: Path, name: str, **params: str) -> None:
    """Add request parameters to a recording `write_search` wrote."""
    path = recordings / f'{name}.json'
    recording = json.loads(path.read_text(encoding='utf-8'))
    recording['request']['params'].update({key: [value] for key, value in params.items()})
    _ = path.write_text(json.dumps(recording), encoding='utf-8')


def test_a_recorded_search_the_store_refuses_fails_naming_the_recording(
    loaded: State, tmp_path: Path, recordings: Path
) -> None:
    """A recording whose translated request is refused (a subset that is no concept of the state) cannot be compared:
    its concepts are not explained away by an empty result, the check fails naming the recording."""
    del loaded
    write_search(
        recordings, 'search-unknown-subset', Search('ewing', 'contains', ['C4835'], NOT_A_CONCEPT_OF_THE_FIXTURE)
    )
    status, report = run(tmp_path, recordings)
    assert any('search-unknown-subset' in failure for failure in report['failures']), report['failures']
    assert status == 1


def test_a_release_without_the_recorded_property_label_fails_naming_the_label(
    loaded: State, tmp_path: Path, recordings: Path
) -> None:
    """The recorded searches name FDA_UNII_Code; a release that labels no property so leaves them untested, which is a
    failure, not four requests refused alike."""
    del loaded
    release = tmp_path / 'state' / 'release.json'
    _ = release.write_text(release.read_text(encoding='utf-8').replace('FDA_UNII_Code', 'Other_Code'), encoding='utf-8')
    write_search(recordings, 'search-unexplained', Search('ewing sarcoma', 'contains', ['C13111']))
    status, report = run(tmp_path, recordings)
    assert 'FDA_UNII_Code' in report['failures'][0], report['failures']  # first, before the failures it explains
    assert len(report['failures']) > 1
    assert status == 1


def test_refused_queries_and_second_pages_without_a_key_are_listed_not_timed_as_answers(
    loaded: State, tmp_path: Path, recordings: Path
) -> None:
    """On the fixture C3262 is no concept, so A4's request for it is refused alike by both sides, and 'ewing sarcoma'
    has no second page of 10: the report lists both, and no time is recorded as a second page."""
    del loaded
    _, report = run(tmp_path, recordings)
    assert any('C3262' in entry for entry in report['parts']['A4']['refused'])
    assert any('search-contains-page-2' in entry for entry in report['parts']['A8']['refused'])
    assert not [query for query in report['parts']['A8']['queries'] if 'search-contains-page-2' in query]


def test_a_state_of_another_table_layout_stops_the_check_naming_the_layout(
    database: Database, loaded: State, tmp_path: Path, recordings: Path
) -> None:
    sql(database, 'update oncospec.states set layout = 1')
    del loaded
    with pytest.raises(SystemExit, match=r'has table layout 1; the check reads 4$'):
        _ = run(tmp_path, recordings)


@pytest.mark.parametrize('code', ['P108', 'P90', 'rdfs:label', 'P107'])
def test_no_word_reason_excuses_a_name_that_holds_the_terms_words_whole(code: str) -> None:
    """A name whose words include every word of the term is a `words` match our search returns, so its absence has a
    cause the word reasons do not name; the preferred name's copies (rdfs:label, P107 Display_Name) and the synonym
    (P90) are names too, each alone: a code not read as a name leaves its value to the other-property reason."""
    assert check_d5.word_reason(['ewing', 'sarcoma'], [{'code': code, 'value': 'Ewing Sarcoma'}]) is None


@pytest.mark.parametrize(
    ('term', 'name', 'found'),
    [
        (['identity'], 'Patient Identifier', {'reason': 'similar-word', 'words': ['identity', 'identifier']}),
        (['ewings'], 'Ewing Sarcoma', {'reason': 'similar-word', 'words': ['ewings', 'ewing']}),
        (['cellular'], 'Cells', None),  # 'cellu' and 'cells': four characters in common
        (['ewing', 'carcinomas'], 'Ewing Carcinoma', {'reason': 'any-one-word'}),  # an earlier reason comes first
    ],
)
def test_a_name_word_that_shares_its_first_five_characters_with_a_term_word_is_the_last_reason_naming_both(
    term: list[str], name: str, found: dict[str, Any] | None
) -> None:
    """`similar-word`: a name word and a term word, not equal, share their first five characters. It is the last of
    `REASONS`, and the report names the two words (term word, name word)."""
    assert check_d5.REASONS[-1] == 'similar-word'
    assert check_d5.word_reason(term, [{'code': 'P108', 'value': name}]) == found


EWING_SARCOMA: Final = {'code': 'P108', 'value': 'Ewing Sarcoma'}


@pytest.mark.parametrize(
    ('earlier', 'later', 'term', 'annotations'),
    [
        # 'ewing sarc' is inside the name 'ewing sarcoma' and only 'ewing' of its two words is a word of it
        ('part-of-word', 'any-one-word', ['ewing', 'sarc'], [EWING_SARCOMA]),
        # 'ewing' alone is a word of the name; both words are in the definition
        (
            'any-one-word',
            'definition-or-other-property',
            ['ewing', 'carcinoma'],
            [EWING_SARCOMA, {'code': 'P97', 'value': 'A carcinoma named for Ewing'}],
        ),
        # 'malignant' is in the definition; 'malignancy' (a name word) shares its first five characters
        (
            'definition-or-other-property',
            'similar-word',
            ['malignant'],
            [{'code': 'P108', 'value': 'Malignancy'}, {'code': 'P97', 'value': 'A malignant tumor'}],
        ),
    ],
)
def test_where_two_word_reasons_apply_the_one_earlier_in_reasons_is_given(
    earlier: str, later: str, term: list[str], annotations: list[dict[str, Any]]
) -> None:
    """Given annotations on which two adjacent reasons of `REASONS` both apply, when the word reason is chosen, then it
    is the earlier one. (`computed-subset`, the first, is decided before the words, in `reason`.)"""
    assert check_d5.REASONS.index(earlier) + 1 == check_d5.REASONS.index(later)
    assert check_d5.word_reason(term, annotations) == {'reason': earlier}


def test_the_order_of_the_word_reasons_is_the_order_of_reasons(monkeypatch: pytest.MonkeyPatch) -> None:
    """Given `REASONS` with the last two word reasons swapped, when a term on which both apply is explained, then
    the one now earlier is given: the check takes its closed list and its order from `REASONS`, and from nowhere
    else."""
    swapped = ('computed-subset', 'part-of-word', 'any-one-word', 'similar-word', 'definition-or-other-property')
    monkeypatch.setattr(check_d5, 'REASONS', swapped)
    annotations = [{'code': 'P108', 'value': 'Malignancy'}, {'code': 'P97', 'value': 'A malignant tumor'}]
    assert check_d5.word_reason(['malignant'], annotations) == {
        'reason': 'similar-word',
        'words': ['malignant', 'malignancy'],
    }


@pytest.mark.parametrize(
    ('term', 'others'),
    [
        (['ewing', 'carcinoma'], [{'code': 'P97', 'value': 'Named for Ewing'}]),  # one of two words
        (['ewing', 'carcinoma'], [{'code': 'P97', 'value': 'Ewing'}, {'code': 'P98', 'value': 'A carcinoma'}]),  # split
    ],
)
def test_definition_or_other_property_needs_every_term_word_in_one_other_annotation(
    term: list[str], others: list[dict[str, Any]]
) -> None:
    """Given a term of two words of which no other annotation holds both, when the word reason is chosen, then none is
    given: one word in common, or the words spread over two annotations, is not a match."""
    assert check_d5.word_reason(term, others) is None


def test_definition_or_other_property_is_given_when_one_other_annotation_holds_every_term_word() -> None:
    """The positive side of the two cases above: both words in one annotation, in any order."""
    found = check_d5.word_reason(['ewing', 'carcinoma'], [{'code': 'P97', 'value': 'A carcinoma named for Ewing'}])
    assert found == {'reason': 'definition-or-other-property'}


def test_a_name_that_holds_every_term_word_leaves_no_any_one_word_reason_beside_a_partial_name() -> None:
    """Given a name with every word of the term (a match) and another name with only one, when the word reason is
    chosen, then none is given: the match is ours, so the partial name explains nothing."""
    names = [{'code': 'P108', 'value': 'Ewing Sarcoma'}, {'code': 'P90', 'value': 'Ewing Tumor'}]
    assert check_d5.word_reason(['ewing', 'sarcoma'], names) is None


def test_similar_word_names_the_first_pair_in_term_order_then_annotation_order() -> None:
    """Given two term words and two names each with a similar word, when the word reason is chosen, then the pair is the
    first term word's with the first name's first similar word, not the last pair and not the first name's pair."""
    names = [
        {'code': 'P108', 'value': 'Ewing Sarcoma'},
        {'code': 'P90', 'value': 'Patient Identifier Identified'},
        {'code': 'P90', 'value': 'Identification'},
    ]
    found = check_d5.word_reason(['identity', 'ewings'], names)
    assert found == {'reason': 'similar-word', 'words': ['identity', 'identifier']}


@pytest.mark.parametrize('code', ['P108', 'P90', 'rdfs:label', 'P107'])
def test_similar_word_reads_a_name_and_the_preferred_names_copies(code: str) -> None:
    """Each name code, alone, gives the reason with its word."""
    found = check_d5.word_reason(['identity'], [{'code': code, 'value': 'Identifier'}])
    assert found == {'reason': 'similar-word', 'words': ['identity', 'identifier']}


def test_similar_word_does_not_read_an_annotation_that_is_not_a_name() -> None:
    """A definition with a similar word is not a name: nothing is given."""
    assert check_d5.word_reason(['identity'], [{'code': 'P97', 'value': 'The identifier of a patient'}]) is None


# --- a refusal on one side only ---

REFUSALS: Final = {
    'the store refuses a completion': (queries, 'complete'),
    'the store refuses a search': (queries, 'search'),
    'the reference refuses a completion': (Reference, 'complete'),
    'the reference refuses a search': (Reference, 'search'),
}


def _refusing_ewing(original: Callable[..., Any], *, asynchronous: bool) -> Callable[..., Any]:
    """`original`, refusing (`QueryError`) every call whose text is about 'ewing'; async if `original` is."""

    def check(args: tuple[object, ...], kwargs: dict[str, object]) -> None:
        text = kwargs.get('text', next((arg for arg in args if isinstance(arg, str)), ''))
        if 'ewing' in str(text).lower():
            raise QueryError('refused')

    def refusing(*args: object, **kwargs: object) -> object:
        check(args, kwargs)
        return original(*args, **kwargs)

    async def refusing_async(*args: object, **kwargs: object) -> object:
        check(args, kwargs)
        return await original(*args, **kwargs)

    return refusing_async if asynchronous else refusing


@pytest.mark.parametrize('refusal', list(REFUSALS))
def test_a_query_one_side_refuses_and_the_other_answers_fails_naming_the_query(
    loaded: State, tmp_path: Path, recordings: Path, monkeypatch: pytest.MonkeyPatch, refusal: str
) -> None:
    """Given the store, or the reference, refusing every query about 'ewing' while the other answers it, when the
    check runs, then it exits 1 and a failure names the query: both refusing alike is agreement (the control in
    `test_refused_queries_and_second_pages_without_a_key_are_listed_not_timed_as_answers`), one refusing is not."""
    del loaded
    owner, name = REFUSALS[refusal]
    monkeypatch.setattr(owner, name, _refusing_ewing(getattr(owner, name), asynchronous=owner is queries))
    status, report = run(tmp_path, recordings)
    assert any('ewing' in failure.lower() for failure in report['failures']), report['failures']
    assert status == 1


# --- A8's second page, by the first page's key ---


def _a8_page_two_of_ewing_sarcoma(monkeypatch: pytest.MonkeyPatch) -> None:
    """A8 asks 'ewing sarcoma' two a page and then for the second page: 'words' holds more than two."""
    request = A8Request('search-contains-page-2', 'ewing sarcoma', size=2, page=2)
    monkeypatch.setattr(check_d5, 'A8_REQUESTS', (request,))


def test_a_second_page_asked_by_the_first_pages_key_is_timed_and_agrees(
    loaded: State, tmp_path: Path, recordings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control of the next: the second page of 'ewing sarcoma' by words is asked for and the reference agrees."""
    del loaded
    _a8_page_two_of_ewing_sarcoma(monkeypatch)
    status, report = run(tmp_path, recordings)
    assert 'A8 search-contains-page-2 words' in report['parts']['A8']['queries']
    assert report['failures'] == []
    assert status == 0


def test_a_second_page_the_reference_answers_otherwise_fails_naming_the_request(
    loaded: State, tmp_path: Path, recordings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given the reference dropping the first hit of a page after a key (and answering the first pages as the store
    does), when the check asks for the second page, then it exits 1 and a failure names the request."""
    del loaded
    _a8_page_two_of_ewing_sarcoma(monkeypatch)
    original = Reference.search

    def patched(self: Reference, *, after: SearchKey | None = None, **rest: Any) -> SearchPage:  # noqa: ANN401
        page = original(self, after=after, **rest)
        return replace(page, hits=page.hits[1:]) if after is not None else page

    monkeypatch.setattr(Reference, 'search', patched)
    status, report = run(tmp_path, recordings)
    assert any('A8 search-contains-page-2 words' in failure for failure in report['failures']), report['failures']
    assert status == 1


# --- the recordings read ---


def _moved_off_ncit(recordings: Path, name: str) -> None:
    path = recordings / f'{name}.json'
    recording = json.loads(path.read_text(encoding='utf-8'))
    recording['request']['path'] = '/api/v1/concept/other_1.0/search'
    _ = path.write_text(json.dumps(recording), encoding='utf-8')


def test_a_recording_of_another_terminology_is_skipped_and_the_ones_after_it_are_read(
    loaded: State, tmp_path: Path, recordings: Path
) -> None:
    """Given a recording on a path that is not NCIt's, whose concept we lack with no reason, and an NCIt one after it
    (by name) in the same case, when the check runs, then only the NCIt one fails; the first fails too once it is on
    NCIt's path (the control)."""
    del loaded
    for name in ('search-a-elsewhere', 'search-z-ncit'):
        write_search(recordings, name, Search('ewing sarcoma', 'contains', ['C13111']))
    status, report = run(tmp_path, recordings)
    assert status == 1
    assert [failure for failure in report['failures'] if 'search-a-elsewhere' in failure]

    _moved_off_ncit(recordings, 'search-a-elsewhere')
    status, report = run(tmp_path, recordings)
    assert [('search-z-ncit' in failure, 'search-a-elsewhere' in failure) for failure in report['failures']] == [
        (True, False)
    ]
    assert status == 1


def test_the_recordings_are_reported_in_the_order_of_their_names_however_the_directory_lists_them(
    loaded: State, tmp_path: Path, recordings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given three recordings of a concept we lack and a filesystem that lists them last name first (no order is
    promised by one), when the check runs, then the report lists the absences by recording name, so two runs on two
    machines report alike."""
    del loaded
    names = ['search-a', 'search-b', 'search-c']
    for name in names:
        write_search(recordings, name, Search('malignant', 'contains', ['C4835']))
    listing = Path.glob

    def backwards(directory: Path, pattern: str) -> Iterator[Path]:
        return iter(sorted(listing(directory, pattern), reverse=True))

    monkeypatch.setattr(Path, 'glob', backwards)
    _, report = run(tmp_path, recordings)
    assert [entry['recording'] for entry in report['parts']['A8']['explained']] == names


@pytest.mark.parametrize('property_name', ['Neoplastic_Status', 'P363'])
def test_a_recorded_property_is_run_on_its_p_code_whether_recorded_by_label_or_by_code(
    loaded: State, tmp_path: Path, recordings: Path, property_name: str
) -> None:
    """Given a recording of the property Neoplastic_Status (P363's label in the release) or P363 itself, with value
    Malignant, which returned C4835, when the check runs, then the request is run on P363 and returns C4835: nothing
    is refused or absent. An untranslated label would be refused as a property the state lacks, and fail."""
    del loaded
    write_search(recordings, 'search-property', Search(None, 'contains', ['C4835']))
    _with_params(recordings, 'search-property', property=property_name, value='Malignant')
    status, report = run(tmp_path, recordings)
    assert report['failures'] == []
    assert report['parts']['A8']['explained'] == []
    assert status == 0


def test_a_recorded_search_without_a_type_is_read_as_contains(loaded: State, tmp_path: Path, recordings: Path) -> None:
    """EVS's default is `contains`: 'ewing sarc' without a type is run as `words`, which lacks C4835, and the absence
    is listed as part of a word (as `startsWith` it would be found and nothing listed)."""
    del loaded
    write_search(recordings, 'search-untyped', Search('ewing sarc', 'contains', ['C4835']))
    path = recordings / 'search-untyped.json'
    recording = json.loads(path.read_text(encoding='utf-8'))
    del recording['request']['params']['type']
    _ = path.write_text(json.dumps(recording), encoding='utf-8')
    status, report = run(tmp_path, recordings)
    assert report['parts']['A8']['explained'] == [
        {'recording': 'search-untyped', 'code': 'C4835', 'reason': 'part-of-word'}
    ]
    assert status == 0


FILTERED: Final = {
    'in the status given but not retired: no word reason applies': (
        {'conceptStatus': 'Retired_Concept'},
        'malignant',
        None,
    ),
    'out of the status and property filters together': (
        {'conceptStatus': 'Retired_Concept', 'property': 'Neoplastic_Status', 'value': 'Malignant'},
        'malignant',
        None,
    ),
    'in the property filter: the words explain it': (
        {'property': 'Neoplastic_Status', 'value': 'Malignant'},
        'malignant',
        'definition-or-other-property',
    ),
}


@pytest.mark.parametrize('case', list(FILTERED))
def test_a_word_reason_applies_only_to_a_concept_the_recordings_filters_keep(
    loaded: State, tmp_path: Path, recordings: Path, case: str
) -> None:
    """C4835 has P363 'Malignant' and is not retired. Recorded for the term 'malignant' (which no name of it holds)
    with filters, its absence is explained by the words only if the filters keep it: a status it lacks, alone or with
    the property, leave it a failure; the property it has leaves the words to explain it."""
    del loaded
    params, term, reason = FILTERED[case]
    write_search(recordings, 'search-filtered', Search(term, 'contains', ['C4835']))
    _with_params(recordings, 'search-filtered', **params)
    status, report = run(tmp_path, recordings)
    if reason is None:
        assert any('C4835' in failure for failure in report['failures']), report['failures']
        assert status == 1
    else:
        assert report['failures'] == []
        assert [entry['reason'] for entry in report['parts']['A8']['explained']] == [reason]
        assert status == 0


def test_the_population_a_property_filter_is_checked_against_does_not_keep_the_subset_filter(
    loaded: State, tmp_path: Path, recordings: Path
) -> None:
    """C12578 (cell, source CDISC) is no member of C126659 and does not match 'pithel' without it either. Recorded for
    'pithel' in that subset with the property filter it satisfies, its absence is part-of-word: the filters keep it, the
    subset being what the search was limited to, not what the concept must be in."""
    del loaded
    write_search(recordings, 'search-subset-property', Search('pithel', 'contains', ['C12578'], 'C126659'))
    _with_params(recordings, 'search-subset-property', property='Contributing_Source', value='CDISC')
    status, report = run(tmp_path, recordings)
    assert report['failures'] == []
    assert [entry['reason'] for entry in report['parts']['A8']['explained']] == ['part-of-word']
    assert status == 0


def test_a_recorded_concept_that_is_no_concept_of_the_state_is_a_failure_not_a_crash(
    loaded: State, tmp_path: Path, recordings: Path
) -> None:
    """A recorded code the state lacks has no annotations to explain its absence: the check fails naming it."""
    del loaded
    write_search(recordings, 'search-unknown', Search('ewing sarcoma', 'contains', [NOT_A_CONCEPT_OF_THE_FIXTURE]))
    status, report = run(tmp_path, recordings)
    assert [NOT_A_CONCEPT_OF_THE_FIXTURE in failure for failure in report['failures']] == [True]
    assert status == 1


# --- the state to check ---


def test_a_state_that_is_not_loaded_stops_the_check_naming_it(loaded: State, tmp_path: Path, recordings: Path) -> None:
    """Given the manifest of a version the database does not hold, the check stops, saying which is not loaded."""
    del loaded
    manifest = tmp_path / 'state' / 'manifest.json'
    changed = {**json.loads(manifest.read_text(encoding='utf-8')), 'version': '0.0'}
    _ = manifest.write_text(json.dumps(changed), encoding='utf-8')
    with pytest.raises(SystemExit, match=r'ncit@0\.0 is not loaded'):
        _ = run(tmp_path, recordings)


# --- the timing: counted and judged by the rule, on a clock the test makes (no real time is asserted) ---

EPSILON: Final = 0.001


def _timer(*seconds: float, query: str = 'q') -> check_d5._Timer:  # pyright: ignore[reportPrivateUsage]
    timer = check_d5._Timer()  # pyright: ignore[reportPrivateUsage]
    for value in seconds:
        timer.add(query, value)
    return timer


def _parts(**timers: check_d5._Timer) -> dict[str, check_d5._Timer]:  # pyright: ignore[reportPrivateUsage]
    return {'A4': _timer(0.0), **timers}


def _limits(parts: dict[str, check_d5._Timer]) -> list[str]:  # pyright: ignore[reportPrivateUsage]
    return check_d5._limits(parts)  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize(
    ('part', 'message'),
    [
        ('A15', 'A15: p95 201.0 ms over 200 ms'),
        ('A8', 'A8: p95 1001.0 ms over 1000 ms'),
        ('A2', 'A2: p95 301.0 ms over 300 ms'),
    ],
)
def test_a_p95_over_the_limit_is_a_failure_naming_the_part_and_one_at_or_under_it_is_not(
    part: str, message: str
) -> None:
    """Given the passes of a part whose p95 (nearest rank) is just over, at, or just under its limit, then only the
    first is a failure; it names the part, the p95 and the limit in milliseconds."""
    limit = check_d5.LIMITS[part]
    assert _limits(_parts(**{part: _timer(limit - EPSILON)})) == []
    assert _limits(_parts(**{part: _timer(limit)})) == []
    assert _limits(_parts(**{part: _timer(limit + EPSILON)})) == [message]


def test_the_p95_is_the_nearest_rank_so_the_slowest_of_twenty_passes_is_not_judged() -> None:
    """Of twenty passes the p95 is the nineteenth; the twentieth, however slow, is the max, judged by A2 and A4 only."""
    slowest = [*([0.01] * 19), 100.0]
    assert _limits(_parts(A15=_timer(*slowest))) == []
    nineteenth = [*([0.01] * 18), 5.0, 100.0]
    assert _limits(_parts(A15=_timer(*nineteenth)))


def test_an_a4_page_over_its_limit_is_a_failure_naming_the_query_even_among_fast_pages() -> None:
    """A4 is judged per page: the slowest pass of each query, not a percentile of them all."""
    limit = check_d5.LIMITS['A4']
    fast = [0.001] * 30
    parts = {'A4': _timer(*fast, limit + EPSILON, query='A4 C3262 page 2')}
    parts['A4'].add('A4 C3262 page 1', limit)
    assert _limits(parts) == ['A4 C3262 page 2: 301.0 ms over 300 ms']
    assert _limits({'A4': _timer(*fast, limit)}) == []


def test_a2s_slowest_answer_over_its_deadline_is_a_failure_though_its_p95_is_within_its_limit() -> None:
    """Twenty answers at 0.1 s and one at just over A2_LIMIT: the p95 is 0.1 s; the max misses the deadline. At the
    deadline exactly there is no failure."""
    typical = [0.1] * 20
    over = check_d5.A2_LIMIT + 0.01
    assert _limits(_parts(A2=_timer(*typical, over))) == ['A2: max 2.01 s over A2_LIMIT 2.0 s']
    assert _limits(_parts(A2=_timer(*typical, check_d5.A2_LIMIT))) == []


def test_a2_without_a_time_because_every_answer_was_refused_is_not_judged() -> None:
    assert _limits(_parts(A2=_timer())) == []


def test_a_summary_is_in_milliseconds_to_two_decimals_with_the_count_and_the_nearest_rank_percentiles() -> None:
    assert reports.summary([0.0456789, 0.001, 0.0123456]) == {
        'n': 3,
        'p50': 12.35,
        'p95': 45.68,
        'p99': 45.68,
        'max': 45.68,
    }


def test_a_timed_run_fails_on_a_missed_limit_and_an_untimed_run_does_not_judge_it(
    loaded: State, tmp_path: Path, recordings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given limits no pass can meet (below zero seconds), when the check runs timed, then it exits 1 with a failure
    for each part; the same run with `--untimed` exits 0 (the control: the run is otherwise clean). No time is
    asserted: only that a run which is not `--untimed` applies the limits."""
    del loaded
    monkeypatch.setattr(check_d5, 'LIMITS', dict.fromkeys(check_d5.LIMITS, -1.0))
    status, report = run(tmp_path, recordings)
    assert (status, report['failures']) == (0, [])

    args = ['--passes', '1', str(tmp_path / 'state'), str(recordings), str(COMMITTED_CUT), str(tmp_path / 'timed.json')]
    assert check_d5.main(args) == 1
    timed = json.loads((tmp_path / 'timed.json').read_text(encoding='utf-8'))
    assert timed['timed'] is True
    assert {failure.split(':')[0].split()[0] for failure in timed['failures']} == {'A15', 'A8', 'A4'}


@final
class Ticking:
    """A clock that advances a quarter second at each reading, so each timed pass lasts exactly 0.25 s."""

    def __init__(self) -> None:
        self.now: float = 0.0

    def perf_counter(self) -> float:
        self.now += 0.25
        return self.now


def test_each_query_runs_once_to_warm_up_and_then_once_a_pass_each_pass_timed_by_its_own_start_and_end(
    loaded: State, tmp_path: Path, recordings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given three passes and one text to complete, then the store is asked four times (a warm-up and three passes),
    and on a clock that moves 0.25 s a reading every pass of every query of A15, A8 and A4 took 250 ms."""
    del loaded
    monkeypatch.setattr(check_d5, 'A15_TEXTS', ('ewing',))
    monkeypatch.setattr(check_d5, 'time', Ticking())
    asked: list[str] = []
    complete = queries.complete

    async def counting(connection: Connection, state: State, text: str, limit: int) -> list[Hit]:
        asked.append(text)
        return await complete(connection, state, text, limit)

    monkeypatch.setattr(queries, 'complete', counting)
    _, report = run(tmp_path, recordings, '--passes', '3')
    assert asked == ['ewing'] * 4
    for part in ('A15', 'A8', 'A4'):
        summaries = report['parts'][part]['queries'].values()
        assert {(summary['n'], summary['p50'], summary['max']) for summary in summaries} == {(3, 250.0, 250.0)}, part


@final
class Scripted:
    """A clock under which the timed passes last, in turn, the given numbers of milliseconds."""

    def __init__(self, milliseconds: list[int]) -> None:
        self.readings: Iterator[float] = (
            reading for index, lasts in enumerate(milliseconds) for reading in (index, index + lasts / 1000)
        )

    def perf_counter(self) -> float:
        return next(self.readings)


def test_the_report_gives_the_passes_and_each_percentile_of_them_per_query_and_per_part(
    loaded: State, tmp_path: Path, recordings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given 100 passes of two completions, lasting 1 to 100 ms and 101 to 200 ms, when the check runs, then the report
    says 100 passes and gives p50, p95, p99 and max (nearest rank; p50 the median) of each query's 100 passes and of the
    part's 200, all four apart."""
    del loaded
    monkeypatch.setattr(check_d5, 'A15_TEXTS', ('ewing', 'aspirin'))
    monkeypatch.setattr(check_d5, 'A8_REQUESTS', ())
    monkeypatch.setattr(check_d5, 'A4_REQUESTS', ())
    monkeypatch.setattr(check_d5, 'time', Scripted(list(range(1, 201))))
    _, report = run(tmp_path, recordings, '--passes', '100')
    assert report['passes'] == 100
    part = dict(report['parts']['A15'])
    queries_timed = part.pop('queries')
    del part['refused']
    assert queries_timed == {
        'ewing': {'n': 100, 'p50': 50.5, 'p95': 95.0, 'p99': 99.0, 'max': 100.0},
        'aspirin': {'n': 100, 'p50': 150.5, 'p95': 195.0, 'p99': 199.0, 'max': 200.0},
    }
    assert part == {'n': 200, 'p50': 100.5, 'p95': 190.0, 'p99': 198.0, 'max': 200.0}


# --- A2 over HTTP, what it reads and reports ---

A2_CUT: Final = ['C12578', 'C6621', 'C3810']


def test_a2_reads_each_code_once_to_warm_up_and_once_a_pass_in_the_order_of_their_numbers(
    served: Served, tmp_path: Path, recordings: Path
) -> None:
    """Given a cut of C12578, C6621 and C3810 (in the text order C12578, C3810, C6621; by number C3810, C6621, C12578)
    and two passes, then each code is asked three times, the cut's codes first and in the order of their numbers, and
    the report counts the twelve codes and names A2's deadline."""
    cut = synthetic_cut(tmp_path, A2_CUT)
    _, report = run(tmp_path, recordings, '--passes', '2', '--base-url', served.url, cut=cut)
    assert set(Counter(code for code, _ in served.seen).values()) == {3}
    assert list(dict.fromkeys(code for code, _ in served.seen))[:3] == ['C3810', 'C6621', 'C12578']
    a2 = report['parts']['A2']
    assert set(a2['queries']) == {'C12578', 'C6621', 'C3810', *TEN_LARGEST}
    assert (a2['codes'], a2['limit']) == (12, check_d5.A2_LIMIT)


def test_a2_over_a_base_url_with_a_trailing_slash_asks_the_same_paths(
    served: Served, tmp_path: Path, recordings: Path
) -> None:
    status, report = run(tmp_path, recordings, '--base-url', f'{served.url}/')
    assert report['failures'] == []
    assert status == 0


def test_a2_passes_are_timed_from_each_requests_start_to_the_end_of_its_answer(
    served: Served, tmp_path: Path, recordings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a clock that moves 0.25 s a reading, each timed answer took 250 ms (the warm-up is not timed)."""
    monkeypatch.setattr(check_d5, 'time', Ticking())
    _, report = run(tmp_path, recordings, '--base-url', served.url)
    summaries = report['parts']['A2']['queries'].values()
    assert {(summary['n'], summary['p50']) for summary in summaries} == {(1, 250.0)}


def test_a2_with_every_answer_refused_lists_each_refusal_and_reports_no_times(
    served: Served, tmp_path: Path, recordings: Path
) -> None:
    """Given the service refusing every concept (503), when the check runs with `--base-url`, then it exits 1, each
    refusal is a failure naming its concept (the last one too: a refusal does not end the part), and no time is
    reported for an answer that was refused."""
    served.refused.update(json.loads(COMMITTED_CUT.read_text(encoding='utf-8'))['concepts'], TEN_LARGEST)
    status, report = run(tmp_path, recordings, '--base-url', served.url)
    assert report['parts']['A2']['queries'] == {}
    assert {failure for failure in report['failures'] if failure.startswith('A2 C')} >= {'A2 C12578: HTTP 503'}
    assert status == 1


def test_a_timed_pass_runs_without_the_checks_own_garbage_collection() -> None:
    """Given a query timed in passes, then Python's cyclic collector is off while each pass runs and on again after:
    a collection over the reference's in-memory release (about 0.5 s) would otherwise be timed as the store's
    (D5's three pages of C3262 at 540 to 880 ms, 25 Dec 2026)."""
    enabled: list[bool] = []

    async def call() -> str:
        enabled.append(gc.isenabled())
        return 'answer'

    check = check_d5._Check(cast('Any', None), cast('Any', None), cast('Any', None), {}, passes=3)  # pyright: ignore[reportPrivateUsage]
    timer = check_d5._Timer()  # pyright: ignore[reportPrivateUsage]

    assert asyncio.run(check.timed(timer, 'q', call)) == 'answer'
    assert enabled == [True, False, False, False]
    assert gc.isenabled()
