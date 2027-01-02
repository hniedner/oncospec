# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (the answers are JSON)
"""Behaviour of `GET /terminology/{t}@{v}/concepts:search` (A8, #42), through the service: the answer, the pages, the
cursor, the query, which index answers for which state, and how searches behave when they are slow, many, or the index
or the store fails under them.

The rules this route shares with the others (tag, 304, lifetime, HEAD, trace context, CORS, 405, problem types) are in
test_service_http.py and test_service_problems.py, two states in one cache also in test_service_two_states.py, and the
refusals to start in test_service_serve.py.

The filters `stage`, `status`, `property` and `valueSet` (#203), and the `stage` of a concept, are held against what is
written here and, over the committed fixture, against the read store's search and the state's files.

The releases are synthetic. Which concepts a text finds, and by which name, is worked out from what is written here;
their order is the index's own (`Index.search`), which tests/test_search_index.py holds.

The searches run in processes of their own (#178; how those start, die and end is in test_service_search_processes.py),
one here unless a test needs more. A search is held there by `Probe`, or by stopping the processes (SIGSTOP), which also
keeps them from ending a search at its time limit. Every wait is bounded.
"""

from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import wait
from dataclasses import dataclass
import hashlib
import json
import logging
import shutil
import threading
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import final
from urllib.parse import parse_qsl
from urllib.parse import urlencode
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
import pytest
import schemathesis

from oncospec import queries
from oncospec import search
from oncospec import service
from oncospec import store
from oncospec.service import create_app
from oncospec.words import words
from tests.ncit_support import DEPRECATED
from tests.ncit_support import association
from tests.ncit_support import build_document
from tests.ncit_support import closed_list
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import link
from tests.ncit_support import parent
from tests.search_support import Probe
from tests.search_support import pids
from tests.search_support import stopped
from tests.service_support import BAD_CURSORS
from tests.service_support import CONTRACT
from tests.service_support import OUTSIDE_THE_CONTRACTS_FORM
from tests.service_support import administer
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import concept_path
from tests.service_support import cursor_holding
from tests.service_support import cursor_of
from tests.service_support import encoded
from tests.service_support import item_of
from tests.service_support import load_fixture_state
from tests.service_support import load_registry_state
from tests.service_support import made_role
from tests.service_support import parts_of
from tests.service_support import sql
from tests.service_support import trace_of
from tests.store_support import FIXTURE_VERSION
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import load_current
from tests.store_support import made_database
from tests.test_service_problems import BACKSTOP
from tests.test_service_problems import locked_table
from tests.test_service_problems import wait_for_lock_waiters

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from fastapi import FastAPI
    from httpx2 import Response
    from starlette.types import ASGIApp
    from starlette.types import Receive
    from starlette.types import Scope
    from starlette.types import Send

    from oncospec.search import Index
    from oncospec.store import State
    from tests.service_support import Reader
    from tests.store_support import Database

pytestmark = pytest.mark.usefixtures('no_search_process_left')

ROUTE: Final = '/terminology/{t}@{v}/concepts:search'
PAGE: Final = 20
LONG: Final = 60.0
"""A time limit, and the longest a held search waits, that no passing test reaches."""
SHORT: Final = 1.5
"""A time limit that a held search outlasts, long enough for a request to reach the search first."""


# --- the releases ---


def _named(preferred: str, *synonyms: str) -> str:
    return f'<P108>{preferred}</P108>' + ''.join(f'<P90>{name}</P90>' for name in synonyms)


LUMPS: Final = [f'C{number}' for number in range(101, 146)]
"""45 concepts whose preferred name holds `lump`; the later the code the shorter the name."""
LUMP_CHILDREN: Final = 101
"""The children of the first lump, and the parentless concepts without a name: more than a page of both lists."""


def _lump(index: int) -> str:
    words = ['lump', f'n{index}']
    words += [word for word, held in (('forty', 40), ('twentyone', 21), ('twenty', 20)) if index < held]
    return ' '.join(words + ['pad'] * (len(LUMPS) - index))


SHORT_ENOUGH: Final = 'd' * 200
"""A property value of the greatest length that can be asked for."""
TOO_LONG: Final = 'e' * 201
VALUE_SETS: Final = (
    klass('C3000'),
    klass('C3001'),
    klass('C3002', '<P372>Yes</P372>'),
    klass('C3003', '<P372>No</P372>'),
)
"""C3000 and C3001 are targets of `A8`, C3002 is a value set without members by `P372`; C3003 is no value set."""


LISTED_STATUSES: Final = ('Deprecated_Concept', 'Header_Concept', 'Obsolete_Concept', 'Retired_Concept')
"""The release's own list of statuses."""
STAGES: Final = ('active', 'deprecated', 'obsolete', 'retired')
"""What `stage` takes, in the order an answer gives them."""
ABSENT_PARENT: Final = 'C9999'
"""The parent of the 26th lump, a code the release has no concept of."""


def _lump_statuses(index: int) -> str:
    """The first 20 are `Retired_Concept` and `Header_Concept`, the first 18 of them deprecated and the first two
    `Obsolete_Concept` too; the 23rd is `Header_Concept` and `Obsolete_Concept`, the 24th `Header_Concept`, the 25th
    deprecated without a status, the 44th `Deprecated_Concept`, the 45th that and `Obsolete_Concept`; the others have
    none."""
    held = ['Retired', 'Header'] if index < 20 else []
    held += ['Obsolete'] if index < 2 else []
    held += {22: ['Header', 'Obsolete'], 23: ['Header'], 43: ['Deprecated'], 44: ['Deprecated', 'Obsolete']}.get(
        index, []
    )
    facts = [f'<P310>{word}_Concept</P310>' for word in held]
    facts += [DEPRECATED] if index < 18 or index == 24 else []
    facts += [parent(ABSENT_PARENT)] if index == 25 else []
    return ''.join(facts)


def _lump_facts(index: int) -> str:
    """What the filters read of the lump `index`. The later the lump, the shorter its name and the better its place, so
    the first 25 stand behind a page of others."""
    status = 'Malignant' if index < 25 else 'malignant' if index < 30 else 'Stage: II' if index < 35 else None
    facts = [] if status is None else [f'<P363>{status}</P363>']
    facts += {40: [f'<P97>{TOO_LONG}</P97>'], 41: [f'<P97>{SHORT_ENOUGH}</P97>']}.get(index, [])
    facts += [link('A8', 'C3000')] if index % 2 == 0 else []
    facts += [link('A8', 'C3001')] if index < 3 else []
    return ''.join(facts)


def _classes(version: str) -> str:
    """The release of `version`. In the synthetic version C2 has no synonym and C6 is a concept of its own, so the two
    find different concepts for `gamma`."""
    second = version == SYNTHETIC_VERSION
    classes = [
        klass('C1', _named('Gamma')),
        klass('C2', _named('Delta', *([] if second else ['Gamma ray']))),
        klass('C3', _named('Child three'), parent('C1')),
        klass('C4', _named('Child four'), parent('C1')),
        klass('C5', _named('Old gamma ray burst source'), '<P310>Retired_Concept</P310>', DEPRECATED),
        *([klass('C6', _named('Gamma knife'))] if second else []),
        *(
            klass(code, _named(_lump(index)), _lump_statuses(index), _lump_facts(index))
            for index, code in enumerate(LUMPS)
        ),
        *VALUE_SETS,
        *(klass(f'C{1000 + index}', parent(LUMPS[0])) for index in range(LUMP_CHILDREN)),
        *(klass(f'C{2000 + index}') for index in range(LUMP_CHILDREN)),
    ]
    return ''.join(classes)


def _build(directory: Path, body: str, version: str) -> Path:
    directory.mkdir(parents=True)
    names = association('P108', 'Preferred_Name') + association('P90', 'FULL_SYN')
    declared = closed_list('Concept_Status-enum', *LISTED_STATUSES) + names + association('P310', 'Concept_Status')
    declared += association('P363', 'Neoplastic_Status') + association('P97', 'DEFINITION')
    declared += association('P372', 'Publish_Value_Set') + association('P999', 'Held_By_None')
    declared += association('A8', 'Concept_In_Subset')
    return build_document(directory, document(declared + body, version=version))


@dataclass(frozen=True)
class Release:
    """The two built states, 26.09d and the synthetic version, and a directory with the index of each."""

    state: Path
    second: Path
    index: Path


@pytest.fixture(scope='module')
def release(tmp_path_factory: pytest.TempPathFactory) -> Release:
    root = tmp_path_factory.mktemp('search')
    first = _build(root / 'first', _classes(FIXTURE_VERSION), FIXTURE_VERSION)
    second = _build(root / 'second', _classes(SYNTHETIC_VERSION), SYNTHETIC_VERSION)
    for state in (first, second):
        _ = search.build(state, root / 'index')
    return Release(first, second, root / 'index')


@pytest.fixture
def loaded_release(database: Database, reader: Reader, release: Release) -> State:
    """Both states loaded, 26.09d current."""
    del reader
    return load_current(database, release.state, release.second)


@dataclass(frozen=True)
class Served:
    database: Database
    client: TestClient


@pytest.fixture(scope='module')
def served(release: Release) -> Iterator[Served]:
    """One service over both states and their indexes for every test that changes nothing: a search process takes a
    while to start."""
    with pytest.MonkeyPatch.context() as environment, made_database() as database:
        environment.setenv('PGDATABASE', database.name)
        with made_role(database) as role:
            environment.setenv('ONCOSPEC_READER_USER', role.user)
            environment.setenv('ONCOSPEC_READER_PASSWORD', role.password)
            _ = load_current(database, release.state, release.second)
            app = create_app(search=release.index, search_processes=1)
            with TestClient(app, follow_redirects=False) as running:
                yield Served(database, running)


@pytest.fixture
def client(served: Served) -> TestClient:
    """The shared service's client: for a test that changes neither the service nor its store."""
    return served.client


@pytest.fixture
def shared_database(served: Served) -> Database:
    return served.database


@pytest.fixture
def own_client(loaded_release: State, release: Release) -> Iterator[TestClient]:
    """A service of the test's own, for one that changes what it serves."""
    del loaded_release
    with TestClient(create_app(search=release.index, search_processes=1), follow_redirects=False) as running:
        yield running


def _index(database: Database, directory: Path, version: str = FIXTURE_VERSION) -> Index:
    """The index of the loaded state of `version`, as the service opens it."""
    [state] = [entry for entry in database.run(store.loaded) if entry.state.version == version]
    index = search.open_index(directory, state)
    assert index is not None
    return index


def _copied(release: Release, tmp_path: Path) -> Path:
    """The index directory as a copy of the test's own, to change."""
    return shutil.copytree(release.index, tmp_path / 'index')


def _file_of(directory: Path, version: str = FIXTURE_VERSION) -> Path:
    [path] = directory.glob(f'ncit@{version}-{"?" * 16}.sqlite3')
    return path


def searching(text: str, version: str = FIXTURE_VERSION, **more: str | list[str]) -> str:
    query = urlencode({'q': text, 'match': 'any'} | more, doseq=True)
    return f'/terminology/ncit@{version}/concepts:search?{query}'


def assert_conforms(response: Response, route: str = ROUTE) -> None:
    contract = schemathesis.openapi.from_path(CONTRACT)
    _ = contract[route]['GET'].validate_response(response)


def _codes(body: dict[str, Any]) -> list[str]:
    return [hit['code'] for hit in body['hits']]


# --- the answer ---


def test_a_found_concept_that_the_release_lacks_stands_with_its_code_alone_among_the_others(
    database: Database, loaded_release: State, release: Release, caplog: pytest.LogCaptureFixture
) -> None:
    """Given a release that lost a concept its index still has, when that concept is found, then it stands at its place
    with its code and the name that matched, the other hits are as before, and the log names it."""
    with TestClient(create_app(search=release.index, search_processes=1), follow_redirects=False) as running:
        url = searching('lump')
        before = answered(running, url)['hits']
        lost = before[1]
        sql(database, f"delete from {loaded_release.schema}.concepts where code = '{lost['code']}'")  # noqa: S608

        response = running.get(url)

    assert response.status_code == 200, response.text
    assert_conforms(response)
    alone = {'code': lost['code'], 'matched': lost['matched']}
    assert response.json()['hits'] == [before[0], alone, *before[2:]]
    assert f'the index of ncit@{FIXTURE_VERSION} names {lost["code"]}, which the release does not' in caplog.text


@pytest.mark.parametrize('version', [FIXTURE_VERSION, 'current'])
def test_a_search_answers_the_concepts_found_in_the_indexs_order_each_as_a_list_holds_it(
    client: TestClient, shared_database: Database, release: Release, version: str
) -> None:
    """Given a text that is the preferred name of one concept, a word of another's synonym and of a retired one's name,
    when it is searched, then 200 as the contract states, with A2's `state` and `license`, `q` and `match` as asked,
    the opened index's `ranking`, and by the index's order each concept as A2 summarizes it, with its stage, the number
    of its children and the name that matched."""
    index = _index(shared_database, release.index)
    order = [hit.code for hit in index.search('gamma', limit=PAGE, offset=0).hits]
    expected = {
        'C1': item_of(client, 'C1', {'childCount': 2, 'matched': 'P108'}),
        'C2': item_of(client, 'C2', {'childCount': 0, 'matched': 'P90'}),
        'C5': item_of(client, 'C5', {'childCount': 0, 'matched': 'P108'}),
    }
    assert sorted(order) == sorted(expected)
    assert order[0] == 'C1'
    assert [expected[code]['name'] for code in ('C1', 'C2')] == ['Gamma', 'Delta']
    assert [expected[code]['stage'] for code in ('C1', 'C5')] == ['active', 'retired']
    concept = answered(client, concept_path('C1'))

    response = client.get(searching('gamma', version))

    assert response.status_code == 200, response.text
    assert_conforms(response)
    assert response.json() == {
        'state': concept['state'],
        'license': concept['license'],
        'q': 'gamma',
        'match': 'any',
        'ranking': index.ranking,
        'filters': {},
        'hits': [expected[code] for code in order],
        'total': 3,
        'next': None,
        'nextCursor': None,
    }


def test_a_text_no_name_holds_a_word_of_is_an_empty_list(client: TestClient) -> None:
    body = answered(client, searching('omega'))

    assert (body['hits'], body['total'], body['next'], body['nextCursor']) == ([], 0, None, None)


def test_a_search_of_current_names_the_pinned_url_with_its_query(
    client: TestClient,
) -> None:
    """Given the second page of a search read as `current` and pinned, then `current` alone has a `Content-Location`,
    the pinned path with the query; the tag is the body's SHA-256."""
    cursor = cursor_of(client, searching('lump'))

    current = client.get(searching('lump', 'current', cursor=cursor))
    pinned = client.get(searching('lump', cursor=cursor))

    assert (current.status_code, pinned.status_code) == (200, 200), current.text
    assert current.headers['content-location'] == searching('lump', cursor=cursor)
    assert 'content-location' not in pinned.headers
    assert pinned.headers['etag'] == f'"{hashlib.sha256(pinned.content).hexdigest()}"'


# --- the pages ---


def _walk(
    client: TestClient, url: str, text: str, filters: dict[str, Any] | None = None, *, match: str = 'any'
) -> list[dict[str, Any]]:
    """Every page of the search at `url`, `next` followed, each held to the form of `next`, to the text asked and to
    the `filters` asked, if any."""
    pages: list[dict[str, Any]] = []
    following: str | None = url
    while following is not None and len(pages) < 5:
        body = answered(client, following)
        pages.append(body)
        assert (body['q'], body['match']) == (text, match)
        if filters:
            assert body['filters'] == filters
        following = body['next']
        assert (following is None) == (body['nextCursor'] is None)
        if following is not None:
            split = urlsplit(following)
            assert (split.scheme, split.netloc, split.path) == ('', '', urlsplit(searching(text)).path)
            asked = {'cursor': body['nextCursor'], 'match': match, 'q': text} | (filters or {})
            assert sorted(parse_qsl(split.query)) == sorted(parse_qsl(urlencode(asked, doseq=True)))
    assert following is None
    return pages


TEXTS: Final = {
    'one word': 'lump',
    'a space': 'lump pad',
    'an ampersand': 'lump & pad',
    'a plus': 'lump+pad',
    'a percent sign': 'lump %26 100%',
    'an accent': 'lump M\u00e9ni\u00e8re',
    'spaces around': '  lump  ',
    'a number sign and an equals sign': 'lump #=?',
}


@pytest.mark.parametrize('text', TEXTS.values(), ids=TEXTS.keys())
def test_following_next_walks_every_hit_once_in_the_order_of_one_long_search(
    client: TestClient, shared_database: Database, release: Release, text: str
) -> None:
    """Given a text that finds 45 concepts, whatever signs it holds, when `next` is followed as it is, then pages of 20,
    20 and 5, together the hits of one long search of the index in its order, each page stating `total` 45 and the text
    as asked, `next` the search of 26.09d with that text, the match and `nextCursor`."""
    whole = [hit.code for hit in _index(shared_database, release.index).search(text, limit=100, offset=0).hits]
    assert sorted(whole) == sorted(LUMPS)
    assert whole != sorted(whole), 'the order of this search is that of the codes, so it would not tell them apart'

    pages = _walk(client, searching(text), text)

    assert [len(page['hits']) for page in pages] == [PAGE, PAGE, 5]
    assert [code for page in pages for code in _codes(page)] == whole
    assert {page['total'] for page in pages} == {45}
    counts = {hit['code']: hit['childCount'] for page in pages for hit in page['hits']}
    assert counts == dict.fromkeys(LUMPS, 0) | {LUMPS[0]: LUMP_CHILDREN}


def test_a_walk_begun_on_current_stays_on_that_release(own_client: TestClient, database: Database) -> None:
    first = answered(own_client, searching('lump', 'current'))
    database.run(lambda connection: store.activate(connection, 'ncit', SYNTHETIC_VERSION))

    second = answered(own_client, first['next'])

    assert second['state']['version'] == FIXTURE_VERSION


@pytest.mark.parametrize(('text', 'sizes'), [('twenty', [PAGE]), ('twentyone', [PAGE, 1])], ids=['20', '21'])
def test_a_page_is_named_after_a_full_one_only_where_hits_remain(
    client: TestClient, text: str, sizes: list[int]
) -> None:
    assert [len(page['hits']) for page in _walk(client, searching(text), text)] == sizes


# --- all words ---


def test_with_all_the_answer_holds_the_concepts_with_every_word_in_one_name_and_says_so(
    client: TestClient, shared_database: Database, release: Release
) -> None:
    """Given `gamma ray`, of which one concept has only the first word, when all words are asked, then the other two
    are the answer, as the contract states, with `match` as asked, a `ranking` that says which way and a `total` that
    counts them."""
    index = _index(shared_database, release.index)

    response = client.get(searching('gamma ray', match='all'))

    assert response.status_code == 200, response.text
    assert_conforms(response)
    body = response.json()
    assert (body['match'], body['total'], sorted(_codes(body))) == ('all', 2, ['C2', 'C5'])
    assert body['ranking'] == index.ranking_of('all') != index.ranking
    assert answered(client, searching('gamma ray'))['total'] == 3


def test_with_all_words_that_stand_apart_in_the_names_of_one_concept_find_nothing(client: TestClient) -> None:
    body = answered(client, searching('delta ray', match='all'))

    assert (body['total'], body['hits'], body['next']) == (0, [], None)
    assert 'C2' in _codes(answered(client, searching('delta ray')))


def test_with_all_following_next_walks_every_hit_once_and_keeps_the_match(client: TestClient) -> None:
    pages = _walk(client, searching('lump forty', match='all'), 'lump forty', match='all')

    codes = [code for page in pages for code in _codes(page)]
    assert sorted(codes) == sorted(LUMPS[:40])  # `lump` is in 45 names, `forty` in 40 of them
    assert {page['total'] for page in pages} == {40}


def test_with_all_a_text_of_more_than_64_words_is_refused_as_with_any(client: TestClient) -> None:
    refused = [
        assert_problem(client.get(searching(_words(65), match=match)), '/problems/invalid-request')['detail']
        for match in ('any', 'all')
    ]

    assert refused == [refused[0]] * 2
    assert '64 words' in refused[0]


# --- the cursor ---


def _assert_refused(response: Response) -> dict[str, Any]:
    body = assert_problem(response, '/problems/invalid-request')
    assert 'cursor' in body['detail']
    return body


ELSEWHERE: Final = {
    'another text': searching('pad'),
    'the same word in another case': searching('Lump'),
    'the same text and a space': searching('lump '),
    'another release': searching('lump', SYNTHETIC_VERSION),
    'the children list': f'{concept_path(LUMPS[0])}/children',
    'the top concepts': f'/terminology/ncit@{FIXTURE_VERSION}/top-concepts',
}


@pytest.mark.parametrize('sent', ELSEWHERE.values(), ids=ELSEWHERE.keys())
def test_a_search_cursor_continues_no_other_search_and_no_other_list(client: TestClient, sent: str) -> None:
    """Given the cursor of a search, when it is sent with another text, on another release or to another list, then 400
    `invalid-request` naming the cursor; what it is sent to answers without it, and its own search with it."""
    cursor = cursor_of(client, searching('lump'))

    refused = _assert_refused(client.get(f'{sent}{"&" if "?" in sent else "?"}cursor={cursor}'))
    assert f'ncit@{refused["state"]["version"]}' in sent

    assert client.get(sent).status_code == 200
    assert client.get(searching('lump', cursor=cursor)).status_code == 200


@pytest.mark.parametrize('issued', ['children', 'top-concepts'])
def test_a_cursor_of_another_list_continues_no_search(client: TestClient, issued: str) -> None:
    lists = {
        'children': f'{concept_path(LUMPS[0])}/children',
        'top-concepts': f'/terminology/ncit@{FIXTURE_VERSION}/top-concepts',
    }
    cursor = cursor_of(client, lists[issued])
    assert client.get(searching('lump')).status_code == 200

    _ = _assert_refused(client.get(searching('lump', cursor=cursor)))


@pytest.mark.parametrize(('issued', 'sent'), [('any', 'all'), ('all', 'any')])
def test_a_cursor_continues_only_the_search_with_its_own_match(client: TestClient, issued: str, sent: str) -> None:
    """Given a text of one word, which both ways find the same, when the cursor of one `match` is sent with the other,
    then it is refused, and with its own it is followed."""
    cursor = cursor_of(client, searching('lump', match=issued))

    _ = _assert_refused(client.get(searching('lump', match=sent, cursor=cursor)))

    assert client.get(searching('lump', match=issued, cursor=cursor)).status_code == 200


def test_a_cursor_of_another_build_of_the_index_for_the_same_release_is_refused(
    loaded_release: State, release: Release, tmp_path: Path
) -> None:
    """Given a cursor issued while one build of a release's index served, when the service is started again, on the same
    build it follows it; on another build of the same release it is 400."""
    del loaded_release
    again = tmp_path / 'again'
    _ = search.build(release.state, again)
    with TestClient(create_app(search=release.index, search_processes=1), follow_redirects=False) as running:
        cursor = cursor_of(running, searching('lump'))

    with TestClient(create_app(search=release.index, search_processes=1), follow_redirects=False) as running:
        assert running.get(searching('lump', cursor=cursor)).status_code == 200
    with TestClient(create_app(search=again, search_processes=1), follow_redirects=False) as running:
        _ = _assert_refused(running.get(searching('lump', cursor=cursor)))


def test_a_cursor_of_another_ranking_of_the_same_index_is_refused(
    loaded_release: State, release: Release, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a cursor issued under one version of the search package, when the service is started again under another
    (the version `oncospec.search` reads is replaced), then 400: the order may differ, so a walk does not go on."""
    del loaded_release
    with TestClient(create_app(search=release.index, search_processes=1), follow_redirects=False) as running:
        cursor = cursor_of(running, searching('lump'))

    def upgraded(_package: str) -> str:
        return '999.0'

    monkeypatch.setattr(search, 'version', upgraded)

    with TestClient(create_app(search=release.index, search_processes=1), follow_redirects=False) as running:
        assert '999.0' in answered(running, searching('lump'))['ranking']
        _ = _assert_refused(running.get(searching('lump', cursor=cursor)))


def _offset_replaced(client: TestClient, text: str, value: object) -> str:
    """The cursor of the first page of `text`, the offset it holds, 20, replaced by `value`."""
    parts = parts_of(cursor_of(client, searching(text)))
    places = [place for place, part in enumerate(parts) if type(part) is int and part == PAGE]
    assert len(places) == 1, f'the cursor holds no one offset of 20: {parts}'
    return cursor_holding([*parts[: places[0]], value, *parts[places[0] + 1 :]])


def test_a_cursor_holding_another_multiple_of_the_page_within_the_total_is_followed(
    client: TestClient,
) -> None:
    """The control of the forged offsets: what refuses them is the offset, not the rewriting."""
    body = answered(client, searching('lump', cursor=_offset_replaced(client, 'lump', 40)))

    assert len(body['hits']) == 5


FORGED: Final[dict[str, object]] = {
    'zero': 0,
    'negative': -PAGE,
    'no multiple of the page': 21,
    'a boolean': True,
    'a string': str(PAGE),
    'other text': 'zzforgedzz',
    'at the total': 40,
    'past the total': 60,
    'past any 64-bit number': 2**64 * PAGE,
    'a fraction': 20.5,
    'null': None,
}
"""Offsets the service never issues for a search of 40 hits."""


@pytest.mark.parametrize('value', FORGED.values(), ids=FORGED.keys())
def test_a_cursor_with_a_forged_offset_is_refused_and_not_echoed(client: TestClient, value: object) -> None:
    assert answered(client, searching('forty'))['total'] == 40
    forged = _offset_replaced(client, 'forty', value)

    response = client.get(searching('forty', cursor=forged))

    assert _assert_refused(response)['state']['version'] == FIXTURE_VERSION
    for echoed in (forged, 'zzforgedzz', str(2**64 * PAGE)):
        assert echoed not in response.text


def test_an_issued_cursor_with_any_part_replaced_is_refused(client: TestClient) -> None:
    """Given an issued cursor, when each part in turn is replaced by a lone surrogate, which no answer can carry, then
    400 `invalid-request`, never a server error."""
    parts = parts_of(cursor_of(client, searching('lump')))

    for place in range(len(parts)):
        changed = cursor_holding([*parts[:place], '\ud800', *parts[place + 1 :]])
        _ = assert_problem(client.get(searching('lump', cursor=changed)), '/problems/invalid-request')


def test_a_cursor_written_otherwise_or_that_does_not_decode_is_refused(client: TestClient) -> None:
    """Given an issued cursor rewritten to say the same in other text, and texts that decode to nothing the service
    issues, then 400 `invalid-request` naming the cursor; as issued it is followed."""
    cursor = cursor_of(client, searching('lump'))
    rewrites: dict[str, Callable[[str], str]] = {
        **OUTSIDE_THE_CONTRACTS_FORM,
        'other JSON text': lambda held: encoded(json.dumps(parts_of(held))),
    }
    changed = {name: rewrite(cursor) for name, rewrite in rewrites.items()}
    assert cursor not in changed.values()

    for name, bad in (changed | BAD_CURSORS).items():
        response = client.get(f'{searching("lump")}&cursor={bad}')

        assert response.status_code == 400, f'{name}: {response.text}'
        _ = _assert_refused(response)

    assert client.get(searching('lump', cursor=cursor)).status_code == 200


# --- the filters ---


def _lumps(*indexes: int) -> list[str]:
    return [LUMPS[index] for index in indexes]


NARROWED: Final[dict[str, tuple[dict[str, Any], list[str]]]] = {
    'has the property': ({'property': 'P363'}, LUMPS[:35]),
    'the exact value, ranked behind a page of others': ({'property': 'P363:Malignant'}, LUMPS[:25]),
    'the value in the other case': ({'property': 'P363:malignant'}, LUMPS[25:30]),
    'a value with a colon': ({'property': 'P363:Stage: II'}, LUMPS[30:35]),
    'has a property though its value is too long to ask for': ({'property': 'P97'}, _lumps(40, 41)),
    'a value of 200 characters': ({'property': f'P97:{SHORT_ENOUGH}'}, _lumps(41)),
    'a value set': ({'valueSet': 'C3000'}, LUMPS[::2]),
    'in any value set': ({'valueSet': '*'}, sorted([*LUMPS[::2], LUMPS[1]])),
    'both filters': ({'property': 'P363:Malignant', 'valueSet': 'C3000'}, LUMPS[:25:2]),
    'a value nobody has': ({'property': 'P363:Benign'}, []),
    'a property nobody has': ({'property': 'P999'}, []),
    'a value set without members': ({'valueSet': 'C3002'}, []),
    'the stage retired': ({'stage': ['retired']}, [*LUMPS[:20], LUMPS[24]]),
    'the stage obsolete': ({'stage': ['obsolete']}, _lumps(22, 44)),
    'the stage deprecated, which the owl mark is not': ({'stage': ['deprecated']}, _lumps(43)),
    'the stage active': ({'stage': ['active']}, [*_lumps(20, 21, 23), *LUMPS[25:43]]),
    'either of two stages': ({'stage': ['obsolete', 'retired']}, [*LUMPS[:20], *_lumps(22, 24, 44)]),
    'every stage': ({'stage': list(STAGES)}, LUMPS),
    'a status of the release': ({'status': 'Header_Concept'}, [*LUMPS[:20], *_lumps(22, 23)]),
    'a status, which the deprecation mark does not give': ({'status': 'Retired_Concept'}, LUMPS[:20]),
    'all four filters': (
        {'property': 'P363:Malignant', 'stage': ['retired'], 'status': 'Header_Concept', 'valueSet': 'C3000'},
        LUMPS[:20:2],
    ),
    'all four filters, another stage': (
        {'property': 'P363:Malignant', 'stage': ['obsolete'], 'status': 'Header_Concept', 'valueSet': 'C3000'},
        _lumps(22),
    ),
}


@pytest.mark.parametrize(('filters', 'kept'), NARROWED.values(), ids=NARROWED.keys())
def test_a_filtered_search_is_the_unfiltered_one_with_the_others_left_out(
    client: TestClient, filters: dict[str, Any], kept: list[str]
) -> None:
    """Given a text that finds 45 concepts, when it is searched with filters, stages given in reverse order, then
    each page states the filters asked, the stages in the order active, deprecated, obsolete, retired,
    and the `total` of those they keep, and following `next` gives each of them once, in the order of the unfiltered
    search."""
    whole = [code for page in _walk(client, searching('lump'), 'lump') for code in _codes(page)]
    assert len(whole) == len(LUMPS)

    url = searching('lump', **{name: value[::-1] if name == 'stage' else value for name, value in filters.items()})

    response = client.get(url)
    assert response.status_code == 200, response.text
    assert_conforms(response)
    pages = _walk(client, url, 'lump', filters)

    assert response.json()['filters'] == filters
    assert [code for page in pages for code in _codes(page)] == [code for code in whole if code in kept]
    assert {page['total'] for page in pages} == {len(kept)}


FIXTURE_TEXT: Final = 'neoplasm sarcoma cell disease retired'
FIXTURE_FILTERS: Final[tuple[dict[str, Any], ...]] = (
    {'stage': ['retired']},
    {'stage': ['active']},
    {'status': 'Header_Concept'},
    {'stage': ['active'], 'property': 'P97', 'valueSet': '*'},
    {'property': 'P106:Neoplastic Process'},
    {'property': 'P363:Undetermined'},
    {'property': 'P97'},
    {'valueSet': 'C138188'},
    {'valueSet': '*'},
    {'property': 'P363:Undetermined', 'valueSet': '*'},
)


def _rows(state_dir: Path, name: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (state_dir / name).read_text(encoding='utf-8').splitlines()]


def _statuses_in_the_files(state_dir: Path) -> dict[str, list[str]]:
    """Each concept's statuses (P310) as the built files give them."""
    return {
        row['code']: [entry['value'] for entry in row['annotations'] if entry['code'] == 'P310']
        for row in _rows(state_dir, 'concepts.jsonl')
    }


def _stages_in_the_files(state_dir: Path) -> dict[str, str]:
    """Each concept's stage as the built files give it: the furthest it has reached."""
    stages: dict[str, str] = {}
    statuses = _statuses_in_the_files(state_dir)
    for row in _rows(state_dir, 'concepts.jsonl'):
        held = set(statuses[row['code']])
        if any(entry['code'] == 'owl:deprecated' for entry in row['annotations']):
            held.add('Retired_Concept')
        reached = [word for word in ('Retired', 'Obsolete', 'Deprecated') if f'{word}_Concept' in held]
        stages[row['code']] = reached[0].lower() if reached else 'active'
    return stages


def _in_the_files(state_dir: Path, filters: dict[str, Any]) -> set[str]:
    """The codes with a word of `FIXTURE_TEXT` in a name that `filters` keep, worked out from the built files."""
    asked = set(words(FIXTURE_TEXT))
    found = {row['code'] for row in _rows(state_dir, 'names.jsonl') if asked & set(words(row['text']))}
    if 'stage' in filters:
        found &= {code for code, stage in _stages_in_the_files(state_dir).items() if stage in filters['stage']}
    if 'status' in filters:
        found &= {code for code, held in _statuses_in_the_files(state_dir).items() if filters['status'] in held}
    if 'property' in filters:
        code, colon, value = filters['property'].partition(':')
        found &= {
            row['code']
            for row in _rows(state_dir, 'concepts.jsonl')
            if any(held['code'] == code and (not colon or held['value'] == value) for held in row['annotations'])
        }
    if 'valueSet' in filters:
        found &= {
            row['code']
            for row in _rows(state_dir, 'associations.jsonl')
            if row['association'] == 'A8' and filters['valueSet'] in {'*', row['target']}
        }
    return found


def _in_the_store(database: Database, state: State, filters: dict[str, Any]) -> set[str] | None:
    """The same by the read store's search, word by word; None where it cannot say it (a property without a value, a
    stage)."""
    prop, colon, value = filters.get('property', '').partition(':')
    if (prop and not colon) or 'stage' in filters:
        return None
    return {
        hit.code
        for word in words(FIXTURE_TEXT)
        for hit in database.run(
            lambda connection, word=word: queries.search(
                connection,
                state,
                text=word,
                match='words',
                status=filters.get('status'),
                prop=prop or None,
                value=value if prop else None,
                value_set=filters.get('valueSet'),
                limit=1000,
            )
        ).hits
    }


def test_over_the_fixture_the_filters_keep_what_the_files_and_the_read_stores_search_keep(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    del reader
    state = load_fixture_state(database, tmp_path)
    _ = search.build(tmp_path / 'state', tmp_path / 'index')

    with TestClient(create_app(search=tmp_path / 'index', search_processes=1), follow_redirects=False) as running:
        whole = [code for page in _walk(running, searching(FIXTURE_TEXT), FIXTURE_TEXT) for code in _codes(page)]
        for filters in FIXTURE_FILTERS:
            expected = _in_the_files(tmp_path / 'state', filters) & set(whole)
            assert 0 < len(expected) < len(whole), f'{filters} narrows nothing or everything'
            stored = _in_the_store(database, state, filters)
            assert stored is None or stored == _in_the_files(tmp_path / 'state', filters), filters

            pages = _walk(running, searching(FIXTURE_TEXT, **filters), FIXTURE_TEXT, filters)

            assert [code for page in pages for code in _codes(page)] == [code for code in whole if code in expected]
            assert {page['total'] for page in pages} == {len(expected)}, filters
        none = answered(running, searching(FIXTURE_TEXT, stage=['deprecated', 'obsolete']))
        assert (none['hits'], none['total']) == ([], 0), 'a stage no concept of the release has is no refusal'


OTHER_FILTERS: Final[dict[str, tuple[dict[str, Any], dict[str, Any]]]] = {
    'filtered, then not': ({'property': 'P363:Malignant'}, {}),
    'not filtered, then filtered': ({}, {'property': 'P363:Malignant'}),
    'the property, then one value of it': ({'property': 'P363'}, {'property': 'P363:Malignant'}),
    'one value set, then any': ({'valueSet': 'C3000'}, {'valueSet': '*'}),
    'one filter, then another': ({'valueSet': '*'}, {'property': 'P363'}),
    'one stage, then another': ({'stage': ['retired']}, {'stage': ['active']}),
    'two stages, then one of them': ({'stage': ['active', 'retired']}, {'stage': ['retired']}),
    'a stage, then none': ({'stage': ['active']}, {}),
    'a status, then none': ({'status': 'Header_Concept'}, {}),
    'a stage, then a status': ({'stage': ['retired']}, {'status': 'Header_Concept'}),
}
"""Each search keeps more than a page, so that no refusal is for an offset past its end."""


@pytest.mark.parametrize(('issued', 'sent'), OTHER_FILTERS.values(), ids=OTHER_FILTERS.keys())
def test_a_cursor_continues_only_the_search_with_its_own_filters(
    client: TestClient, issued: dict[str, Any], sent: dict[str, Any]
) -> None:
    cursor = cursor_of(client, searching('lump', **issued))
    assert answered(client, searching('lump', **sent))['total'] > PAGE

    _ = _assert_refused(client.get(searching('lump', **sent, cursor=cursor)))

    assert client.get(searching('lump', **issued, cursor=cursor)).status_code == 200


def test_a_cursor_of_the_same_stages_in_another_order_is_followed(client: TestClient) -> None:
    stages = ['active', 'retired']
    cursor = cursor_of(client, searching('lump', stage=stages))

    followed = answered(client, searching('lump', stage=stages[::-1], cursor=cursor))

    assert followed == answered(client, searching('lump', stage=stages, cursor=cursor))


REFUSED: Final[dict[str, tuple[str, str | list[str]]]] = {
    'a status in the place of a stage': ('stage', 'Deprecated_Concept'),
    'a stage in capitals': ('stage', 'ACTIVE'),
    'a word that is no stage': ('stage', 'header'),
    'a stage and a word that is none': ('stage', ['active', 'Retired_Concept']),
    'an empty stage': ('stage', ''),
    'the same stage twice': ('stage', ['retired', 'retired']),
    'a status the release does not list': ('status', 'Provisional_Concept'),
    'a status in another case': ('status', 'header_concept'),
    'an empty status': ('status', ''),
    'a property code the release does not have': ('property', 'P9999'),
    'a property code in another case': ('property', 'p363'),
    'a value without a property': ('property', ':Malignant'),
    'an empty property': ('property', ''),
    'a property with an empty value': ('property', 'P363:'),
    'a value of 201 characters': ('property', f'P97:{TOO_LONG}'),
    'a value set the release does not have': ('valueSet', 'C999999'),
    'a concept that is no value set': ('valueSet', 'C1'),
    'a concept flagged as not published, without members': ('valueSet', 'C3003'),
    'a text that is no code': ('valueSet', 'lumps'),
    'an empty value set': ('valueSet', ''),
}


@pytest.mark.parametrize(('name', 'value'), REFUSED.values(), ids=REFUSED.keys())
def test_a_filter_the_release_cannot_answer_is_an_invalid_request_naming_it(
    client: TestClient, name: str, value: str | list[str]
) -> None:
    response = client.get(searching('lump', FIXTURE_VERSION, **{name: value}))

    body = assert_problem(response, '/problems/invalid-request')
    assert_conforms(response)
    assert name in body['detail']
    assert body['state']['version'] == FIXTURE_VERSION
    if len(value) > 200:
        assert '200' in body['detail']


# --- the stage of a concept ---

EVERY_NAME: Final = 'gamma delta child lump'
"""A text that finds every concept of the release that has a name."""
KINDS: Final = {
    'retired and deprecated': (2, 'retired'),
    'retired and obsolete': (0, 'retired'),
    'retired by status alone': (18, 'retired'),
    'deprecated without a status': (24, 'retired'),
    'header and obsolete': (22, 'obsolete'),
    'deprecated and obsolete': (44, 'obsolete'),
    'Deprecated_Concept alone': (43, 'deprecated'),
    'header alone': (23, 'active'),
    'no status': (26, 'active'),
}
"""A lump of each kind, and the furthest stage it has reached."""


def test_the_stage_filter_and_the_hits_give_each_concept_the_furthest_stage_it_has_reached(
    client: TestClient, release: Release
) -> None:
    """Given concepts of every kind in `KINDS`, then each hit has the stage the files give it, its statuses as they are
    and no `active`; each stage asked for keeps exactly the hits that have it, and all four together what no filter
    keeps."""
    stages = _stages_in_the_files(release.state)
    assert [stages[LUMPS[index]] for index, _ in KINDS.values()] == [stage for _, stage in KINDS.values()]
    statuses = _statuses_in_the_files(release.state)
    hits = [hit for page in _walk(client, searching(EVERY_NAME), EVERY_NAME) for hit in page['hits']]
    codes = [hit['code'] for hit in hits]
    assert sorted(codes) == sorted({row['code'] for row in _rows(release.state, 'names.jsonl')})

    said = {hit['code']: hit.get('stage') for hit in hits}

    assert said == {code: stages[code] for code in codes}
    assert {hit['code']: hit.get('status', []) for hit in hits} == {code: statuses[code] for code in codes}
    assert not [hit['code'] for hit in hits if 'active' in hit]
    marked = {
        row['code']
        for row in _rows(release.state, 'concepts.jsonl')
        if any(entry['code'] == 'owl:deprecated' for entry in row['annotations'])
    }
    assert {hit['code'] for hit in hits if hit.get('deprecated')} == marked & set(codes)
    for asked in [[stage] for stage in STAGES] + [list(STAGES)]:
        pages = _walk(client, searching(EVERY_NAME, stage=asked), EVERY_NAME, {'stage': asked})
        assert [code for page in pages for code in _codes(page)] == [c for c in codes if stages[c] in asked], asked


def test_a_concept_has_the_same_stage_in_a_read_a_batch_and_a_list_and_a_code_without_one_has_none(
    client: TestClient,
) -> None:
    expected = {LUMPS[index]: stage for index, stage in KINDS.values() if index != 2}
    terminology = f'/terminology/ncit@{FIXTURE_VERSION}'

    reads = {code: client.get(concept_path(code)) for code in expected}
    batch = client.post(f'{terminology}/concepts:batchGet', json={'codes': list(expected)})
    listed = client.get(f'{terminology}/top-concepts')
    parents = client.get(f'{concept_path(LUMPS[25])}/parents')

    codes = [response.status_code for response in (*reads.values(), batch, listed, parents)]
    assert codes == [200] * (len(expected) + 3)
    assert_conforms(reads[LUMPS[18]], '/terminology/{t}@{v}/concepts/{code}')
    items = {item['code']: item for item in listed.json()['topConcepts']}
    read = {code: response.json()['concept'] for code, response in reads.items()}
    batched = {one['key']: one['concept'] for one in batch.json()['results']}
    for concepts in (read, batched, items):
        assert {code: concepts[code].get('stage') for code in expected} == expected
        assert not [code for code in expected if 'active' in concepts[code]]
        marked, only_by_status = concepts[LUMPS[24]], concepts[LUMPS[43]]
        assert (marked.get('deprecated'), marked.get('stage')) == (True, 'retired')
        assert ('deprecated' in only_by_status, only_by_status.get('stage')) == (False, 'deprecated')
    assert parents.json()['parents'] == [{'code': ABSENT_PARENT, 'edges': ['stated']}]


# --- the query ---

SEARCH: Final = f'/terminology/ncit@{FIXTURE_VERSION}/concepts:search'
INVALID_QUERIES: Final = {
    'no parameter': '',
    'no q': 'match=any',
    'no match': 'q=lump',
    'another match': 'q=lump&match=phrase',
    'an empty match': 'q=lump&match=',
    'match in upper case': 'q=lump&match=ANY',
    'q twice': 'q=lump&q=lump&match=any',
    'match twice': 'q=lump&match=any&match=any',
    'cursor twice': 'q=lump&match=any&cursor={c}&cursor={c}',
    'status twice': 'q=lump&match=any&status=Header_Concept&status=Retired_Concept',
    'property twice': 'q=lump&match=any&property=P363&property=P363',
    'valueSet twice': 'q=lump&match=any&valueSet=C3000&valueSet=C3000',
    'a limit': 'q=lump&match=any&limit=5',
    'an offset': 'q=lump&match=any&offset=20',
    'a view': 'q=lump&match=any&view=full',
    'a filter in another case': 'q=lump&match=any&Status=x',
    'an empty part': 'q=lump&match=any&',
}


@pytest.mark.parametrize('query', INVALID_QUERIES.values(), ids=INVALID_QUERIES.keys())
def test_a_query_outside_the_contract_is_an_invalid_request(client: TestClient, query: str) -> None:
    cursor = cursor_of(client, searching('lump'))

    _ = assert_problem(client.get(f'{SEARCH}?{query.format(c=cursor)}'), '/problems/invalid-request')

    assert client.get(f'{SEARCH}?q=lump&match=any&cursor={cursor}').status_code == 200


BAD_TEXTS: Final = {
    'empty': '',
    '201 characters': 'a' * 201,
    'spaces only': '   ',
    'no-break spaces only': '\u00a0\u00a0',
    'a tab': 'lump\tpad',
    'a line break': 'lump\npad',
    'a line break at the end': 'lump\n',
    'a null': 'lump\0',
    'a delete character': 'lump\x7f',
    'a C1 control': 'lump\x9f',
}


@pytest.mark.parametrize('text', BAD_TEXTS.values(), ids=BAD_TEXTS.keys())
def test_a_text_outside_the_contract_is_an_invalid_request(client: TestClient, text: str) -> None:
    _ = assert_problem(client.get(searching(text)), '/problems/invalid-request')


@pytest.mark.parametrize('text', ['x', 'lump ' + 'a' * 195], ids=['1 character', '200 characters'])
def test_a_text_at_the_contracts_bounds_is_searched(client: TestClient, text: str) -> None:
    assert answered(client, searching(text))['q'] == text


def _words(count: int) -> str:
    """`count` distinct words of two letters that no name holds."""
    letters = 'bcdfghjkm'
    return ' '.join([first + second for first in letters for second in letters][:count])


def test_the_64th_word_of_a_text_is_searched(client: TestClient) -> None:
    assert answered(client, searching(f'{_words(63)} lump'))['total'] == len(LUMPS)


@pytest.mark.parametrize('text', [f'{_words(64)} lump', f'lump {_words(64)}'], ids=['lump last', 'lump first'])
def test_a_text_of_65_words_is_refused_saying_so_and_not_answered_for_its_first_64(
    client: TestClient, shared_database: Database, release: Release, text: str
) -> None:
    assert _index(shared_database, release.index).search(text, limit=1, offset=0).words_not_searched == 1

    body = assert_problem(client.get(searching(text)), '/problems/invalid-request')

    assert '64' in body['detail']
    assert body['state']['version'] == FIXTURE_VERSION


def test_a_text_the_index_refuses_is_an_invalid_request_with_its_reason(
    loaded_release: State, release: Release, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Given an index that refuses a text the contract lets through, then 400 naming the parameter, the index's reason
    and the state, not a server error."""
    del loaded_release
    _ = Probe(monkeypatch, tmp_path / 'probe')

    with TestClient(create_app(search=release.index, search_processes=1), follow_redirects=False) as running:
        body = assert_problem(running.get(searching('zzrefused')), '/problems/invalid-request')

    assert "query's q" in body['detail']
    assert 'a reason of its own' in body['detail']
    assert body['state']['version'] == FIXTURE_VERSION


# --- which index answers ---


@pytest.mark.parametrize('order', [(FIXTURE_VERSION, SYNTHETIC_VERSION), (SYNTHETIC_VERSION, FIXTURE_VERSION)])
def test_each_release_is_searched_in_its_own_index_and_current_follows_an_activation(
    own_client: TestClient, database: Database, order: tuple[str, str]
) -> None:
    found = {FIXTURE_VERSION: ['C1', 'C2', 'C5'], SYNTHETIC_VERSION: ['C1', 'C5', 'C6']}

    def read(version: str) -> tuple[str, list[str]]:
        body = answered(own_client, searching('gamma', version))
        return body['state']['version'], sorted(_codes(body))

    pinned = [read(version) for version in order * 2]
    before = read('current')
    database.run(lambda connection: store.activate(connection, 'ncit', SYNTHETIC_VERSION))
    after = read('current')

    assert pinned == [(version, found[version]) for version in order * 2]
    assert before == (FIXTURE_VERSION, found[FIXTURE_VERSION])
    assert after == (SYNTHETIC_VERSION, found[SYNTHETIC_VERSION])


def _not_built(response: Response, version: str) -> None:
    body = assert_problem(response, '/problems/search-not-built')
    assert version in body['detail']
    assert body['state']['version'] == version


@pytest.mark.parametrize('held', ['no --search', 'an empty directory', "only another state's index"])
def test_a_loaded_state_without_an_index_is_search_not_built_and_the_service_serves(
    database: Database, reader: Reader, release: Release, tmp_path: Path, held: str
) -> None:
    del reader
    _ = load_current(database, release.state)
    directory = tmp_path / 'index'
    directory.mkdir()
    if held == "only another state's index":
        _ = search.build(release.second, directory)
    app = create_app() if held == 'no --search' else create_app(search=directory, search_processes=1)

    with TestClient(app, follow_redirects=False) as running:
        _not_built(running.get(searching('gamma', 'current')), FIXTURE_VERSION)
        assert running.get(concept_path('C1')).status_code == 200


def test_one_state_without_an_index_does_not_stop_the_search_of_another(
    loaded_release: State, release: Release, tmp_path: Path
) -> None:
    del loaded_release
    directory = tmp_path / 'index'
    _ = search.build(release.state, directory)

    with TestClient(create_app(search=directory, search_processes=1), follow_redirects=False) as running:
        assert answered(running, searching('gamma'))['total'] == 3
        _not_built(running.get(searching('gamma', SYNTHETIC_VERSION)), SYNTHETIC_VERSION)


@pytest.mark.parametrize('searching_at_all', [True, False], ids=['--search', 'no --search'])
def test_a_loaded_release_without_a_search_index_is_named_in_the_log_at_the_start(
    loaded_release: State,
    release: Release,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    *,
    searching_at_all: bool,
) -> None:
    """Given two loaded releases and a directory with the index of one, when the service starts, then the log names the
    other, by words, as one that is not searched; a service that searches nothing names neither."""
    del loaded_release
    directory = tmp_path / 'index'
    _ = search.build(release.state, directory)
    app = create_app(search=directory, search_processes=1) if searching_at_all else create_app()

    with caplog.at_level(logging.WARNING, logger='oncospec'), TestClient(app):
        pass

    said = [record.getMessage() for record in caplog.records if 'search index' in record.getMessage()]
    missing = f'ncit@{SYNTHETIC_VERSION} has no search index: that release is not searched by words'
    assert said == ([missing] if searching_at_all else [])


def test_a_state_loaded_after_the_start_has_no_index_until_the_next(
    database: Database, reader: Reader, release: Release
) -> None:
    """Given a service started with one state loaded, when a second one whose index is in the directory is loaded, then
    its search is `search-not-built`, and after a restart it is answered."""
    del reader
    _ = load_current(database, release.state)

    with TestClient(create_app(search=release.index, search_processes=1), follow_redirects=False) as running:
        database.run(lambda connection: store.load(connection, release.second))
        _not_built(running.get(searching('gamma', SYNTHETIC_VERSION)), SYNTHETIC_VERSION)
    with TestClient(create_app(search=release.index, search_processes=1), follow_redirects=False) as running:
        assert answered(running, searching('gamma', SYNTHETIC_VERSION))['total'] == 3


def test_an_index_is_never_used_for_another_content_of_the_same_release(
    database: Database, reader: Reader, release: Release, tmp_path: Path
) -> None:
    """Given a running service, when the store is emptied and another build of the same version is loaded, whose schema
    gets the same name, then `search-not-built`: the index opened for the first content does not answer for it."""
    del reader
    old = load_current(database, release.state)
    corrected = _build(tmp_path / 'corrected', klass('C1', _named('Corrected')), FIXTURE_VERSION)

    with TestClient(create_app(search=release.index, search_processes=1), follow_redirects=False) as running:
        assert answered(running, searching('gamma'))['total'] == 3
        sql(database, f'drop schema {old.schema} cascade; truncate oncospec.states, oncospec.current restart identity')
        new = load_current(database, corrected)
        assert new.schema == old.schema, 'the case this test is about did not come up'

        _not_built(running.get(searching('gamma')), FIXTURE_VERSION)


@pytest.mark.parametrize(
    'path',
    [
        searching('gamma', '99.99z'),
        searching('gamma', '2026-07-01').replace('ncit@', 'cadsr@'),
        searching('gamma').replace('ncit@', 'nope@'),
    ],
    ids=['a version never loaded', 'a registry', 'a terminology never loaded'],
)
@pytest.mark.parametrize('with_search', [True, False], ids=['--search', 'no --search'])
def test_a_state_that_is_not_loaded_is_unknown_whether_or_not_search_is_served(  # noqa: PLR0913, PLR0917
    database: Database, reader: Reader, release: Release, tmp_path: Path, path: str, with_search: bool
) -> None:
    """A loaded registry has no index and does not stop the start."""
    del reader
    _ = load_current(database, release.state)
    _ = load_registry_state(database, tmp_path)
    app = create_app(search=release.index, search_processes=1) if with_search else create_app()

    with TestClient(app, follow_redirects=False) as running:
        body = assert_problem(running.get(path), '/problems/unknown-state')

    assert 'state' not in body


def test_a_state_in_a_layout_the_service_cannot_read_is_not_implemented(
    database: Database, loaded_release: State, release: Release
) -> None:
    del loaded_release
    sql(database, 'update oncospec.states set layout = 2')

    with TestClient(create_app(search=release.index, search_processes=1), follow_redirects=False) as running:
        body = assert_problem(running.get(searching('gamma')), '/problems/unreadable-layout')

    assert body['state']['version'] == FIXTURE_VERSION


def test_an_index_and_folder_the_service_may_only_read_are_served(
    loaded_release: State, release: Release, tmp_path: Path
) -> None:
    del loaded_release
    directory = _copied(release, tmp_path)
    for path in directory.iterdir():
        path.chmod(0o444)
    directory.chmod(0o555)
    try:
        with TestClient(create_app(search=directory, search_processes=1), follow_redirects=False) as running:
            assert answered(running, searching('gamma'))['total'] == 3
    finally:
        directory.chmod(0o755)


# --- an index file that changes under the service ---


def _removed(path: Path, _release: Release, _scratch: Path) -> None:
    path.unlink()


def _rebuilt(path: Path, release: Release, scratch: Path) -> None:
    _ = search.build(release.state, scratch).replace(path)


def _overwritten(path: Path, release: Release, scratch: Path) -> None:
    _ = search.build(release.second, scratch).replace(path)


@pytest.mark.parametrize('change', [_removed, _rebuilt, _overwritten], ids=['removed', 'rebuilt', 'other content'])
def test_an_index_file_replaced_or_removed_is_search_unavailable_naming_no_file_but_in_the_log(
    loaded_release: State,
    release: Release,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    change: Callable[[Path, Release, Path], None],
) -> None:
    del loaded_release
    directory = _copied(release, tmp_path)
    path = _file_of(directory)

    with TestClient(create_app(search=directory, search_processes=1), follow_redirects=False) as running:
        assert answered(running, searching('gamma'))['total'] == 3
        change(path, release, tmp_path / 'scratch')
        with caplog.at_level(logging.WARNING, logger='oncospec'):
            response = running.get(searching('gamma'))
        assert running.get(concept_path('C1')).status_code == 200

    body = assert_problem(response, '/problems/search-unavailable')
    assert body['detail']
    assert body['state']['version'] == FIXTURE_VERSION
    assert response.headers.get('retry-after', '').isdigit()
    for leak in ('.sqlite3', str(tmp_path), path.stem):
        assert leak not in response.text
    assert path.name in caplog.text


# --- slow and many searches ---


def _limit(monkeypatch: pytest.MonkeyPatch, seconds: float, operation: str = 'A8') -> None:
    monkeypatch.setitem(service.TIME_LIMITS, operation, seconds)


def _unanswered(response: Response) -> None:
    body = assert_problem(response, '/problems/search-unavailable')
    assert body['state']['version'] == FIXTURE_VERSION
    assert response.headers.get('retry-after', '').isdigit()


@final
class Arrivals:
    """The app, telling when a number of searches has reached it."""

    def __init__(self, app: ASGIApp) -> None:
        self.app: Final = app
        self.seen = 0
        self._changed: Final = threading.Condition()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] == 'http' and str(scope['path']).endswith(':search'):
            with self._changed:
                self.seen += 1
                self._changed.notify_all()
        await self.app(scope, receive, send)

    def wait_seen(self, count: int) -> bool:
        with self._changed:
            return self._changed.wait_for(lambda: self.seen >= count, timeout=15)


def _app(release: Release, processes: int | None) -> FastAPI:
    if processes is None:
        return create_app(search=release.index)
    return create_app(search=release.index, search_processes=processes)


def test_as_many_searches_run_at_once_as_there_are_processes_and_one_more_waits_its_turn(
    loaded_release: State, release: Release, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Given three search processes and three searches that have not returned, when a fourth is asked, then it is
    neither run nor refused: it is still unanswered after another read was, and once the three have ended it is 200."""
    del loaded_release
    probe = Probe(monkeypatch, tmp_path / 'probe')
    app = Arrivals(_app(release, 3))
    _limit(monkeypatch, LONG)

    with (
        TestClient(app, follow_redirects=False) as running,
        ThreadPoolExecutor(4) as pool,
        probe.holding(),
    ):
        first = [pool.submit(running.get, searching('lump')) for _ in range(3)]
        assert probe.wait_began(3), f'{probe.began} searches run at once'
        fourth = pool.submit(running.get, searching('gamma'))
        assert app.wait_seen(4)
        assert running.get(concept_path('C1')).status_code == 200
        assert not fourth.done(), fourth.result().text
        assert probe.began == 3
        probe.release()
        statuses = [future.result(timeout=20).status_code for future in (*first, fourth)]

    assert statuses == [200] * 4
    assert probe.most == 3


@pytest.mark.parametrize(('processes', 'places'), [(None, 4), (2, 2)], ids=['4 by default', '2'])
def test_a_search_that_gets_no_place_in_a_quarter_of_the_limit_is_refused_then_and_never_runs(  # noqa: PLR0913, PLR0917
    loaded_release: State,
    release: Release,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    processes: int | None,
    places: int,
) -> None:
    """Given as many searches running as there are search processes, one limit for all of them, then a further one is
    503 after a quarter of the time limit and never runs, and the others are answered; then eight short searches at
    once are all answered. Else under a load just above what the places can do, every search would begin so late that
    none is answered."""
    del loaded_release
    probe = Probe(monkeypatch, tmp_path / 'probe')

    with (
        TestClient(_app(release, processes), follow_redirects=False) as running,
        ThreadPoolExecutor(8) as pool,
        probe.holding(),
    ):
        _limit(monkeypatch, LONG)
        first = [pool.submit(running.get, searching('lump')) for _ in range(places)]
        assert probe.wait_began(places), f'only {probe.began} searches run at once'
        _limit(monkeypatch, 4 * SHORT)
        further = pool.submit(running.get, searching('gamma'))
        _ = wait([further], timeout=2 * SHORT)  # past the quarter; a place comes free then, long before the limit
        probe.release()
        _unanswered(further.result(timeout=20))
        assert [future.result(timeout=20).status_code for future in first] == [200] * places
        _limit(monkeypatch, LONG)
        eight = [pool.submit(running.get, searching('lump')) for _ in range(8)]
        assert [future.result(timeout=20).status_code for future in eight] == [200] * 8

    assert probe.began == places + 8


def test_a_search_past_the_limit_is_unavailable_and_keeps_its_place_until_its_process_is_done_with_it(
    loaded_release: State,
    release: Release,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Given two searches in two stopped search processes past A8's limit, then each is 503 `search-unavailable` with
    `Retry-After`, naming the state; a third is refused a place, though the two requests have ended, and never runs.
    Once the processes go on the next is answered, and two can run at once again: the one that gave up waiting took no
    place with it."""
    del loaded_release
    probe = Probe(monkeypatch, tmp_path / 'probe')
    others = pids()  # the shared service's

    with (
        TestClient(_app(release, 2), follow_redirects=False) as running,
        ThreadPoolExecutor(2) as pool,
    ):
        _limit(monkeypatch, SHORT)
        with stopped(2, beside=others):
            answers = list(pool.map(running.get, [searching('lump')] * 2, timeout=20))
            _limit(monkeypatch, 4 * SHORT)
            third = pool.submit(running.get, searching('gamma'))
            _ = wait([third], timeout=2 * SHORT)  # past the quarter: a third that waits in the pool would now run

        refused = [*answers, third.result(timeout=20)]
        for response in refused:
            _unanswered(response)
        messages = [record.getMessage() for record in caplog.records if record.getMessage().startswith('no search (')]
        assert ['no answer within' in message for message in messages] == [True] * 3, messages
        for response in refused:  # the number in a reader's refusal finds the line about it
            assert sum(trace_of(response)['trace'] in message for message in messages) == 1, messages

        _limit(monkeypatch, LONG)
        assert answered(running, searching('gamma'))['total'] == 3
        before = probe.began
        assert before <= 3, 'the search that got no place ran'
        with probe.holding():
            again = [pool.submit(running.get, searching('lump')) for _ in range(2)]
            assert probe.wait_began(before + 2), f'only {probe.began - before} searches run at once afterwards'
        assert [future.result(timeout=20).status_code for future in again] == [200] * 2


def test_the_other_routes_answer_while_more_searches_hang_than_the_pool_has_connections(
    loaded_release: State, release: Release, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Given twelve searches unanswered, three running and nine waiting, more than the ten connections of the pool, when
    a concept and a list are read, then both are answered: no search holds the loop or a connection meanwhile."""
    del loaded_release
    probe = Probe(monkeypatch, tmp_path / 'probe')
    app = Arrivals(_app(release, 3))
    _limit(monkeypatch, LONG)
    for operation in ('A2', 'A4'):
        _limit(monkeypatch, BACKSTOP, operation)

    with (
        TestClient(app, follow_redirects=False) as running,
        ThreadPoolExecutor(12) as pool,
        probe.holding(),
    ):
        searches = [pool.submit(running.get, searching('lump')) for _ in range(12)]
        assert app.wait_seen(12)
        assert probe.wait_began(3), f'{probe.began} searches run at once'
        concept = running.get(concept_path('C1'))
        children = running.get(f'{concept_path("C1")}/children')
        unanswered = sum(not future.done() for future in searches)
        probe.release()
        statuses = [future.result(timeout=20).status_code for future in searches]

    assert (concept.status_code, children.status_code) == (200, 200), concept.text
    assert unanswered == 12
    assert statuses == [200] * 12


def test_one_deadline_holds_for_the_resolve_the_search_and_the_items_together(  # noqa: PLR0913, PLR0917
    database: Database,
    loaded_release: State,
    reader: Reader,
    release: Release,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Given a limit of 3 seconds and a resolve, a search and a read of the items each delayed by 0.4 of it (the
    catalogue locked, the search held, `concepts` locked), then 503: each is within the limit, the three together are
    past it. The delays are lower bounds: a service with one deadline is 503 however slow the machine; a slow machine
    can only hide a service with more than one."""
    probe = Probe(monkeypatch, tmp_path / 'probe')
    limit = 3.0
    delay = 0.4 * limit
    _limit(monkeypatch, limit)

    with (
        TestClient(_app(release, 1), follow_redirects=False) as running,
        ThreadPoolExecutor(1) as pool,
        locked_table(database, f'"{loaded_release.schema}".concepts') as let_items,
        locked_table(database, 'oncospec.states') as let_resolve,
        probe.holding(),
    ):
        asked = pool.submit(running.get, searching('gamma'))
        assert wait_for_lock_waiters(database, reader, 1)
        _ = wait([asked], timeout=delay)
        let_resolve()
        assert probe.wait_began(1)
        _ = wait([asked], timeout=delay)
        probe.release()
        _ = wait([asked], timeout=delay)
        let_items()
        response = asked.result(timeout=20)

    assert response.status_code == 503, response.text
    assert response.headers.get('retry-after', '').isdigit()


@pytest.mark.parametrize('table', ['the catalogue', 'concepts'], ids=['resolving', 'reading the items'])
def test_a_store_that_does_not_answer_within_a8s_limit_is_store_unavailable(
    database: Database, loaded_release: State, release: Release, monkeypatch: pytest.MonkeyPatch, table: str
) -> None:
    """Given the catalogue or `concepts` held locked, every limit but A8's set past the lock's end and A8's to half a
    second, then 503 `store-unavailable` with `Retry-After`, naming the state once it was resolved."""
    name = 'oncospec.states' if table == 'the catalogue' else f'"{loaded_release.schema}".concepts'
    for operation in [*service.TIME_LIMITS, 'A8']:
        _limit(monkeypatch, BACKSTOP * 6, operation)
    _limit(monkeypatch, 0.5)

    with (
        TestClient(create_app(search=release.index, search_processes=1), follow_redirects=False) as running,
        locked_table(database, name),
    ):
        response = running.get(searching('gamma'))

    body = assert_problem(response, '/problems/store-unavailable')
    assert response.headers.get('retry-after', '').isdigit()
    resolved = body.get('state', {}).get('version')
    assert resolved == (None if table == 'the catalogue' else FIXTURE_VERSION)


def _take_away(database: Database, reader: Reader) -> None:
    administer(f'alter database "{database.name}" allow_connections false')
    administer(
        f"select pg_terminate_backend(pid, 5000) from pg_stat_activity where datname = '{database.name}'"  # noqa: S608
        + f" and usename = '{reader.user}'"
    )


def test_a_store_gone_before_the_search_is_store_unavailable(
    database: Database, reader: Reader, own_client: TestClient
) -> None:
    assert own_client.get(searching('gamma')).status_code == 200
    try:
        _take_away(database, reader)
        response = own_client.get(searching('gamma'))
    finally:
        administer(f'alter database "{database.name}" allow_connections true')

    _ = assert_problem(response, '/problems/store-unavailable')
    assert response.headers.get('retry-after', '').isdigit()


def test_a_store_gone_while_the_search_runs_is_store_unavailable_naming_the_state(  # noqa: PLR0913, PLR0917
    database: Database,
    reader: Reader,
    loaded_release: State,
    release: Release,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    del loaded_release
    probe = Probe(monkeypatch, tmp_path / 'probe')
    _limit(monkeypatch, LONG)
    try:
        with (
            TestClient(_app(release, 1), follow_redirects=False) as running,
            ThreadPoolExecutor(1) as pool,
            probe.holding(),
        ):
            asked = pool.submit(running.get, searching('gamma'))
            assert probe.wait_began(1)
            _take_away(database, reader)
            probe.release()
            response = asked.result(timeout=40)
    finally:
        administer(f'alter database "{database.name}" allow_connections true')

    body = assert_problem(response, '/problems/store-unavailable')
    assert body['state']['version'] == FIXTURE_VERSION
    assert response.headers.get('retry-after', '').isdigit()
