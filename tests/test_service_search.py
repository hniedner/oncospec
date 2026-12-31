# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (the answers are JSON)
"""Behaviour of `GET /terminology/{t}@{v}/concepts:search` (A8, #42), through the service: the answer, the pages, the
cursor, the query, which index answers for which state, and how searches behave when they are slow, many, or the index
or the store fails under them.

The rules this route shares with the others (tag, 304, lifetime, HEAD, trace context, CORS, 405, problem types) are in
test_service_http.py and test_service_problems.py, two states in one cache also in test_service_two_states.py, and the
refusals to start in test_service_serve.py.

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

from oncospec import search
from oncospec import service
from oncospec import store
from oncospec.service import create_app
from tests.ncit_support import DEPRECATED
from tests.ncit_support import STATUS_LIST
from tests.ncit_support import association
from tests.ncit_support import build_document
from tests.ncit_support import document
from tests.ncit_support import klass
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
        *(klass(code, _named(_lump(index))) for index, code in enumerate(LUMPS)),
        *(klass(f'C{1000 + index}', parent(LUMPS[0])) for index in range(LUMP_CHILDREN)),
        *(klass(f'C{2000 + index}') for index in range(LUMP_CHILDREN)),
    ]
    return ''.join(classes)


def _build(directory: Path, body: str, version: str) -> Path:
    directory.mkdir(parents=True)
    names = association('P108', 'Preferred_Name') + association('P90', 'FULL_SYN')
    declared = STATUS_LIST + names + association('P310', 'Concept_Status')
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


def searching(text: str, version: str = FIXTURE_VERSION, **more: str) -> str:
    query = urlencode({'q': text, 'match': 'any'} | more)
    return f'/terminology/ncit@{version}/concepts:search?{query}'


def assert_conforms(response: Response) -> None:
    contract = schemathesis.openapi.from_path(CONTRACT)
    _ = contract[ROUTE]['GET'].validate_response(response)


def _codes(body: dict[str, Any]) -> list[str]:
    return [hit['code'] for hit in body['hits']]


# --- the answer ---


@pytest.mark.parametrize('version', [FIXTURE_VERSION, 'current'])
def test_a_search_answers_the_concepts_found_in_the_indexs_order_each_as_a_list_holds_it(
    client: TestClient, shared_database: Database, release: Release, version: str
) -> None:
    """Given a text that is the preferred name of one concept, a word of another's synonym and of a retired one's name,
    when it is searched, then 200 as the contract states, with A2's `state` and `license`, `q` and `match` as asked,
    the opened index's `ranking`, and by the index's order each concept as A2 summarizes it with `active`, the number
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
    assert [expected[code]['active'] for code in ('C1', 'C5')] == [True, False]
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


def _walk(client: TestClient, url: str, text: str) -> list[dict[str, Any]]:
    """Every page of the search at `url`, `next` followed, each held to the form of `next` and to the text asked."""
    pages: list[dict[str, Any]] = []
    following: str | None = url
    while following is not None and len(pages) < 5:
        body = answered(client, following)
        pages.append(body)
        assert (body['q'], body['match']) == (text, 'any')
        following = body['next']
        assert (following is None) == (body['nextCursor'] is None)
        if following is not None:
            split = urlsplit(following)
            assert (split.scheme, split.netloc, split.path) == ('', '', urlsplit(searching(text)).path)
            assert sorted(parse_qsl(split.query)) == [('cursor', body['nextCursor']), ('match', 'any'), ('q', text)]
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


# --- the query ---

SEARCH: Final = f'/terminology/ncit@{FIXTURE_VERSION}/concepts:search'
INVALID_QUERIES: Final = {
    'no parameter': '',
    'no q': 'match=any',
    'no match': 'q=lump',
    'another match': 'q=lump&match=all',
    'an empty match': 'q=lump&match=',
    'match in upper case': 'q=lump&match=ANY',
    'q twice': 'q=lump&q=lump&match=any',
    'match twice': 'q=lump&match=any&match=any',
    'cursor twice': 'q=lump&match=any&cursor={c}&cursor={c}',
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


@pytest.mark.parametrize('beside', ['{name}=x', '{name}=', '{name}=x&cursor={c}'], ids=['value', 'empty', 'cursor'])
@pytest.mark.parametrize('name', ['status', 'property', 'valueSet'])
def test_a_filter_that_is_not_built_is_named_and_never_ignored(client: TestClient, name: str, beside: str) -> None:
    cursor = cursor_of(client, searching('lump'))

    response = client.get(f'{SEARCH}?q=lump&match=any&{beside.format(name=name, c=cursor)}')

    assert name in assert_problem(response, '/problems/filter-not-built')['detail']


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
