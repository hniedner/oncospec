# pyright: reportAny=false, reportExplicitAny=false
"""`scripts/check_d5.py <state-dir> <recordings-dir> <cut.json> <report.json> [--base-url URL] [--passes N]
[--untimed]`: D5's check of the store against its reference evaluation, the closure, the recordings and A2 over HTTP
(M0.3 PR F), run here on the committed fixture, loaded, with `--untimed --passes 1`.

Each failure the check must detect is shown by changing one thing and expecting exit 1 with the failure naming it:
the store or the reference answers differently (patched in this process), the descendants' pages do not add up or
repeat a code, a closure row of the loaded state is altered, a recorded concept is absent from our results with no
reason, an A2 answer over HTTP is not 200. No test asserts a time: limits are judged on the full run only, and
`--untimed` is what the tests use, so a missed limit is not tested here.

Not seen by these tests: the full release (the run on it is recorded by hand), the limits themselves.
"""

from dataclasses import replace
import json
import threading
import time
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import NamedTuple
from typing import final

import pytest
import uvicorn

from oncospec import queries
from oncospec.queries import Hit
from oncospec.service import create_app
from scripts import check_d5
from scripts.reference_queries import Reference
from tests.service_support import ROOT
from tests.service_support import sql

if TYPE_CHECKING:
    from collections.abc import Awaitable
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from starlette.types import ASGIApp
    from starlette.types import Receive
    from starlette.types import Scope
    from starlette.types import Send

    from oncospec.queries import Connection
    from oncospec.queries import DescendantsPage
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

    term: str
    kind: str
    codes: list[str]
    subset: str | None = None


def write_search(directory: Path, name: str, search: Search) -> None:
    """A recording of one EVS search in nci-sip-mcp's shape (`request.params`, `response.body.concepts`)."""
    params: dict[str, list[str]] = {
        'term': [search.term],
        'type': [search.kind],
        'fromRecord': ['0'],
        'pageSize': ['10'],
    }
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
        assert {'p50', 'p95', 'max'} <= set(report['parts'][part]), part
    assert report['machine']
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
    'complete, one code added': ('complete', _extra_hit),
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
    assert any('ewing' in failure.lower() for failure in report['failures']), report['failures']
    assert status == 1


# --- descendants paged to the end ---


def _same(page: DescendantsPage) -> DescendantsPage:
    return page


def _total_one_more_than_the_pages(page: DescendantsPage) -> DescendantsPage:
    return replace(page, total=page.total + 1)


def _first_descendant_twice(page: DescendantsPage) -> DescendantsPage:
    descendants = [page.descendants[0], *page.descendants]
    return replace(page, descendants=descendants, total=len(descendants))


type Tamper = Callable[[DescendantsPage], DescendantsPage]


@pytest.fixture
def descendants_of_the_fixtures_c4835(monkeypatch: pytest.MonkeyPatch) -> Callable[[Tamper], None]:
    """Make A4's two codes (C3262 and C4817, which the fixture lacks) answer as C4835 (two descendants), in the store
    and in the reference alike, each page passed through `tamper`: so store and reference agree and only the pages'
    own consistency is left to fail. It patches the attributes `oncospec.queries.descendants` and
    `Reference.descendants`: the script must call both through them."""

    def install(tamper: Tamper) -> None:
        def mapped(code: str) -> str:
            return 'C4835' if code in {'C3262', 'C4817'} else code

        stored = queries.descendants
        referenced = Reference.descendants

        async def store(  # noqa: PLR0913 - the parameters of `queries.descendants`
            connection: Connection,
            state: State,
            code: str,
            *,
            max_depth: int | None = None,
            after: tuple[int, str] | None = None,
            limit: int,
        ) -> DescendantsPage:
            page = await stored(connection, state, mapped(code), max_depth=max_depth, after=after, limit=limit)
            return tamper(page)

        def reference(
            self: Reference,
            code: str,
            *,
            max_depth: int | None = None,
            after: tuple[int, str] | None = None,
            limit: int,
        ) -> DescendantsPage:
            return tamper(referenced(self, mapped(code), max_depth=max_depth, after=after, limit=limit))

        monkeypatch.setattr(queries, 'descendants', store)
        monkeypatch.setattr(Reference, 'descendants', reference)

    return install


def test_descendants_whose_pages_add_up_to_the_total_without_repeats_pass(
    loaded: State,
    tmp_path: Path,
    recordings: Path,
    descendants_of_the_fixtures_c4835: Callable[[Tamper], None],
) -> None:
    """The control of the two below: with A4's codes answered as C4835's two descendants, the check runs A4 on them
    and finds nothing wrong."""
    del loaded
    descendants_of_the_fixtures_c4835(_same)
    status, report = run(tmp_path, recordings)
    assert report['failures'] == []
    assert status == 0


@pytest.mark.parametrize('tamper', [_total_one_more_than_the_pages, _first_descendant_twice])
def test_descendants_that_do_not_add_up_to_the_total_or_repeat_a_code_fail(
    loaded: State,
    tmp_path: Path,
    recordings: Path,
    descendants_of_the_fixtures_c4835: Callable[[Tamper], None],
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


# --- "explained": every recorded concept is in our results or its absence has a reason ---

# The reason, the recorded request (term, EVS type, subset) and the one recorded concept our results lack, each read
# off the built fixture: C4835 'Bone Ewing Sarcoma' has P363 'Malignant' and no such name; C12578 'Epithelial Cell'
# holds 'pithel' inside a word; 'ewing' is a word of C4835's names, 'carcinoma' none; C6621 matches 'bone ewing
# sarcoma' but is not a member of C126659, which C4835 is.
REASONS: Final = {
    'definition-or-other-property': ('malignant', 'contains', None, 'C4835'),
    'part-of-word': ('pithel', 'contains', None, 'C12578'),
    'any-one-word': ('ewing carcinoma', 'contains', None, 'C4835'),
    'computed-subset': ('bone ewing sarcoma', 'contains', 'C126659', 'C6621'),
}


@pytest.mark.parametrize('reason', list(REASONS))
def test_a_recorded_concept_we_lack_is_explained_by_its_reason_and_the_report_lists_it(
    loaded: State, tmp_path: Path, recordings: Path, reason: str
) -> None:
    """Given a recording whose concept our whole result set lacks, for a reason the state's files show, when the check
    runs, then it exits 0 and the report lists the concept with that reason."""
    del loaded
    term, kind, subset, code = REASONS[reason]
    write_search(recordings, 'search-explained', Search(term, kind, [code], subset))
    status, report = run(tmp_path, recordings)
    assert report['failures'] == []
    listed = json.dumps(report['parts']['A8'])
    assert code in listed
    assert reason in listed
    assert status == 0


def test_a_recorded_concept_we_lack_with_no_reason_fails_naming_it(
    loaded: State, tmp_path: Path, recordings: Path
) -> None:
    """Given a recording of 'ewing sarcoma' whose concepts are C4835 (we have it) and C13111 ('Retired Anatomy
    Concepts': no word of it is in any of its names or values), when the check runs, then it exits 1 and the failure
    names C13111 and not C4835."""
    del loaded
    write_search(recordings, 'search-unexplained', Search('ewing sarcoma', 'contains', ['C4835', 'C13111']))
    status, report = run(tmp_path, recordings)
    assert report['failures']
    assert all('C13111' in failure for failure in report['failures']), report['failures']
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
    server = uvicorn.Server(uvicorn.Config(served.wrap(create_app()), host='127.0.0.1', port=0, log_level='warning'))
    thread = threading.Thread(target=server.run)
    thread.start()
    try:
        deadline = time.monotonic() + 15
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert server.started
        served.url = f'http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}'
        yield served
    finally:
        server.should_exit = True
        thread.join()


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


def test_a2_over_http_with_the_committed_cut_reads_every_code_of_the_cut_the_fixture_has(
    served: Served, tmp_path: Path, recordings: Path
) -> None:
    """The committed cut holds 31 concepts, all in the fixture."""
    cut_codes = set(json.loads(COMMITTED_CUT.read_text(encoding='utf-8'))['concepts'])
    status, report = run(tmp_path, recordings, '--base-url', served.url)
    assert {code for code, _ in served.seen} == cut_codes
    assert report['failures'] == []
    assert status == 0


def test_an_a2_answer_that_is_not_200_fails_naming_the_concept(
    served: Served, tmp_path: Path, recordings: Path
) -> None:
    """Given the service refusing one concept (503), when the check runs with `--base-url`, then it exits 1 and the
    failure names that concept; the others were read (the control above lists no failure)."""
    served.refused.add('C12578')
    status, report = run(tmp_path, recordings, '--base-url', served.url)
    assert any('C12578' in failure for failure in report['failures']), report['failures']
    assert status == 1


# --- what the check must not excuse or hide (review of 2026-12-20) ---


def _with_params(recordings: Path, name: str, **params: str) -> None:
    """Add request parameters to a recording `write_search` wrote."""
    path = recordings / f'{name}.json'
    recording = json.loads(path.read_text(encoding='utf-8'))
    recording['request']['params'].update({key: [value] for key, value in params.items()})
    _ = path.write_text(json.dumps(recording), encoding='utf-8')


def test_a_concept_the_recordings_other_filters_exclude_is_not_explained_by_its_words(
    loaded: State, tmp_path: Path, recordings: Path
) -> None:
    """Given 'ewing sarcoma' recorded with status Retired_Concept and C4835, which is not retired: its absence comes
    from the status filter, so no word reason may excuse it (its name holds the term), and the check fails naming it."""
    del loaded
    write_search(recordings, 'search-retired', Search('ewing sarcoma', 'contains', ['C4835']))
    _with_params(recordings, 'search-retired', conceptStatus='Retired_Concept')
    status, report = run(tmp_path, recordings)
    assert any('C4835' in failure for failure in report['failures']), report['failures']
    assert status == 1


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
    status, report = run(tmp_path, recordings)
    assert any('FDA_UNII_Code' in failure for failure in report['failures']), report['failures']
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
    with pytest.raises(SystemExit, match='layout 1'):
        _ = run(tmp_path, recordings)


@pytest.mark.parametrize(
    ('term', 'annotations'),
    [
        (['ewing', 'sarcoma'], [{'code': 'P108', 'value': 'Ewing Sarcoma'}]),
        (
            ['ewing', 'sarcoma'],
            [{'code': 'P108', 'value': 'Sarcoma, Ewing'}, {'code': 'rdfs:label', 'value': 'Ewing Sarcoma'}],
        ),
        (
            ['ewing', 'sarcoma'],
            [{'code': 'P108', 'value': 'Sarcoma, Ewing'}, {'code': 'P107', 'value': 'Ewing Sarcoma'}],
        ),
    ],
)
def test_no_word_reason_excuses_a_name_that_holds_the_terms_words_whole(
    term: list[str], annotations: list[dict[str, str]]
) -> None:
    """A name whose words include every word of the term is a `words` match our search returns, so its absence has a
    cause the word reasons do not name; the preferred name's copies (rdfs:label, P107 Display_Name) are names too."""
    assert check_d5.word_reason(term, annotations) is None
