# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of the HTTP layer around A2 (M0.2 PR C2): the validators and conditional reads (X11, D40),
the W3C trace context (X13), HEAD, and cross-origin access on the terminology routes (X14).

The body-less half of HEAD and of 304 is tested through a real uvicorn server: Starlette's `TestClient` does not drop
a HEAD body, uvicorn does. Problems are in test_service_problems.py.
"""

import hashlib
import http.client
import re
from typing import TYPE_CHECKING
from typing import Final

from fastapi.testclient import TestClient
import pytest

from oncospec import search
from oncospec.service import create_app
from tests.meaning_support import WordModel
from tests.meaning_support import make_index
from tests.service_support import REPLACEMENTS_ROUTE
from tests.service_support import assert_problem
from tests.service_support import batch_path
from tests.service_support import concept_path
from tests.service_support import serving
from tests.service_support import trace_of

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from fastapi import FastAPI
    from httpx2 import Response

    from oncospec.store import State
    from tests.store_support import Database

C: Final = concept_path('C12578')
CURRENT: Final = concept_path('C12578', 'current')
ORIGIN: Final = 'https://example.org'
TRACE_ID: Final = '4bf92f3577b34da6a3ce929d0e0e4736'
PARENT_ID: Final = '00f067aa0ba902b7'
PREFLIGHT_HEADERS: Final = 'if-none-match, traceparent, tracestate'
LISTS: Final = {
    'terminologies': '/terminology',
    'versions': '/terminology/ncit/versions',
    'channels': '/terminology/ncit/channels',
}
"""A1's routes: each rule test below runs on A2's two reads and on them (D6: one test of a rule, every route)."""
PLATFORM: Final = {'states': '/platform/states', 'limits': '/platform/limits', 'contract': '/openapi.json'}
"""P1's and P5's routes (`/openapi.json` is P5's too, issue #23): platform routes, with the same rules as the others,
cross-origin access included."""
HIERARCHY: Final = {
    'parents': f'{concept_path("C4835")}/parents',
    'children': f'{concept_path("C4835")}/children',
    'ancestors': f'{concept_path("C4835")}/ancestors',
    'descendants': f'{concept_path("C4835")}/descendants',
    'paths': f'{concept_path("C4835")}/paths',
}
"""A4's pinned reads."""
RELATIONSHIPS: Final = {'relationships': f'{concept_path("C4835")}/relationships'}
"""A5's pinned read."""
VALUE_SETS: Final = {
    'value set': '/terminology/ncit@26.09d/value-sets/C126659',
    'members': '/terminology/ncit@26.09d/value-sets/C126659/members',
}
"""A9's pinned reads, of a value set of the fixture."""
RELATIONSHIP_KINDS: Final = {'relationship kinds': '/terminology/ncit@26.09d/relationship-kinds'}
"""A6's pinned read."""
HISTORY: Final = {'history': f'{concept_path("C4835")}/history'}
"""A7's pinned read."""
TOP_CONCEPTS: Final = {'top concepts': '/terminology/ncit@26.09d/top-concepts'}
"""A17's pinned read."""
NEARBY: Final = {'nearby concepts': '/terminology/ncit@26.09d/concepts:nearby?codes=C4835'}
"""A18's pinned read."""
CLOSED_LISTS: Final = {
    'concept statuses': '/terminology/ncit@26.09d/concept-statuses',
    'semantic types': '/terminology/ncit@26.09d/semantic-types',
}
"""A16's pinned reads."""
SEARCH: Final = {'search': '/terminology/ncit@26.09d/concepts:search?q=neoplasm&match=any'}
"""A8's pinned read."""
MAPS: Final = {
    'map set': '/terminology/maps/ncit-gdc@26.09d',
    'maps': '/terminology/maps/ncit-gdc@26.09d/maps?source=C4835',
    'maps of a concept': f'{concept_path("C4835")}/maps',
}
"""A10's pinned reads: the fixture states no mapping, so each answers its empty form."""
CURRENT_CHILDREN: Final = f'{concept_path("C4835", "current")}/children'
TERMINOLOGY_ROUTES: Final = {
    'pinned': C,
    'current': CURRENT,
    **LISTS,
    **HIERARCHY,
    **RELATIONSHIPS,
    **VALUE_SETS,
    **RELATIONSHIP_KINDS,
    **HISTORY,
    **TOP_CONCEPTS,
    **NEARBY,
    **CLOSED_LISTS,
    **SEARCH,
    **MAPS,
    'current children': CURRENT_CHILDREN,
}
"""The routes under `/terminology`."""
CROSS_ORIGIN_ROUTES: Final = TERMINOLOGY_ROUTES | PLATFORM
"""The routes with cross-origin access (X14, owner 2026-12-20) and `Vary: Origin`: the terminology routes and three
exact paths, not `/platform/` as a prefix."""
MEANING: Final = {'search by meaning': '/semantic/search?q=neoplasm&types=concept&mode=hybrid&terminology=ncit@26.09d'}
"""S1's pinned read: a route without cross-origin access."""
ROUTES: Final = TERMINOLOGY_ROUTES | PLATFORM | MEANING
READS: Final = (
    ROUTES
    | {
        f'current {name}': path.replace('@26.09d/', '@current/')
        for name, path in ROUTES.items()
        if '@26.09d/' in path and name != 'pinned'
    }
    | {'current search by meaning': MEANING['search by meaning'].replace('@26.09d', '@current')}
)
"""Every route's read, and each read that names its release also as `current`."""


def searched(request: pytest.FixtureRequest, directory: Path) -> Path | None:
    """For a case that reads the search, the index of the loaded state built into `directory / 'state'`, in a folder of
    its own; None for every other case, which needs none."""
    callspec = getattr(request.node, 'callspec', None)
    if ':search' not in str(getattr(callspec, 'params', '')):
        return None
    return search.build(directory / 'state', directory / 'index').parent


def modelled(request: pytest.FixtureRequest, database: Database, directory: Path) -> WordModel | None:
    """For a case that reads the search by meaning, the model, with the index of the loaded state built into
    `directory / 'state'`; None for every other case."""
    callspec = getattr(request.node, 'callspec', None)
    if '&terminology=ncit@' not in str(getattr(callspec, 'params', '')):
        return None
    model = WordModel()
    make_index(database, directory / 'state', model)
    return model


def app_for(index: Path | None, model: WordModel | None) -> FastAPI:
    if index is None:
        return create_app(model=model)
    return create_app(search=index, search_processes=1, model=model)


@pytest.fixture
def client(request: pytest.FixtureRequest, database: Database, loaded: State, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the loaded state, for a case that reads a search with its index too."""
    del loaded
    app = app_for(searched(request, tmp_path), modelled(request, database, tmp_path))
    with TestClient(app, follow_redirects=False) as running:
        yield running


def words(response: Response, name: str) -> set[str]:
    """The comma-separated tokens of a response header, lower-cased."""
    return {token.strip().lower() for token in response.headers.get(name, '').split(',') if token.strip()}


def read(client: TestClient, path: str = C, **headers: str) -> Response:
    """A GET that must be answered 200 with a strong `ETag`; the answer."""
    response = client.get(path, headers=headers)
    assert response.status_code == 200
    assert re.fullmatch(r'"[0-9a-f]{64}"', response.headers.get('etag', ''))
    return response


def traced(trace: str = TRACE_ID, parent: str = PARENT_ID, flags: str = '01', version: str = '00') -> str:
    return f'{version}-{trace}-{parent}-{flags}'


def preflight(client: TestClient, method: str = 'GET', headers: str = PREFLIGHT_HEADERS, path: str = C) -> Response:
    return client.options(
        path,
        headers={
            'Origin': ORIGIN,
            'Access-Control-Request-Method': method,
            'Access-Control-Request-Headers': headers,
        },
    )


# R1: the entity tag


@pytest.mark.parametrize('view', ['summary', 'full'])
def test_every_answer_carries_the_strong_tag_of_its_body_and_no_last_modified(client: TestClient, view: str) -> None:
    """Given a concept, when it is read in either view, then `ETag` is the quoted hex SHA-256 of the body bytes, and
    there is no `Last-Modified`."""
    response = read(client, C + f'?view={view}')

    assert response.headers['etag'] == f'"{hashlib.sha256(response.content).hexdigest()}"'
    assert 'last-modified' not in response.headers


def test_the_tag_is_the_same_from_a_restarted_service_and_for_the_pinned_read_of_current(
    client: TestClient, loaded: State
) -> None:
    """Given one answer's tag, when the service is started anew and the same concept is read, and when `current` is
    read, then the tag is the same each time."""
    del loaded
    tag = read(client).headers['etag']

    with TestClient(create_app(), follow_redirects=False) as restarted:
        assert read(restarted).headers['etag'] == tag
    assert read(client, CURRENT).headers['etag'] == tag


def test_the_two_views_have_different_tags(client: TestClient) -> None:
    """Given a concept, when it is read in the summary and in the full view, then the tags differ."""
    assert read(client, C + '?view=summary').headers['etag'] != read(client, C + '?view=full').headers['etag']


# R2: conditional reads


@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
def test_a_read_with_the_answers_tag_is_not_modified_with_the_headers_of_the_answer(
    client: TestClient, path: str
) -> None:
    """Given an answer and its tag, when the same read is repeated with `If-None-Match` set to the tag, then 304 with
    an empty body and `ETag`, `Cache-Control`, `Vary: Origin`, `traceparent` and, for `current`, `Content-Location`
    as the 200 carried them (`Vary: Origin` on every route here)."""
    answer = read(client, path)

    response = client.get(path, headers={'If-None-Match': answer.headers['etag']})

    assert response.status_code == 304
    assert response.content == b''
    assert response.headers['etag'] == answer.headers['etag']
    assert response.headers['cache-control'] == answer.headers['cache-control']
    assert ('origin' in words(response, 'vary')) == (path in CROSS_ORIGIN_ROUTES.values())
    assert response.headers.get('content-location') == answer.headers.get('content-location')
    _ = trace_of(response)


@pytest.mark.parametrize(
    'condition',
    ['*', '"a", {tag}', 'W/{tag}'],
    ids=['any', 'a list holding the tag', 'the weak form'],
)
def test_a_condition_that_names_the_tag_in_any_form_is_not_modified(client: TestClient, condition: str) -> None:
    """Given an answer's tag, when `If-None-Match` is `*`, a list holding the tag among others, or its weak form, then
    304."""
    tag = read(client).headers['etag']

    response = client.get(C, headers={'If-None-Match': condition.format(tag=tag)})

    assert response.status_code == 304


@pytest.mark.parametrize(
    'condition',
    [f'"{"0" * 64}"', 'garbage', '"unterminated', ''],
    ids=['another tag', 'no entity tag', 'an unterminated tag', 'an empty value'],
)
def test_a_condition_that_matches_nothing_is_answered_in_full(client: TestClient, condition: str) -> None:
    """Given an answer, when `If-None-Match` is another tag, a value that does not parse or an empty one, then 200
    with the same body and tag: a bad condition is no error."""
    answer = read(client)

    response = client.get(C, headers={'If-None-Match': condition})

    assert response.status_code == 200
    assert response.content == answer.content
    assert response.headers['etag'] == answer.headers['etag']


@pytest.mark.parametrize(
    'condition',
    ['xyz{tag}', '"zzz" {tag}', '"a b", {tag}junk'],
    ids=['text before the tag', 'two tags without a comma', 'an element that is no tag'],
)
def test_a_value_that_does_not_parse_matches_nothing_even_when_it_holds_the_tag(
    client: TestClient, condition: str
) -> None:
    """Given an answer's tag, when `If-None-Match` is a value that is no list of entity tags (RFC 9110, 5.6.1 and
    8.8.3) but holds the tag's text, then 200: a value that does not parse matches nothing, as the contract says."""
    tag = read(client).headers['etag']

    response = client.get(C, headers={'If-None-Match': condition.format(tag=tag)})

    assert response.status_code == 200


def test_a_condition_over_several_field_lines_is_one_list(client: TestClient) -> None:
    """Given an answer's tag, when `If-None-Match` comes as two field lines, another tag and then the tag, then 304:
    the lines are one list (RFC 9110, 5.3)."""
    tag = read(client).headers['etag']

    response = client.get(C, headers=[('If-None-Match', '"a"'), ('If-None-Match', tag)])

    assert response.status_code == 304


def test_a_condition_on_a_read_that_is_a_problem_is_that_problem(client: TestClient) -> None:
    """Given a concept the state does not hold, when it is read with `If-None-Match: *`, then it is the
    `unknown-concept` problem, not 304."""
    response = client.get(concept_path('C999999999'), headers={'If-None-Match': '*'})

    _ = assert_problem(response, '/problems/unknown-concept')
    assert 'etag' not in response.headers


def test_a_modified_since_condition_alone_is_ignored(client: TestClient) -> None:
    """Given a concept, when it is read with only `If-Modified-Since` (the answer has no `Last-Modified`), then 200
    with its tag."""
    response = client.get(C, headers={'If-Modified-Since': 'Sun, 06 Nov 2094 08:49:37 GMT'})

    assert response.status_code == 200
    assert response.headers.get('etag')


# R3: no answer is used without asking


@pytest.mark.parametrize('path', READS.values(), ids=READS.keys())
def test_every_read_is_to_be_asked_again_before_it_is_used(client: TestClient, path: str) -> None:
    """Given a read, naming its release or `current`, when it is answered by GET and by HEAD, in full and, with its
    tag, 304, then each says `Cache-Control: no-cache`: another build or another activation can change the answer at
    the same address, so a stored one is used only once its tag was checked (#181)."""
    tag = read(client, path).headers['etag']

    answers = [
        client.request(method, path, headers=headers)
        for headers in ({}, {'If-None-Match': tag})
        for method in ('GET', 'HEAD')
    ]

    assert [(answer.status_code, answer.headers.get('cache-control')) for answer in answers] == [
        (200, 'no-cache'),
        (200, 'no-cache'),
        (304, 'no-cache'),
        (304, 'no-cache'),
    ]


# R4: trace context


@pytest.mark.parametrize(
    ('method', 'path', 'headers', 'status'),
    [
        ('GET', C, {}, 200),
        ('GET', C, {'If-None-Match': '*'}, 304),
        ('HEAD', C, {}, 200),
    ],
    ids=['a 200', 'a 304', 'a HEAD'],
)
def test_every_answer_carries_a_traceparent(
    client: TestClient, method: str, path: str, headers: dict[str, str], status: int
) -> None:
    """Given no incoming `traceparent`, when a read is answered 200, 304 or as a HEAD, then
    the response carries a version `00` `traceparent` of lower-case hex."""
    response = client.request(method, path, headers=headers)

    assert response.status_code == status
    _ = trace_of(response)


@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
def test_a_valid_incoming_trace_keeps_its_trace_id_and_flags_with_a_span_of_its_own(
    client: TestClient, path: str
) -> None:
    """Given a valid `traceparent` with flags `01`, when a concept is read, then the response has the same trace-id
    and flags and a span-id that is not the caller's parent-id."""
    response = client.get(path, headers={'traceparent': traced()})
    trace = trace_of(response)

    assert response.status_code == 200
    assert trace['trace'] == TRACE_ID
    assert trace['flags'] == '01'
    assert trace['span'] != PARENT_ID


@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
def test_a_request_without_a_trace_starts_a_new_one_each_time(client: TestClient, path: str) -> None:
    """Given no `traceparent`, when two requests are made, then their trace-ids differ."""
    answers = client.get(path), client.get(path)
    first, second = trace_of(answers[0]), trace_of(answers[1])

    assert [answer.status_code for answer in answers] == [200, 200]
    assert first['trace'] != second['trace']
    assert set(first['trace']) != {'0'}
    assert (first['flags'], second['flags']) == ('00', '00')


def test_every_request_has_a_span_of_its_own(client: TestClient) -> None:
    """Given two requests with the same `traceparent`, when both are answered, then they keep the trace-id and their
    span-ids differ."""
    first, second = (trace_of(client.get(C, headers={'traceparent': traced()})) for _ in range(2))

    assert first['trace'] == second['trace'] == TRACE_ID
    assert first['span'] != second['span']


@pytest.mark.parametrize(('sent', 'kept'), [('01', '01'), ('ff', '01'), ('02', '00')])
def test_only_the_sampled_flag_is_kept(client: TestClient, sent: str, kept: str) -> None:
    """Given a valid `traceparent` with these flags, when a concept is read, then the response's flags are the
    sampled bit alone: Trace Context (3.2.2.5.2) has vendors set the other flags, undefined in version `00`, to
    zero."""
    assert trace_of(client.get(C, headers={'traceparent': traced(flags=sent)}))['flags'] == kept


INVALID_TRACES: Final = {
    'upper-case hex in the trace-id': [traced(trace=TRACE_ID.upper())],
    'upper-case hex in the parent-id': [traced(parent=PARENT_ID.upper().replace('00', 'AB'))],
    'a higher version with more after the flags than a field': [traced(version='01') + 'x'],
    'an all-zero trace-id': [traced(trace='0' * 32)],
    'an all-zero parent-id': [traced(parent='0' * 16)],
    'version ff': [traced(version='ff')],
    'version 00 with a further field': [traced() + '-extra'],
    'a trace-id too short': [traced(trace=TRACE_ID[:-1])],
    'two traceparent headers': [traced(), traced(trace='a' * 32)],
    'an empty value': [''],
}


@pytest.mark.parametrize('values', INVALID_TRACES.values(), ids=INVALID_TRACES.keys())
def test_an_invalid_or_repeated_trace_starts_a_new_one_and_the_request_is_answered(
    client: TestClient, values: list[str]
) -> None:
    """Given a `traceparent` that is invalid or repeated, when a concept is read, then 200 and the response's trace-id
    is none of the trace-ids sent, as sent or lower-cased."""
    sent = {value.split('-')[1].lower() for value in values if len(value.split('-')) > 1}

    response = client.get(C, headers=[('traceparent', value) for value in values])

    assert response.status_code == 200
    trace = trace_of(response)
    assert trace['trace'] not in sent
    assert set(trace['trace']) != {'0'}
    assert trace['flags'] == '00'


def test_a_higher_version_with_further_fields_keeps_its_trace_id_and_is_answered_as_version_00(
    client: TestClient,
) -> None:
    """Given a version `01` `traceparent` with a further field, when a concept is read, then the trace-id is kept and
    the response is version `00`."""
    response = client.get(C, headers={'traceparent': traced(version='01') + '-whatever'})

    assert response.status_code == 200
    assert trace_of(response)['trace'] == TRACE_ID


def test_a_tracestate_is_never_returned(client: TestClient) -> None:
    """Given a request with a valid `traceparent` and a `tracestate`, when it is answered, then the response has a
    `traceparent` and no `tracestate`."""
    response = client.get(C, headers={'traceparent': traced(), 'tracestate': 'vendor=value'})

    _ = trace_of(response)
    assert 'tracestate' not in response.headers


# R5: HEAD


@pytest.mark.parametrize('path', ROUTES.values(), ids=ROUTES.keys())
def test_a_head_has_the_status_and_headers_of_the_get(client: TestClient, path: str) -> None:
    """Given a concept, when it is requested by HEAD, then it has the GET's status, `ETag`, `Cache-Control`,
    `Content-Type` and, for `current`, `Content-Location`."""
    answer = read(client, path)

    response = client.head(path)

    assert response.status_code == 200
    for name in ('etag', 'cache-control', 'content-type', 'content-location'):
        assert response.headers.get(name) == answer.headers.get(name)


def test_a_head_with_the_tag_is_not_modified(client: TestClient) -> None:
    """Given an answer's tag, when the concept is requested by HEAD with it in `If-None-Match`, then 304."""
    tag = read(client).headers['etag']

    assert client.head(C, headers={'If-None-Match': tag}).status_code == 304


def test_a_head_of_an_unknown_concept_is_the_problems_status_and_headers(client: TestClient) -> None:
    """Given a concept the state does not hold, when it is requested by HEAD, then 404, `application/problem+json`
    and `Cache-Control: no-store`."""
    response = client.head(concept_path('C999999999'))

    assert response.status_code == 404
    assert response.headers['content-type'].split(';')[0] == 'application/problem+json'
    assert response.headers['cache-control'] == 'no-store'


REFUSED_HEADS: Final = {
    'terminologies with a parameter': '/terminology?color=blue',
    'versions of a name outside the pattern': '/terminology/NCIT/versions',
    'channels with an empty value': '/terminology/ncit/channels?color=',
    'parents with maxDepth': f'{HIERARCHY["parents"]}?maxDepth=1',
    'children with a parameter': f'{HIERARCHY["children"]}?color=blue',
    'ancestors with an empty cursor': f'{HIERARCHY["ancestors"]}?cursor=',
    'descendants with maxDepth 0': f'{HIERARCHY["descendants"]}?maxDepth=0',
    'relationship kinds with a parameter': f'{RELATIONSHIP_KINDS["relationship kinds"]}?color=blue',
    'history with a parameter': f'{HISTORY["history"]}?color=blue',
    'top concepts with a parameter': f'{TOP_CONCEPTS["top concepts"]}?color=blue',
    **{f'{name} with a parameter': f'{path}?color=blue' for name, path in CLOSED_LISTS.items()},
    'nearby concepts with a parameter': f'{NEARBY["nearby concepts"]}&color=blue',
    'search without a text': '/terminology/ncit@26.09d/concepts:search?match=any',
    'search by meaning without a text': '/semantic/search?types=concept&mode=hybrid',
}
"""A request A1, one of A4's four lists, A6, A7, A8, A16, A17, A18 or S1 refuses."""


@pytest.fixture
def port(request: pytest.FixtureRequest, database: Database, loaded: State, tmp_path: Path) -> Iterator[int]:
    """The service in a real uvicorn server on a free port of 127.0.0.1 for the length of the test."""
    del loaded
    with serving(app_for(searched(request, tmp_path), modelled(request, database, tmp_path))) as port:
        yield port


def wire(port: int, method: str, path: str, **headers: str) -> tuple[int, http.client.HTTPMessage, bytes]:
    """Status, headers and body bytes of one request to the server on `port`, as it went over the wire."""
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=15)
    try:
        connection.request(method, path, headers={name.replace('_', '-'): value for name, value in headers.items()})
        response = connection.getresponse()
        return response.status, response.msg, response.read()
    finally:
        connection.close()


def test_a_head_over_the_wire_has_no_body_and_the_length_of_the_gets(port: int) -> None:
    """Given a real server, when a concept is requested by GET and by HEAD, then the HEAD's body is empty and its
    `Content-Length` is the length of the GET's body."""
    _, _, body = wire(port, 'GET', C)

    status, headers, head_body = wire(port, 'HEAD', C)

    assert status == 200
    assert head_body == b''
    assert body
    assert int(headers['Content-Length']) == len(body)


@pytest.mark.parametrize('path', REFUSED_HEADS.values(), ids=REFUSED_HEADS.keys())
def test_a_head_of_a_refused_request_has_the_status_and_headers_of_the_get_and_no_body(port: int, path: str) -> None:
    """Given a real server, when a request A1 or A4 refuses is sent by HEAD, then it has the GET's 400,
    `Content-Type`, `Cache-Control` and `Content-Length`, and an empty body."""
    status, headers, body = wire(port, 'GET', path)
    assert status == 400

    head_status, head_headers, head_body = wire(port, 'HEAD', path)

    assert head_status == status
    for name in ('content-type', 'cache-control', 'content-length'):
        assert head_headers[name] == headers[name]
    assert head_body == b''
    assert body


def test_a_not_modified_over_the_wire_has_no_body(port: int) -> None:
    """Given a real server and an answer's tag, when the concept is read with it in `If-None-Match`, then 304 with an
    empty body."""
    _, headers, _ = wire(port, 'GET', C)
    tag = headers['ETag']
    assert tag

    status, _, body = wire(port, 'GET', C, If_None_Match=tag)

    assert status == 304
    assert body == b''


# R6: cross-origin access on the terminology routes


@pytest.mark.parametrize('path', CROSS_ORIGIN_ROUTES.values(), ids=CROSS_ORIGIN_ROUTES.keys())
def test_a_cross_origin_read_is_open_to_any_origin_and_exposes_the_headers_a_client_needs(
    client: TestClient, path: str
) -> None:
    """Given a read with an `Origin`, when it is answered 200, then `Access-Control-Allow-Origin: *`, the exposed
    headers are exactly `ETag`, `Content-Location` and `traceparent`, `Vary` names `Origin`, and credentials are not
    allowed."""
    response = client.get(path, headers={'Origin': ORIGIN})

    assert response.status_code == 200
    assert response.headers.get('access-control-allow-origin') == '*'
    assert words(response, 'access-control-expose-headers') == {'etag', 'content-location', 'traceparent'}
    assert 'origin' in words(response, 'vary')
    assert 'access-control-allow-credentials' not in response.headers


def test_a_read_without_an_origin_has_no_cors_grant_but_still_varies_on_it(client: TestClient) -> None:
    """Given a read without `Origin`, when it is answered, then no `Access-Control-Allow-Origin`, and `Vary: Origin`."""
    response = client.get(C)

    assert response.status_code == 200
    assert 'access-control-allow-origin' not in response.headers
    assert 'origin' in words(response, 'vary')


@pytest.mark.parametrize(
    ('path', 'status'),
    [(concept_path('C999999999'), 404), (concept_path('X1'), 400), ('/terminology/nope/versions', 404)],
    ids=['unknown concept', 'invalid', 'unknown terminology'],
)
def test_a_problem_under_the_terminology_routes_is_open_to_any_origin(
    client: TestClient, path: str, status: int
) -> None:
    """Given a read with an `Origin` that is a problem, when it is answered, then it carries
    `Access-Control-Allow-Origin: *`."""
    response = client.get(path, headers={'Origin': ORIGIN})

    assert response.status_code == status
    assert response.headers.get('access-control-allow-origin') == '*'


@pytest.mark.parametrize('path', CROSS_ORIGIN_ROUTES.values(), ids=CROSS_ORIGIN_ROUTES.keys())
def test_a_valid_preflight_publishes_the_methods_headers_and_lifetime(client: TestClient, path: str) -> None:
    """Given a preflight for GET asking for `If-None-Match`, `traceparent` and `tracestate`, when it is answered, then
    200, any origin, methods GET and HEAD only, in one field line those headers and the safelisted ones the service
    grants (not `Content-Type`), `Access-Control-Max-Age: 600`, and a `traceparent`."""
    response = preflight(client, path=path)

    assert response.status_code == 200
    assert response.headers.get('access-control-allow-origin') == '*'
    assert words(response, 'access-control-allow-methods') == {'get', 'head'}
    assert len(response.headers.get_list('access-control-allow-headers')) == 1
    assert words(response, 'access-control-allow-headers') == {
        'accept',
        'accept-language',
        'content-language',
        'if-none-match',
        'traceparent',
        'tracestate',
    }
    assert response.headers.get('access-control-max-age') == '600'
    _ = trace_of(response)


def test_a_preflight_for_head_is_granted_and_its_read_is_open_to_any_origin(client: TestClient) -> None:
    """Given a preflight for HEAD asking for `If-None-Match` and `traceparent` (what a browser sends before such a
    HEAD), when it is answered, then 200 granting HEAD; and the HEAD itself, with an `Origin`, is 200 with
    `Access-Control-Allow-Origin: *`."""
    granted = preflight(client, 'HEAD', 'if-none-match, traceparent')
    response = client.head(C, headers={'Origin': ORIGIN, 'traceparent': traced()})

    assert granted.status_code == 200
    assert 'head' in words(granted, 'access-control-allow-methods')
    assert response.status_code == 200
    assert response.headers.get('access-control-allow-origin') == '*'


@pytest.mark.parametrize(
    ('method', 'headers'),
    [('POST', PREFLIGHT_HEADERS), ('GET', 'x-other')],
    ids=['a method not offered', 'a header not allowed'],
)
@pytest.mark.parametrize('path', CROSS_ORIGIN_ROUTES.values(), ids=CROSS_ORIGIN_ROUTES.keys())
def test_a_refused_preflight_is_an_invalid_request(client: TestClient, method: str, headers: str, path: str) -> None:
    """Given a preflight for a method or a header the service does not allow, when it is answered, then it is the
    `invalid-request` problem, and like every answer on these routes it varies on `Origin`."""
    response = preflight(client, method, headers, path)

    _ = assert_problem(response, '/problems/invalid-request')
    assert 'origin' in words(response, 'vary')


@pytest.mark.parametrize(
    'path',
    [batch_path('26.09d'), batch_path('current'), batch_path(route=REPLACEMENTS_ROUTE)],
    ids=['26.09d', 'current', 'replacements'],
)
def test_a_preflight_for_the_batch_reads_post_of_json_is_granted_without_credentials(
    client: TestClient, path: str
) -> None:
    """Given the preflight a browser sends before it POSTs a batch as `application/json` with a `traceparent`, when
    it is answered, then 200, any origin, POST among the methods, `Content-Type` and `traceparent` among the headers,
    the lifetime of the other routes, and no credentials. (That the GET routes still refuse POST is
    `test_a_refused_preflight_is_an_invalid_request`.)"""
    response = preflight(client, 'POST', 'content-type, traceparent', path)

    assert response.status_code == 200, response.text
    assert response.headers.get('access-control-allow-origin') == '*'
    assert 'post' in words(response, 'access-control-allow-methods')
    assert {'content-type', 'traceparent'} <= words(response, 'access-control-allow-headers')
    assert response.headers.get('access-control-max-age') == '600'
    assert 'access-control-allow-credentials' not in response.headers
    assert 'origin' in words(response, 'vary')


@pytest.mark.parametrize(
    ('method', 'path'),
    [('GET', batch_path()), ('HEAD', batch_path()), ('GET', batch_path(route=REPLACEMENTS_ROUTE))],
    ids=['GET', 'HEAD', 'GET, replacements'],
)
def test_a_preflight_for_a_read_of_the_batch_route_is_refused(client: TestClient, method: str, path: str) -> None:
    """Given a preflight for GET or HEAD of the batch route, which offers POST alone, then the `invalid-request`
    problem, varying on `Origin`."""
    response = preflight(client, method, 'traceparent', path)

    _ = assert_problem(response, '/problems/invalid-request')
    assert 'origin' in words(response, 'vary')


@pytest.mark.parametrize(
    ('content_type', 'status', 'path'),
    [
        ('application/json', 200, batch_path()),
        ('text/plain', 415, batch_path()),
        ('application/json', 200, batch_path(route=REPLACEMENTS_ROUTE)),
    ],
    ids=['answered', 'refused', 'answered, replacements'],
)
def test_a_cross_origin_batch_read_is_open_to_any_origin(
    client: TestClient, content_type: str, status: int, path: str
) -> None:
    """Given a batch sent with an `Origin`, when it is answered or refused, then `Access-Control-Allow-Origin: *`,
    `traceparent` among the exposed headers, `Vary: Origin` and no credentials, so a page can read either."""
    response = client.post(
        path, content=b'{"codes": ["C12578"]}', headers={'Origin': ORIGIN, 'Content-Type': content_type}
    )

    assert response.status_code == status, response.text
    assert response.headers.get('access-control-allow-origin') == '*'
    assert 'traceparent' in words(response, 'access-control-expose-headers')
    assert 'origin' in words(response, 'vary')
    assert 'access-control-allow-credentials' not in response.headers


def test_an_options_without_preflight_headers_is_not_allowed(client: TestClient) -> None:
    """Given the concept route, when it is requested by OPTIONS without `Origin` and the request headers of a
    preflight, then 405 `method-not-allowed`."""
    _ = assert_problem(client.options(C), '/problems/method-not-allowed')


@pytest.mark.parametrize(
    ('path', 'status'),
    [
        ('/platform/other', 404),
        ('/platformX', 404),
        ('/', 404),
        ('/terminologyX', 404),
        ('/semantic/search?q=a&types=concept&mode=hybrid', 404),
    ],
    ids=[
        'an unknown route below the platform routes',
        'a route that only begins like them',
        'a route outside',
        'a route that only begins like the terminology routes',
        'the search by meaning, not built here',
    ],
)
def test_a_path_outside_the_cross_origin_routes_has_no_cors_and_no_vary_on_origin(
    client: TestClient, path: str, status: int
) -> None:
    """Given a request with an `Origin` to an unknown route that is not one of the cross-origin routes (the policy is
    for their exact paths, not for `/platform/` as a whole), when it is answered, then no `Access-Control-Allow-Origin`
    and no `Vary: Origin`. (It still answers, with a `traceparent`.)"""
    response = client.get(path, headers={'Origin': ORIGIN})

    assert response.status_code == status
    _ = trace_of(response)
    assert 'access-control-allow-origin' not in response.headers
    assert 'origin' not in words(response, 'vary')


def test_a_preflight_for_the_search_by_meaning_is_not_allowed_and_grants_nothing(client: TestClient) -> None:
    """Given a browser's preflight for a GET of the search by meaning, which grants no cross-origin access, when it
    is answered, then 405 `method-not-allowed` with no `Access-Control-Allow-Origin` and no `Vary: Origin`."""
    response = preflight(client, path='/semantic/search')

    _ = assert_problem(response, '/problems/method-not-allowed')
    assert 'access-control-allow-origin' not in response.headers
    assert 'origin' not in words(response, 'vary')


def test_a_preflight_for_an_unknown_platform_route_grants_nothing(client: TestClient) -> None:
    """Given a browser's preflight for a GET of `/platform/other`, which is not a cross-origin route, when it is
    answered, then 404 `unknown-route` with no `Access-Control-Allow-Origin` and no `Vary: Origin`."""
    response = preflight(client, path='/platform/other')

    _ = assert_problem(response, '/problems/unknown-route')
    assert 'access-control-allow-origin' not in response.headers
    assert 'origin' not in words(response, 'vary')


@pytest.mark.parametrize(
    'path',
    [
        '/terminology/ncit/nothing',
        f'{concept_path("C4835")}/siblings',
        f'{concept_path("C4835")}/parents/',
        '/terminology/',
    ],
    ids=['below a terminology', 'below a concept', 'a trailing slash', 'the root with a slash'],
)
def test_a_preflight_for_a_path_that_is_no_route_is_an_unknown_route(client: TestClient, path: str) -> None:
    """Given a browser's preflight for a path under the terminology routes that is no route, when it is answered, then
    404 `unknown-route`, as the read it asks about is."""
    assert client.get(path).status_code == 404

    _ = assert_problem(preflight(client, path=path), '/problems/unknown-route')


@pytest.mark.parametrize('path', CROSS_ORIGIN_ROUTES.values(), ids=CROSS_ORIGIN_ROUTES.keys())
def test_a_preflight_asking_to_send_a_content_type_is_refused(client: TestClient, path: str) -> None:
    """Given a preflight for a GET asking for `Content-Type`, which the contract does not name, when it is answered,
    then the `invalid-request` problem."""
    _ = assert_problem(preflight(client, headers='content-type', path=path), '/problems/invalid-request')


@pytest.mark.parametrize('header', ['accept', 'accept-language', 'content-language'])
def test_a_preflight_naming_a_safelisted_header_is_still_granted(client: TestClient, header: str) -> None:
    """Given a preflight that names a safelisted request header the service reads no body by, then 200."""
    assert preflight(client, headers=f'{header}, if-none-match').status_code == 200


@pytest.mark.parametrize(
    ('method', 'headers'),
    [('POST', PREFLIGHT_HEADERS), ('GET', 'x-other')],
    ids=['a method not offered', 'a header not allowed'],
)
def test_a_refused_preflights_detail_is_the_services_own_words(client: TestClient, method: str, headers: str) -> None:
    """Given a refused preflight, then the problem's detail speaks of the preflight and repeats none of the web
    framework's text."""
    detail = assert_problem(preflight(client, method, headers), '/problems/invalid-request')['detail']

    assert 'preflight' in detail
    assert 'disallowed cors' not in detail.lower(), detail
