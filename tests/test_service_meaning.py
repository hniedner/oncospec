# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (the answers are JSON)
"""Behaviour of `GET /semantic/search` (S1, #42), through the service: the answer, the pages, the cursor, the request,
the filters (#203), and a release without an index.

The model and the releases are the tests' own (tests/meaning_support.py), so which concepts are near a text is worked
out from what is written there. How the search behaves when it is slow, many, or the server fails under it is in
test_service_meaning_load.py; the command, and the refusals to start, in test_index_meaning.py; the rules all routes
share (tag, 304, HEAD, trace context, cross-origin, 405, problem types) in test_service_http.py,
test_service_problems.py and test_service_two_states.py.
"""

from dataclasses import dataclass
import hashlib
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from urllib.parse import parse_qs
from urllib.parse import urlencode
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
import pytest
import schemathesis

from oncospec import search
from oncospec import store
from oncospec.meaning import MeaningIndex
from oncospec.service import create_app
from tests.meaning_support import LONG_TEXT
from tests.meaning_support import NEAREST_STEPS
from tests.meaning_support import SMALL_NEAREST
from tests.meaning_support import WordModel
from tests.meaning_support import build_release
from tests.meaning_support import main_release
from tests.meaning_support import make_index
from tests.meaning_support import semantic
from tests.meaning_support import small_release
from tests.ncit_support import klass
from tests.service_support import BAD_CURSORS
from tests.service_support import CONTRACT
from tests.service_support import OUTSIDE_THE_CONTRACTS_FORM
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import concept_path
from tests.service_support import cursor_holding
from tests.service_support import cursor_of
from tests.service_support import item_of
from tests.service_support import load_registry_state
from tests.service_support import made_role
from tests.service_support import parts_of
from tests.store_support import FIXTURE_VERSION
from tests.store_support import REGISTRY_VERSION
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import load_current
from tests.store_support import made_database

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from httpx2 import Response

    from oncospec.store import State
    from tests.service_support import Reader
    from tests.store_support import Database

PAGE: Final = 20
MAIN: Final = f'ncit@{FIXTURE_VERSION}'
SMALL: Final = f'ncit@{SYNTHETIC_VERSION}'
PROPERTIES: Final = {
    'the preferred name': ('heart', 'C11', 'P108', 'heart'),
    'a synonym': ('liver', 'C12', 'P90', 'liver'),
    'a definition of NCI': ('kidney', 'C13', 'P97', 'kidney is filtering'),
    'a definition of another source': ('lung', 'C14', 'P325', 'lung breathes'),
    'a preferred name a synonym repeats': ('bone', 'C15', 'P108', 'bone'),
    'a synonym a definition repeats': ('skin', 'C16', 'P90', 'skin'),
    "a definition of NCI another source's repeats": ('brain', 'C17', 'P97', 'brain'),
}
"""The text asked, the concept it is nearest to, and the property and text that must be said to have matched."""


@dataclass(frozen=True)
class Releases:
    main: Path
    small: Path


@pytest.fixture(scope='module')
def releases(tmp_path_factory: pytest.TempPathFactory) -> Releases:
    root = tmp_path_factory.mktemp('meaning')
    return Releases(main_release(root / 'main'), small_release(root / 'small'))


@dataclass(frozen=True)
class Shared:
    database: Database
    client: TestClient


@pytest.fixture(scope='module')
def served(releases: Releases) -> Iterator[Shared]:
    """One service over both releases and their indexes for every test that changes nothing."""
    with pytest.MonkeyPatch.context() as environment, made_database() as database:
        environment.setenv('PGDATABASE', database.name)  # before the role: `made_role` grants in this database
        with made_role(database) as role:
            for name, value in (('ONCOSPEC_READER_USER', role.user), ('ONCOSPEC_READER_PASSWORD', role.password)):
                environment.setenv(name, value)
            yield from _served(database, releases)


def _served(database: Database, releases: Releases) -> Iterator[Shared]:
    _ = load_current(database, releases.main, releases.small)
    model = WordModel()
    for state in (releases.main, releases.small):
        make_index(database, state, model)
    with TestClient(create_app(model=model), follow_redirects=False) as running:
        yield Shared(database, running)


@pytest.fixture
def client(served: Shared) -> TestClient:
    return served.client


@pytest.fixture
def indexed(database: Database, reader: Reader, releases: Releases) -> State:
    """Both releases loaded in a database of the test's own, 26.09d current, each with its index."""
    del reader
    state = load_current(database, releases.main, releases.small)
    for built in (releases.main, releases.small):
        make_index(database, built, WordModel())
    return state


def _codes(body: dict[str, Any]) -> list[str]:
    return [hit['code'] for hit in body['hits']]


def _walk(client: TestClient, url: str) -> list[dict[str, Any]]:
    """Every page from `url`, `next` followed as it is."""
    pages: list[dict[str, Any]] = []
    following: str | None = url
    while following is not None:
        assert len(pages) < 8, 'the walk does not end'
        body = answered(client, following)
        pages.append(body)
        assert (body['next'] is None) == (body['nextCursor'] is None)
        following = body['next']
    return pages


def _refused(response: Response, said: str) -> str:
    detail = assert_problem(response, '/problems/invalid-request')['detail']
    assert said in detail
    return detail


# --- the answer ---


def test_a_concept_none_of_whose_texts_holds_a_word_is_found_by_meaning_alone(client: TestClient) -> None:
    """Given `tumour`, which stands in no text and means what `neoplasm` means, when it is searched, then the concept
    named `neoplasm` is the first hit, said to be found by `meaning`."""
    hits = answered(client, semantic('tumour'))['hits']

    assert (hits[0]['code'], hits[0]['found']) == ('C1', 'meaning')
    assert {hit['found'] for hit in hits} == {'meaning'}


def test_each_hit_says_whether_a_word_of_the_text_stands_in_it(client: TestClient) -> None:
    """Given `tumour swelling`, of which only `swelling` stands in a text (a definition of C4), when it is searched,
    then C4 is found by `words-and-meaning` and the neighbour in meaning by `meaning`, and no other is said to hold a
    word."""
    hits = answered(client, semantic('tumour swelling'))['hits']
    found = {hit['code']: hit['found'] for hit in hits}

    assert found['C4'] == 'words-and-meaning'
    assert found['C1'] == 'meaning'
    assert [code for code, how in found.items() if how == 'words-and-meaning'] == ['C4']


def test_a_word_in_another_text_of_the_concept_than_the_one_shown_counts(client: TestClient) -> None:
    """Given `neoplasm kind`, whose `kind` stands in a definition of C4 alone, when it is searched, then C4 is said to
    be found by `words-and-meaning`, though the text shown for it is its name, which holds no word of the question."""
    hits = answered(client, semantic('neoplasm kind'))['hits']

    [four] = [hit for hit in hits if hit['code'] == 'C4']
    assert (four['text'], four['found']) == ('plain four', 'words-and-meaning')


def test_also_the_concept_with_the_weakest_match_of_words_is_found_by_words(client: TestClient) -> None:
    """Given `neoplasm kidney brain nineteen`, each word in a text of another concept, when it is searched, then exactly
    these four are found by `words-and-meaning`, also the one whose word weighs least."""
    hits = answered(client, semantic('neoplasm kidney brain nineteen'))['hits']

    by_words = {hit['code'] for hit in hits if hit['found'] == 'words-and-meaning'}
    assert by_words == {'C1', 'C13', 'C17', 'C19'}


@pytest.mark.parametrize(('text', 'code', 'matched', 'held'), PROPERTIES.values(), ids=PROPERTIES.keys())
def test_a_hit_names_the_property_and_the_text_that_matched_best(
    client: TestClient, text: str, code: str, matched: str, held: str
) -> None:
    """Given a text that one text of one concept equals, when it is searched, then that concept is first, with the
    property it stands in (the first of P108, P90, P97, P325 where it stands in several) and the text."""
    first = answered(client, semantic(text))['hits'][0]

    assert (first['code'], first['matched'], first['text'], first['found']) == (
        code,
        matched,
        held,
        'words-and-meaning',
    )


def test_the_matching_text_is_given_whole_as_the_release_has_it(client: TestClient) -> None:
    """Given a definition of 5,000 characters with `&`, two blanks, a new line and accents, when a word of its start
    finds it, then `text` is that definition unchanged."""
    first = answered(client, semantic('spleen'))['hits'][0]

    [held] = [
        entry['value'] for entry in answered(client, f'{concept_path("C19")}?view=full')['concept']['definitions']
    ]
    assert held == LONG_TEXT, 'the release does not hold what this test writes'
    assert (first['code'], first['matched'], first['text']) == ('C19', 'P97', held)


def test_a_hit_is_the_concepts_summary_with_its_children_and_its_stage(client: TestClient) -> None:
    """Given a concept with a semantic type and one child, and a retired concept, when each is found, then the hit is
    A2's summary with `childCount` and `stage`, so the retired one says that it is."""
    neoplasm = answered(client, semantic('neoplasm'))['hits'][0]
    retired = answered(client, semantic('eye'))['hits'][0]

    assert neoplasm == item_of(
        client,
        'C1',
        {'type': 'concept', 'childCount': 1, 'found': 'words-and-meaning', 'matched': 'P108', 'text': 'neoplasm'},
    )
    assert retired == item_of(
        client,
        'C18',
        {'type': 'concept', 'childCount': 0, 'found': 'words-and-meaning', 'matched': 'P108', 'text': 'eye'},
    )
    assert (retired['stage'], retired['deprecated'], retired['status']) == ('retired', True, ['Retired_Concept'])


def test_the_concept_that_is_called_so_comes_before_one_with_that_synonym(client: TestClient) -> None:
    body = answered(client, semantic('heart'))

    assert [hit['code'] for hit in body['hits'][:2]] == ['C11', 'C10']
    assert 'preferred name first' in body['ranking']


def test_an_answer_names_its_state_licence_ranking_and_model_and_conforms_to_the_contract(client: TestClient) -> None:
    """Given a search, when it is answered, then it echoes the request, names the release with its date and licence,
    the package and rules that ranked and the model with its revision, and is what the contract allows."""
    response = client.get(semantic('neoplasm'))

    body = response.json()
    contract = schemathesis.openapi.from_path(CONTRACT)
    _ = contract['/semantic/search']['GET'].validate_response(response)
    assert body['state'] == answered(client, concept_path('C1'))['state']
    assert body['license'] == answered(client, concept_path('C1'))['license']
    assert (body['q'], body['types'], body['mode']) == ('neoplasm', ['concept'], 'hybrid')
    assert body['ranking'].startswith('terminology-semantic-index ')
    assert body['model'] == {'name': 'words', 'revision': 'r1'}
    assert body['texts'] == 'names and definitions, version 1'
    assert response.headers['etag'] == f'"{hashlib.sha256(response.content).hexdigest()}"'


@pytest.mark.parametrize('release', [None, 'ncit@current'], ids=['without terminology', 'current'])
def test_a_search_of_the_current_release_names_it_in_content_location(client: TestClient, release: str | None) -> None:
    """Given no `terminology`, or `ncit@current`, when a text with signs of the query's own is searched, then the
    answer is of 26.09d and `Content-Location` names the same search of it, which answers the same; a search that names
    the release has no `Content-Location`."""
    text = 'neoplasm & pole=1 + %26 #?'

    response = client.get(semantic(text, release))

    pinned = semantic(text, MAIN)
    assert response.headers['content-location'] == pinned
    again = client.get(response.headers['content-location'])
    assert again.json() == response.json()
    assert response.json()['q'] == text
    assert 'content-location' not in again.headers


def test_content_location_of_a_later_page_names_that_page(client: TestClient) -> None:
    cursor = cursor_of(client, semantic('pole', 'ncit@current'))

    response = client.get(semantic('pole', 'ncit@current', cursor))

    assert response.headers['content-location'] == semantic('pole', MAIN, cursor)
    assert client.get(response.headers['content-location']).json() == response.json()


def test_each_release_is_searched_in_its_own_index(client: TestClient) -> None:
    """Given two releases, when one is named by its version, then the hits are its concepts and `state` names it."""
    small = answered(client, semantic('pole', SMALL))
    main = answered(client, semantic('pole', MAIN))

    assert small['state']['version'] == SYNTHETIC_VERSION
    assert small['offered'] == 40
    assert main['offered'] == 100


# --- the pages ---


def test_following_next_gives_the_nearest_hundred_once_each_in_one_order(client: TestClient) -> None:
    """Given a release with 103 concepts ever farther from `pole`, when `next` is followed, then five pages of 20 give
    the nearest 100, nearest first, each once, each page offering 100, and the fifth names no next one."""
    pages = _walk(client, semantic('pole'))

    assert [len(page['hits']) for page in pages] == [PAGE] * 5
    assert [code for page in pages for code in _codes(page)] == NEAREST_STEPS[:100]
    assert {page['offered'] for page in pages} == {100}
    assert [page['next'] for page in pages[:-1]] == [semantic('pole', MAIN, page['nextCursor']) for page in pages[:-1]]
    assert (pages[-1]['next'], pages[-1]['nextCursor']) == (None, None)


def test_a_release_with_fewer_than_a_hundred_concepts_offers_every_one(client: TestClient) -> None:
    """Given a release of 40 concepts, when `next` is followed, then two pages of 20 give all of them, every page offers
    40, and the second names no next one."""
    pages = _walk(client, semantic('pole', SMALL))

    assert [len(page['hits']) for page in pages] == [PAGE, PAGE]
    assert [code for page in pages for code in _codes(page)] == [*SMALL_NEAREST, 'C1']
    assert {page['offered'] for page in pages} == {40}


def test_a_walk_begun_on_current_stays_on_that_release(indexed: State, database: Database) -> None:
    """Given the first page of a search without `terminology`, when another release is made current and `next` is
    followed, then the next page is of the release the walk began on."""
    del indexed
    with TestClient(create_app(model=WordModel()), follow_redirects=False) as running:
        first = answered(running, semantic('pole'))
        database.run(lambda connection: store.activate(connection, 'ncit', SYNTHETIC_VERSION))

        second = answered(running, first['next'])
        now = answered(running, semantic('pole'))

    assert second['state']['version'] == FIXTURE_VERSION
    assert _codes(second) == NEAREST_STEPS[PAGE : 2 * PAGE]
    assert now['state']['version'] == SYNTHETIC_VERSION


# --- the cursor ---


def _forged(client: TestClient, release: str, place: int, value: object) -> str:
    """The cursor issued for the second page of `pole` on `release`, with its part `place` replaced."""
    parts = parts_of(cursor_of(client, semantic('pole', release)))
    parts[place] = value
    return cursor_holding(parts)


OFFSETS: Final = {
    'nothing served': 0,
    'inside a page': 7,
    'every hit': 100,
    'past every hit': 120,
    'negative': -20,
    'past any number the store holds': 10**30,
    'text': '20',
    'a fraction': 20.5,
    'markup': '<forged>',
}


@pytest.mark.parametrize('offset', OFFSETS.values(), ids=OFFSETS.keys())
def test_a_cursor_with_a_forged_number_of_hits_is_refused(client: TestClient, offset: object) -> None:
    """Given an issued cursor whose number of hits served is changed to one no page of this search names, when it is
    sent, then 400 naming the cursor, without quoting what was forged."""
    response = client.get(semantic('pole', MAIN, _forged(client, MAIN, 4, offset)))

    assert '<forged>' not in _refused(response, 'cursor')


@pytest.mark.parametrize('said', [40, 60])
def test_a_cursor_past_what_a_small_release_offers_is_refused(client: TestClient, said: int) -> None:
    """Given a release that offers 40 hits, when a cursor says that all of them or more were served, then 400; 20 are
    taken."""
    assert client.get(semantic('pole', SMALL, _forged(client, SMALL, 4, 20))).status_code == 200

    _ = _refused(client.get(semantic('pole', SMALL, _forged(client, SMALL, 4, said))), 'cursor')


@pytest.mark.parametrize('place', [0, 1, 2, 3], ids=['the list', 'the terminology', 'the version', 'the search'])
def test_a_cursor_with_any_other_part_changed_is_refused_and_not_echoed(client: TestClient, place: int) -> None:
    """Given an issued cursor with another of its parts replaced by a text of the caller's, then 400 naming the cursor,
    and the problem does not quote it."""
    response = client.get(semantic('pole', MAIN, _forged(client, MAIN, place, '<forged>')))

    assert 'forged' not in _refused(response, 'cursor')


@pytest.mark.parametrize('sent', BAD_CURSORS.values(), ids=BAD_CURSORS.keys())
def test_what_is_no_cursor_is_refused(client: TestClient, sent: str) -> None:
    _ = assert_problem(client.get(f'{semantic("pole", MAIN)}&cursor={sent}'), '/problems/invalid-request')


@pytest.mark.parametrize('rewrite', OUTSIDE_THE_CONTRACTS_FORM.values(), ids=OUTSIDE_THE_CONTRACTS_FORM.keys())
def test_a_cursor_is_taken_only_as_issued(client: TestClient, rewrite: Callable[[str], str]) -> None:
    cursor = cursor_of(client, semantic('pole', MAIN))

    _ = assert_problem(client.get(semantic('pole', MAIN, rewrite(cursor))), '/problems/invalid-request')
    assert client.get(semantic('pole', MAIN, cursor)).status_code == 200


ELSEWHERE: Final = {
    'another text': semantic('tumour', MAIN),
    'the same word in another case': semantic('Pole', MAIN),
    'the same text and a space': semantic('pole ', MAIN),
    'another release': semantic('pole', SMALL),
    'the top concepts': f'/terminology/{MAIN}/top-concepts',
}


@pytest.mark.parametrize('sent', ELSEWHERE.values(), ids=ELSEWHERE.keys())
def test_a_cursor_continues_no_other_search_and_no_other_list(client: TestClient, sent: str) -> None:
    """Given the cursor of a search, when it is sent with another text, on another release or to a list, then 400; its
    own search takes it."""
    cursor = cursor_of(client, semantic('pole', MAIN))

    _ = _refused(client.get(f'{sent}{"&" if "?" in sent else "?"}cursor={cursor}'), 'cursor')

    assert client.get(semantic('pole', MAIN, cursor)).status_code == 200


def test_a_cursor_of_the_search_by_words_continues_no_search_by_meaning(
    indexed: State, releases: Releases, tmp_path: Path
) -> None:
    """Given a cursor A8 issued for the same text and release, when it is sent to S1, then 400; A8 takes it."""
    del indexed
    _ = search.build(releases.main, tmp_path / 'words')
    by_words = f'/terminology/{MAIN}/concepts:search?q=step&match=any'
    app = create_app(search=tmp_path / 'words', search_processes=1, model=WordModel())
    with TestClient(app, follow_redirects=False) as running:
        cursor = cursor_of(running, by_words)

        _ = _refused(running.get(semantic('step', MAIN, cursor)), 'cursor')
        assert running.get(f'{by_words}&cursor={cursor}').status_code == 200


@pytest.mark.parametrize('revision', ['r1', 'r2'], ids=['another build of the index', 'another model'])
def test_a_cursor_of_another_build_or_model_of_the_same_release_is_refused(
    indexed: State, database: Database, releases: Releases, revision: str
) -> None:
    """Given a cursor, when the release's index is made again, by the same model or a later revision of it, and the
    service started anew, then 400."""
    del indexed
    with TestClient(create_app(model=WordModel()), follow_redirects=False) as running:
        cursor = cursor_of(running, semantic('pole', MAIN))
    model = WordModel(revision)
    for built in (releases.main, releases.small):
        make_index(database, built, model)

    with TestClient(create_app(model=model), follow_redirects=False) as running:
        _ = _refused(running.get(semantic('pole', MAIN, cursor)), 'cursor')
        assert running.get(semantic('pole', MAIN)).status_code == 200


# --- the request ---


GOOD: Final = {'q': 'neoplasm', 'types': 'concept', 'mode': 'hybrid'}


def _asked(**changes: str) -> str:
    return f'/semantic/search?{urlencode(GOOD | changes)}'


@pytest.mark.parametrize('missing', GOOD)
def test_each_required_parameter_must_be_given(client: TestClient, missing: str) -> None:
    query = urlencode({name: value for name, value in GOOD.items() if name != missing})

    _ = _refused(client.get(f'/semantic/search?{query}'), missing)


REFUSED: Final = {
    **{f'{name} twice': f'{_asked()}&{name}={value}' for name, value in GOOD.items()},
    'terminology twice': f'{_asked(terminology=MAIN)}&terminology={MAIN}',
    'cursor twice': f'{_asked()}&cursor=a&cursor=a',
    'an unknown parameter': _asked(color='blue'),
    "A8's match": _asked(match='any'),
    'a status twice': f'{_asked(status="Retired_Concept")}&status=Retired_Concept',
    'another mode': _asked(mode='fuzzy'),
    'another type': _asked(types='valueSet'),
    'two types in one': _asked(types='concept,concept'),
    'an empty text': _asked(q=''),
    'a text of spaces': _asked(q='   '),
    'a control character': _asked(q='a\x00b'),
    'a text of 201 characters': _asked(q='a' * 201),
    'a release without a version': _asked(terminology='ncit'),
    'a release in upper case': _asked(terminology='NCIT@current'),
}


@pytest.mark.parametrize('url', REFUSED.values(), ids=REFUSED.keys())
def test_a_request_outside_the_contract_is_an_invalid_request(client: TestClient, url: str) -> None:
    _ = assert_problem(client.get(url), '/problems/invalid-request')


@pytest.mark.parametrize(
    ('mode', 'said'),
    [('lexical', '/terminology/{t}@{v}/concepts:search'), ('semantic', 'hybrid')],
    ids=['by words', 'by meaning alone'],
)
def test_a_mode_of_the_catalogue_that_is_not_built_is_refused_with_where_to_go(
    client: TestClient, mode: str, said: str
) -> None:
    _ = _refused(client.get(_asked(mode=mode)), said)


def _words(number: int) -> str:
    """`number` different words of two letters: 65 of them fit into the 200 characters a text may hold."""
    return ' '.join(chr(97 + index // 26) + chr(97 + index % 26) for index in range(number))


def test_a_text_of_200_characters_and_one_of_64_words_are_searched(client: TestClient) -> None:
    words = _words(64)

    assert client.get(_asked(q='a' * 200)).status_code == 200
    assert answered(client, _asked(q=words))['q'] == words


@pytest.mark.parametrize(
    ('text', 'said'),
    [(_words(65), '64 words'), ('\u200b', 'shows no character'), (' \u2060\ufeff ', 'shows no character')],
    ids=['65 words', 'a space without width', 'nothing but signs that do not show'],
)
def test_a_text_that_cannot_be_searched_is_refused_before_anything_is_searched(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, text: str, said: str
) -> None:
    """Given a text that the contract refuses, when it is asked, then it is refused without a search: that would take
    one of the four places, and past its time the answer would be "try again later"."""
    searched: list[str] = []

    def search(_index: MeaningIndex, asked: str, **_page: int) -> None:
        searched.append(asked)

    monkeypatch.setattr(MeaningIndex, 'search', search)

    _ = _refused(client.get(_asked(q=text)), said)

    assert searched == []


REFUSALS: Final[dict[str, tuple[str, str]]] = {
    'a forged cursor': ('invalid-request', 'cursor'),
    'a cursor past the end': ('invalid-request', 'cursor'),
    'a text that shows nothing': ('invalid-request', 'shows no character'),
    'a text the package refuses': ('invalid-request', 'too many'),
    'an index that gives no answer': ('search-unavailable', 'try again later'),
}


@pytest.mark.parametrize('case', REFUSALS)
def test_a_refusal_once_the_release_is_known_names_its_state(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Given a search refused after its release was found, by the cursor, the text or the index, then the problem names
    that release's state, as the contract's `Problem` says."""
    raised = {
        'a text the package refuses': search.QueryError('too many'),
        'an index that gives no answer': search.SearchError('damaged'),
    }
    urls = {
        'a forged cursor': semantic('pole', SMALL, _forged(client, SMALL, 4, 7)),
        'a cursor past the end': semantic('pole', SMALL, _forged(client, SMALL, 4, 60)),
        'a text that shows nothing': semantic('\u200b', SMALL),
    }
    known = answered(client, semantic('pole', SMALL))['state']

    def nearest(_index: MeaningIndex, _text: str, **_page: int) -> None:
        raise raised[case]

    if case in raised:
        monkeypatch.setattr(MeaningIndex, 'search', nearest)
    name, said = REFUSALS[case]

    body = assert_problem(client.get(urls.get(case, semantic('pole', SMALL))), f'/problems/{name}')

    assert body['state'] == known
    assert said in body['detail']


@pytest.mark.parametrize('release', ['ncit@99.99z', 'other@current', 'cadsr@current'])
def test_a_release_that_is_not_loaded_is_an_unknown_state(client: TestClient, release: str) -> None:
    body = assert_problem(client.get(_asked(terminology=release)), '/problems/unknown-state')

    assert 'state' not in body


# --- the filters ---


def _steps(*steps: int) -> list[str]:
    """The codes of these steps of `MAIN` from `pole` (tests/meaning_support.py says what each holds)."""
    return [NEAREST_STEPS[step - 1] for step in steps]


def _filtered(filters: dict[str, Any], release: str | None = MAIN, cursor: str | None = None) -> str:
    url = semantic('pole', release) + (f'&{urlencode(filters, doseq=True)}' if filters else '')
    return url if cursor is None else f'{url}&cursor={cursor}'


RETIRED_EYE: Final = 'C18'
"""The one concept of `MAIN` that is retired and no step: it has nothing in common with `pole`, so it comes last."""

FARTHER: Final[dict[str, tuple[dict[str, Any], list[str]]]] = {
    'stage': ({'stage': ['obsolete']}, _steps(102, 103)),
    'status': ({'status': 'Provisional_Concept'}, _steps(101, 103)),
    'property': ({'property': 'P363:Malignant'}, _steps(101, 102)),
    'value set': ({'valueSet': 'C3000'}, _steps(101, 103)),
}


@pytest.mark.parametrize(('filters', 'kept'), FARTHER.values(), ids=FARTHER.keys())
def test_a_filter_offers_the_concepts_that_pass_however_far_they_are(
    client: TestClient, filters: dict[str, Any], kept: list[str]
) -> None:
    """Given a filter that two concepts pass, both farther from the text than the nearest 100, when it is searched, then
    both are offered, nearer first, and `offered` is 2."""
    unfiltered = [code for page in _walk(client, semantic('pole', MAIN)) for code in _codes(page)]
    assert len(unfiltered) == 100
    assert not set(kept) & set(unfiltered)

    body = answered(client, _filtered(filters))

    assert (_codes(body), body['offered'], body['next']) == (kept, 2, None)


def test_a_filter_that_many_pass_offers_the_nearest_hundred_of_those(client: TestClient) -> None:
    """Given the stage `active`, which the 5th, 102nd and 103rd step do not have, when every page is read, then the
    nearest 100 active concepts are offered: the 101st step takes the place of the 5th."""
    pages = _walk(client, _filtered({'stage': ['active']}))

    assert [code for page in pages for code in _codes(page)] == _steps(*range(1, 5), *range(6, 102))
    assert {page['offered'] for page in pages} == {100}


NARROWED: Final[dict[str, tuple[dict[str, Any], list[str]]]] = {
    'the stage retired': ({'stage': ['retired']}, [*_steps(5), RETIRED_EYE]),
    'either of two stages': ({'stage': ['obsolete', 'retired']}, [*_steps(5, 102, 103), RETIRED_EYE]),
    'a status': ({'status': 'Retired_Concept'}, [*_steps(5), RETIRED_EYE]),
    'a property': ({'property': 'P363'}, _steps(4, 101, 102)),
    'one value of a property': ({'property': 'P363:Benign'}, _steps(4)),
    'one value set, over several pages': ({'valueSet': 'C3001'}, _steps(*range(2, 101, 2))),
    'any value set': ({'valueSet': '*'}, _steps(*range(2, 101, 2), 101, 103)),
    'a property and a status': ({'property': 'P363:Malignant', 'status': 'Provisional_Concept'}, _steps(101)),
    'a value set and a stage': ({'stage': ['obsolete'], 'valueSet': '*'}, _steps(103)),
    'a stage nobody has': ({'stage': ['deprecated']}, []),
    'a value nobody has': ({'property': 'P363:Unknown'}, []),
}


@pytest.mark.parametrize(('filters', 'kept'), NARROWED.values(), ids=NARROWED.keys())
def test_a_filtered_search_gives_each_concept_that_passes_once_and_repeats_the_filters(
    client: TestClient, filters: dict[str, Any], kept: list[str]
) -> None:
    """Given filters, stages given in reverse order, when `next` is followed, then the pages give exactly the concepts
    that pass all of them, each once, nearest first; each page offers their number and repeats the filters, the stages
    in the order active, deprecated, obsolete, retired; `next` carries them; and the answer is what the contract
    allows."""
    url = _filtered({name: value[::-1] if name == 'stage' else value for name, value in filters.items()})

    response = client.get(url)
    assert response.status_code == 200, response.text
    _ = schemathesis.openapi.from_path(CONTRACT)['/semantic/search']['GET'].validate_response(response)
    pages = _walk(client, url)

    assert [code for page in pages for code in _codes(page)] == kept
    assert [page['filters'] for page in pages] == [filters] * len(pages)
    assert {page['offered'] for page in pages} == {len(kept)}
    as_lists = {name: value if isinstance(value, list) else [value] for name, value in filters.items()}
    for page in pages[:-1]:
        carried = parse_qs(urlsplit(page['next']).query)
        assert {name: carried.get(name) for name in filters} == as_lists


def test_an_unfiltered_search_says_that_it_has_no_filter(client: TestClient) -> None:
    assert answered(client, semantic('pole', MAIN))['filters'] == {}


def test_content_location_of_a_filtered_search_of_current_carries_its_filters(client: TestClient) -> None:
    """Given a filtered search without `terminology`, then `Content-Location` names the release and answers the same."""
    response = client.get(_filtered({'stage': ['obsolete', 'retired'], 'valueSet': '*'}, release=None))

    assert response.status_code == 200, response.text
    located = response.headers['content-location']
    assert parse_qs(urlsplit(located).query)['terminology'] == [MAIN]
    assert client.get(located).json() == response.json()


def test_head_answers_a_filtered_search_like_get(client: TestClient) -> None:
    url = _filtered({'stage': ['active'], 'valueSet': 'C3001'}, release=None)
    got = client.get(url)
    assert got.status_code == 200, got.text

    head = client.head(url)

    assert (head.status_code, head.content) == (200, b'')
    for name in ('etag', 'content-length', 'content-type', 'content-location'):
        assert head.headers[name] == got.headers[name], name


OTHER_FILTERS: Final[dict[str, tuple[dict[str, Any], dict[str, Any]]]] = {
    'filtered, then not': ({'valueSet': '*'}, {}),
    'not filtered, then filtered': ({}, {'valueSet': '*'}),
    'one value set, then any': ({'valueSet': 'C3001'}, {'valueSet': '*'}),
    'a stage, then a value set': ({'stage': ['active']}, {'valueSet': '*'}),
}
"""Each search keeps more than a page, so that no refusal is for an offset past its end."""


@pytest.mark.parametrize(('issued', 'sent'), OTHER_FILTERS.values(), ids=OTHER_FILTERS.keys())
def test_a_cursor_continues_only_the_search_with_its_own_filters(
    client: TestClient, issued: dict[str, Any], sent: dict[str, Any]
) -> None:
    cursor = cursor_of(client, _filtered(issued))
    assert answered(client, _filtered(sent))['offered'] > PAGE

    _ = _refused(client.get(_filtered(sent, cursor=cursor)), 'cursor')

    assert client.get(_filtered(issued, cursor=cursor)).status_code == 200


def test_a_cursor_of_the_same_stages_in_another_order_is_followed(client: TestClient) -> None:
    cursor = cursor_of(client, _filtered({'stage': ['active', 'obsolete']}))

    followed = answered(client, _filtered({'stage': ['obsolete', 'active']}, cursor=cursor))

    assert followed == answered(client, _filtered({'stage': ['active', 'obsolete']}, cursor=cursor))
    assert len(followed['hits']) == PAGE


UNANSWERABLE: Final[dict[str, tuple[str, str | list[str], str]]] = {
    'an unknown stage': ('stage', 'header', 'stage'),
    'a stage twice': ('stage', ['retired', 'retired'], 'stage'),
    'a status outside the list': ('status', 'Closed_Concept', 'status'),
    'a status the release lacks': ('status', 'Deprecated_Concept', 'status'),
    'a property the release lacks': ('property', 'P999', 'property'),
    'a malformed property': ('property', ':Malignant', 'property'),
    'a value of 201 characters': ('property', 'P363:' + 'e' * 201, '200'),
    'a value set the release lacks': ('valueSet', 'C999999', 'valueSet'),
    'a concept that is no value set': ('valueSet', 'C1', 'valueSet'),
    'a malformed value set': ('valueSet', 'lumps', 'valueSet takes the code'),
    'a value set longer than a code may be': ('valueSet', f'C{"1" * 40}', 'valueSet takes the code'),
}


@pytest.mark.parametrize(('name', 'value', 'said'), UNANSWERABLE.values(), ids=UNANSWERABLE.keys())
def test_a_filter_the_release_cannot_answer_is_an_invalid_request_naming_the_state(
    client: TestClient, name: str, value: str | list[str], said: str
) -> None:
    known = answered(client, semantic('pole', MAIN))['state']

    response = client.get(_filtered({name: value}))

    body = assert_problem(response, '/problems/invalid-request')
    assert said in body['detail']
    assert body.get('state') == known


# --- no index ---


@pytest.mark.parametrize('with_model', [False, True], ids=['no model', 'no index'])
def test_without_a_model_or_an_index_the_search_is_not_built_and_the_rest_answers(
    database: Database, reader: Reader, releases: Releases, tmp_path: Path, with_model: bool
) -> None:
    """Given a release without an index by meaning, or a service without a model, when S1 is asked, then 404
    `search-not-built` naming the state, and the concept read and the search by words answer."""
    del reader
    _ = load_current(database, releases.main)
    if not with_model:
        make_index(database, releases.main, WordModel())
    _ = search.build(releases.main, tmp_path / 'words')
    app = create_app(search=tmp_path / 'words', search_processes=1, model=WordModel() if with_model else None)

    with TestClient(app, follow_redirects=False) as running:
        body = assert_problem(running.get(semantic('neoplasm')), '/problems/search-not-built')
        others = [
            running.get(concept_path('C1')).status_code,
            running.get(f'/terminology/{MAIN}/concepts:search?q=neoplasm&match=any').status_code,
        ]

    assert body['state']['version'] == FIXTURE_VERSION
    assert others == [200, 200]


def test_a_release_loaded_and_indexed_after_the_start_is_searched_only_after_the_next(
    database: Database, reader: Reader, releases: Releases
) -> None:
    """Given a service over one indexed release, when another is loaded and indexed and made current, then a search of
    it is `search-not-built` and one of the first still answers; a service started anew searches both."""
    del reader
    _ = load_current(database, releases.main)
    make_index(database, releases.main, WordModel())
    with TestClient(create_app(model=WordModel()), follow_redirects=False) as running:
        database.run(lambda connection: store.load(connection, releases.small))
        make_index(database, releases.small, WordModel())
        database.run(lambda connection: store.activate(connection, 'ncit', SYNTHETIC_VERSION))

        body = assert_problem(running.get(semantic('pole')), '/problems/search-not-built')
        assert running.get(semantic('pole', MAIN)).status_code == 200

    assert body['state']['version'] == SYNTHETIC_VERSION
    with TestClient(create_app(model=WordModel()), follow_redirects=False) as restarted:
        assert answered(restarted, semantic('pole'))['offered'] == 40


@pytest.mark.parametrize(
    ('words', 'by_meaning', 'held'),
    [
        (False, False, []),
        (True, False, ['words']),
        (False, True, ['meaning']),
        (True, True, ['words', 'meaning']),
    ],
    ids=['neither', 'by words', 'by meaning', 'both'],
)
def test_the_states_say_how_each_release_can_be_searched(  # noqa: PLR0913, PLR0917 - fixtures and the case
    database: Database,
    reader: Reader,
    releases: Releases,
    tmp_path: Path,
    words: bool,
    by_meaning: bool,
    held: list[str],
) -> None:
    """Given a release with an index by words, by meaning, both or neither, beside one without any and a registry
    export, when the states are listed, then the first says which searches it has, the second none, and the export says
    nothing."""
    del reader
    _ = load_current(database, releases.main, releases.small)
    _ = load_registry_state(database, tmp_path)
    if words:
        _ = search.build(releases.main, tmp_path / 'words')
    else:
        (tmp_path / 'words').mkdir()
    if by_meaning:
        make_index(database, releases.main, WordModel())
    app = create_app(search=tmp_path / 'words', search_processes=1, model=WordModel())

    with TestClient(app, follow_redirects=False) as running:
        states = answered(running, '/platform/states')['states']

    assert {entry['version']: entry.get('searches') for entry in states} == {
        FIXTURE_VERSION: held,
        SYNTHETIC_VERSION: [],
        REGISTRY_VERSION: None,
    }


def test_a_release_whose_concepts_have_no_text_offers_nothing(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given an indexed release of one concept with a name and one without, when it is searched, then only the named
    one is offered."""
    del reader
    built = build_release(tmp_path / 'bare', klass('C1', '<P108>neoplasm</P108>') + klass('C2'), FIXTURE_VERSION)
    _ = load_current(database, built)
    make_index(database, built, WordModel())

    with TestClient(create_app(model=WordModel()), follow_redirects=False) as running:
        body = answered(running, semantic('neoplasm'))

    assert (_codes(body), body['offered'], body['next']) == (['C1'], 1, None)
