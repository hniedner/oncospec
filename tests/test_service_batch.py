# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of `POST /terminology/{t}@{v}/concepts:batchGet` (A3), through the service over the loaded fixture state:
one result for every key sent, at its position, and every refusal a problem, never a 500 and never a cut. The bounds
are read from the contract. Cross-origin access is in test_service_http.py, the published limits in
test_service_platform.py.

`POST concepts:replacements` (A7, #48) reads its body by the same rules: the cases here that name it show each rule
once on that route. Its own behaviour is in test_service_replacements.py.

Expected outcomes are read from the fixture file (26.09d), as in test_service_concept.py: C12578, C3263 and C13111
(retired) are concepts of it, C12508 is only named as a parent, C999999999 is nowhere. A found concept is compared
with what A2's GET answers for the same code, which test_service_concept.py holds to the file.
"""

import asyncio
import http.client
import json
import re
import socket
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

from fastapi.testclient import TestClient
import httpx2
import pytest
import schemathesis

from oncospec import service
from oncospec.service import create_app
from tests.service_support import BATCH_ROUTE
from tests.service_support import CONTRACT
from tests.service_support import REPLACEMENTS_ROUTE
from tests.service_support import assert_problem
from tests.service_support import batch_bounds
from tests.service_support import batch_path
from tests.service_support import concept_path
from tests.service_support import serving
from tests.service_support import sql
from tests.service_support import stored_documents
from tests.service_support import trace_of
from tests.test_service_problems import BACKSTOP
from tests.test_service_problems import lock_waiters
from tests.test_service_problems import locked_concepts

if TYPE_CHECKING:
    from collections.abc import Iterator

    from starlette.types import Message
    from starlette.types import Scope

    from oncospec.store import State
    from tests.service_support import Reader
    from tests.store_support import Database

BOUNDS: Final = batch_bounds()
BATCH: Final = batch_path()
REPLACEMENTS: Final = batch_path(route=REPLACEMENTS_ROUTE)
BOTH: Final = pytest.mark.parametrize('path', [BATCH, REPLACEMENTS], ids=['batchGet', 'replacements'])
JSON: Final = 'application/json'
FOUND: Final = 'C12578'
MISSING: Final = 'C999999999'
SENTINEL: Final = 'Zq7Sentinel'
"""Text a refused key holds, so that any echo of the key shows in the answer."""
POSITION: Final = 17
"""Where the refused key stands, counted from 0 as the service's other `invalid-request` details count (`body codes
17`)."""
PIECE: Final = 4096
"""The size of the pieces a body is streamed in."""


def send(client: TestClient, content: bytes, content_type: str | None = JSON, path: str = BATCH) -> httpx2.Response:
    return client.post(path, content=content, headers={} if content_type is None else {'Content-Type': content_type})


def post(client: TestClient, codes: list[str], path: str = BATCH) -> httpx2.Response:
    """POST `{"codes": codes}`, every character outside ASCII as a JSON escape, so a lone surrogate can be sent."""
    return send(client, json.dumps({'codes': codes}).encode('ascii'), path=path)


def results(response: httpx2.Response) -> list[dict[str, Any]]:
    assert response.status_code == 200, response.text
    return response.json()['results']


def outcomes(response: httpx2.Response) -> list[tuple[str, str]]:
    return [(result['key'], result['outcome']) for result in results(response)]


def a2(client: TestClient, code: str, view: str = 'summary') -> dict[str, Any]:
    """A2's answer for the code."""
    response = client.get(concept_path(code), params={'view': view})
    assert response.status_code == 200
    return response.json()


def test_every_key_has_one_result_at_its_position(client: TestClient) -> None:
    """Given keys in no sorted order, held, not held and not of code form, two of them alike but for case, when they
    are read at once, then `results` has one entry per key sent, at the key's position: nothing is sorted, merged or
    left out."""
    keys = ['C3263', MISSING, 'not a code', FOUND, 'C13111', 'c12578', 'C12508']

    assert outcomes(post(client, keys)) == [
        ('C3263', 'found'),
        (MISSING, 'not-found'),
        ('not a code', 'malformed'),
        (FOUND, 'found'),
        ('C13111', 'found'),
        ('c12578', 'malformed'),
        ('C12508', 'not-found'),
    ]


@pytest.mark.parametrize(
    ('keys', 'positions'),
    [
        ([FOUND, FOUND], {0, 1}),
        (['C3263', MISSING, 'x', MISSING, 'x'], {1, 3}),
        (['x', 'y', 'y', 'x'], {1, 2}),
        (['', 'C3263', ''], {0, 2}),
        ([*(f'C{900_000_000 + number}' for number in range(BOUNDS.items - 1)), 'C900000000'], {0, BOUNDS.items - 1}),
    ],
    ids=[
        'a found code twice',
        'a missing code twice, a malformed key twice after it',
        'the first repeat by its later position',
        'the empty key twice',
        'the first key again at the bound',
    ],
)
def test_a_key_sent_again_refuses_the_batch_naming_the_positions_of_the_first_repeat(
    client: TestClient, keys: list[str], positions: set[int]
) -> None:
    """Given a batch in which a key is sent again, the same text, then 400 `invalid-request` whose detail names the
    positions, counted from 0, of the first key that repeats an earlier one and of the key it repeats, and no other
    number: nothing is answered twice, so a batch's answer is bounded by its distinct keys."""
    body = assert_problem(post(client, keys), '/problems/invalid-request')

    assert {int(number) for number in re.findall(r'\d+', body.get('detail', ''))} == positions, body


def test_each_result_holds_exactly_the_members_of_its_outcome(client: TestClient) -> None:
    """Given one key of each outcome, when they are read, then a `found` result is exactly `key`, `outcome` and
    `concept`, the others exactly `key` and `outcome`."""
    found, missing, malformed = results(post(client, [FOUND, MISSING, 'x']))

    assert set(found) == {'key', 'outcome', 'concept'}
    assert missing == {'key': MISSING, 'outcome': 'not-found'}
    assert malformed == {'key': 'x', 'outcome': 'malformed'}


@pytest.mark.parametrize('view', ['summary', 'full', None], ids=['summary', 'full', 'default'])
def test_a_found_concept_is_what_a2_answers_for_that_code_in_the_asked_view(
    client: TestClient, database: Database, loaded: State, view: str | None
) -> None:
    """Given every concept of the fixture state, when they are read in one batch in a view, `summary` when none is
    asked for, then each is `found` with the `concept` A2's GET answers for that code in that view."""
    codes = sorted(stored_documents(database, loaded), reverse=True)
    assert 1 < len(codes) <= BOUNDS.items

    found = results(post(client, codes, BATCH if view is None else f'{BATCH}?view={view}'))

    assert [result['key'] for result in found] == codes
    for result in found:
        assert result['outcome'] == 'found'
        assert result['concept'] == a2(client, result['key'], view or 'summary')['concept'], result['key']


def test_a_retired_concept_is_found_with_its_status_and_deprecation(client: TestClient) -> None:
    """Given C13111, retired and deprecated in the release, when it is read in a batch, then it is `found`, with the
    status and `deprecated` the release states."""
    [result] = results(post(client, ['C13111']))

    assert result == {
        'key': 'C13111',
        'outcome': 'found',
        'concept': {
            'code': 'C13111',
            'name': 'Retired Anatomy Concepts',
            'status': ['Retired_Concept'],
            'deprecated': True,
            'semanticTypes': ['Conceptual Entity'],
            'stage': 'retired',
        },
    }


@pytest.mark.parametrize(
    'key',
    [
        '',
        'C0123',
        'c12578',
        ' C12578',
        'C12578 ',
        'X1',
        'C',
        'ncit:C12578',
        'Epithelial Cell',
        "C1'); drop table concepts; --",
        'C\u0661',
        'caf\u00e9 \u6f22 \U0001f600 \\ "',
        'C1111111111',
        'C99999999999999999999',
    ],
    ids=[
        'empty',
        'leading zero',
        'lower case',
        'leading space',
        'trailing space',
        'another letter',
        'the letter alone',
        'prefixed',
        'a name',
        'SQL',
        'a digit that is not ASCII',
        'letters outside ASCII, a backslash and a quote',
        "one character past the code's length",
        'a code number past every integer',
    ],
)
def test_printable_text_of_another_form_is_malformed_and_echoed_as_sent_beside_a_key_that_is_answered(
    client: TestClient, key: str
) -> None:
    """Given a key of printable text that is not a code of A2's form (its pattern and its length), when it is sent
    with a held code, then 200: the key is `malformed` with `key` exactly as sent, and the code is still `found`."""
    assert outcomes(post(client, [key, FOUND])) == [(key, 'malformed'), (FOUND, 'found')]


@pytest.mark.parametrize(
    ('encoding', 'mark'),
    [('utf-16', b''), ('utf-16-le', b''), ('utf-32', b''), ('utf-8', b'\xef\xbb\xbf')],
    ids=['UTF-16 with its mark', 'UTF-16-LE without one', 'UTF-32', 'UTF-8 with a mark'],
)
def test_a_body_in_another_encoding_or_with_a_byte_order_mark_is_an_invalid_request(
    client: TestClient, encoding: str, mark: bytes
) -> None:
    """Given a body of well-formed JSON written in UTF-16 or UTF-32, or in UTF-8 after a byte order mark, then 400
    `invalid-request`: the body is read as UTF-8 alone (RFC 8259, 8.1), never in an encoding detected from its
    bytes."""
    body = mark + json.dumps({'codes': [FOUND]}).encode(encoding)

    response = client.post(BATCH, content=body, headers={'Content-Type': 'application/json'})

    assert assert_problem(response, '/problems/invalid-request')['detail'] == 'the body is not one JSON value in UTF-8'


def test_a_batch_of_keys_the_state_cannot_hold_is_still_answered_in_the_state(client: TestClient) -> None:
    """Given only keys that are not found or not codes, when they are read, then 200 with each outcome, in the
    state."""
    response = post(client, ['nope', MISSING])

    assert outcomes(response) == [('nope', 'malformed'), (MISSING, 'not-found')]
    assert response.json()['state'] == a2(client, FOUND)['state']


@pytest.mark.parametrize('view', ['summary', 'full'])
def test_the_answer_names_its_state_licence_and_view_and_is_never_stored_or_tagged(
    client: TestClient, view: str
) -> None:
    """Given a batch, when it is answered, then application/json of exactly `state`, `license`, `view` and `results`,
    state and licence as A2's, the view the one asked for, `Cache-Control: no-store`, a `traceparent`, no `ETag`; and
    an `If-None-Match` that would match anything does not make it a 304."""
    response = client.post(f'{BATCH}?view={view}', json={'codes': [FOUND]}, headers={'If-None-Match': '*'})

    assert response.status_code == 200
    assert response.headers['content-type'].split(';')[0] == JSON
    body = response.json()
    assert set(body) == {'state', 'license', 'view', 'results'}
    expected = a2(client, FOUND)
    assert (body['state'], body['license'], body['view']) == (expected['state'], expected['license'], view)
    assert response.headers['cache-control'] == 'no-store'
    assert 'etag' not in response.headers
    _ = trace_of(response)


def test_an_answer_with_every_outcome_is_one_the_contract_allows(client: TestClient) -> None:
    """Given a batch with each outcome, in the full view, when it is answered, then the response conforms to the
    contract's `BatchAnswer` and its headers."""
    response = post(client, [FOUND, MISSING, 'x'], f'{BATCH}?view=full')

    assert response.status_code == 200
    described = schemathesis.openapi.from_path(CONTRACT)  # pyright: ignore[reportUnknownMemberType]
    _ = described[BATCH_ROUTE]['POST'].validate_response(response)  # pyright: ignore[reportUnknownMemberType]


@pytest.mark.parametrize(
    ('asked', 'named'),
    [('current', '26.09d'), ('26.09d', '26.09d'), ('26.09d-synthetic', '26.09d-synthetic')],
)
def test_the_answers_state_names_the_release_that_was_read(two_states: TestClient, asked: str, named: str) -> None:
    """Given two loaded states with 26.09d current, when a batch is read from `current` or from a named version, then
    `state.version` is the release that was read, never `current`, and no `Content-Location` is sent."""
    response = post(two_states, [FOUND], batch_path(asked))

    assert outcomes(response) == [(FOUND, 'found')]
    assert response.json()['state']['version'] == named
    assert response.headers['cache-control'] == 'no-store'
    assert 'content-location' not in response.headers


@pytest.mark.parametrize('content_type', ['application/json', 'application/json; charset=utf-8', 'Application/JSON'])
def test_json_is_accepted_however_its_media_type_is_written(client: TestClient, content_type: str) -> None:
    """Given `application/json` with a charset parameter or in another case (RFC 9110, 8.3.1), when a batch is sent,
    then it is answered."""
    response = send(client, b'{"codes": ["C12578"]}', content_type)

    assert outcomes(response) == [(FOUND, 'found')]


@pytest.mark.parametrize(
    'content_type',
    [None, 'text/plain', 'application/x-www-form-urlencoded', 'application/xml', 'application/jsonl', 'json'],
    ids=['none', 'text', 'form', 'xml', 'JSON lines', 'not a media type'],
)
def test_a_body_that_is_not_said_to_be_json_is_an_unsupported_media_type(
    client: TestClient, content_type: str | None
) -> None:
    """Given a body that would be a valid batch, sent with another media type or none, then 415
    `unsupported-media-type`, whose detail names the media type the body is read as."""
    body = assert_problem(send(client, b'{"codes": ["C12578"]}', content_type), '/problems/unsupported-media-type')

    assert JSON in body.get('detail', ''), body


def exactly(size: int) -> bytes:
    """A valid batch of one key in a body of `size` bytes: JSON allows white space before the closing brace."""
    head, tail = b'{"codes": ["C12578"]', b'}'
    return head + b' ' * (size - len(head) - len(tail)) + tail


def in_pieces(body: bytes) -> Iterator[bytes]:
    yield from (body[start : start + PIECE] for start in range(0, len(body), PIECE))


@pytest.mark.parametrize(
    ('chunked', 'path'),
    [(False, BATCH), (True, BATCH), (True, REPLACEMENTS)],
    ids=['with Content-Length', 'chunked', 'chunked, replacements'],
)
def test_a_body_of_the_limit_is_answered_and_one_byte_more_is_too_large(
    client: TestClient, chunked: bool, path: str
) -> None:
    """Given a valid batch padded to exactly the contract's body limit and to one byte more, declared by
    `Content-Length` or sent in chunks without one, then the first is answered and the second is 413
    `payload-too-large`, whose detail names the limit."""

    def sent(size: int) -> httpx2.Response:
        body = exactly(size)
        content = in_pieces(body) if chunked else body
        response = client.post(path, content=content, headers={'Content-Type': JSON})
        assert ('content-length' in response.request.headers) is not chunked
        return response

    assert outcomes(sent(BOUNDS.body_bytes)) == [(FOUND, 'found')]
    body = assert_problem(sent(BOUNDS.body_bytes + 1), '/problems/payload-too-large')
    assert re.search(rf'\b{BOUNDS.body_bytes}\b', body.get('detail', '')), body


class Pieces:
    """A request body as ASGI gives it, `PIECE` bytes at each `receive`, counting how many the app asked for."""

    def __init__(self, body: bytes) -> None:
        self.pieces: Final = list(in_pieces(body))
        self.asked: int = 0

    async def receive(self) -> Message:
        if self.asked == len(self.pieces):
            return {'type': 'http.disconnect'}
        self.asked += 1
        more = self.asked < len(self.pieces)
        return {'type': 'http.request', 'body': self.pieces[self.asked - 1], 'more_body': more}


def streamed(body: bytes, declared: int | None, path: str = BATCH) -> tuple[httpx2.Response, int]:
    """POST `body` to the app over ASGI, in pieces the app must ask for one at a time, with `Content-Length: declared`
    or none: the answer, and how many pieces the app asked for. `TestClient` cannot show this, since it reads the whole
    body before the app is called."""
    length = [] if declared is None else [(b'content-length', str(declared).encode())]
    scope: Scope = {
        'type': 'http',
        'asgi': {'version': '3.0', 'spec_version': '2.3'},
        'http_version': '1.1',
        'method': 'POST',
        'scheme': 'http',
        'path': path,
        'raw_path': path.encode(),
        'query_string': b'',
        'root_path': '',
        'headers': [(b'host', b'testserver'), (b'content-type', JSON.encode()), *length],
        'client': ('127.0.0.1', 50000),
        'server': ('127.0.0.1', 80),
    }
    request = Pieces(body)
    sent: list[Message] = []

    async def send_on(message: Message) -> None:
        sent.append(message)

    async def call() -> None:
        app = create_app()
        async with app.router.lifespan_context(app):
            await app(scope, request.receive, send_on)

    asyncio.run(call())
    [start, *rest] = sent
    content = b''.join(message.get('body', b'') for message in rest)
    return httpx2.Response(start['status'], headers=start['headers'], content=content), request.asked


@pytest.mark.usefixtures('loaded')
@pytest.mark.parametrize(
    ('declared', 'path'),
    [(BOUNDS.body_bytes + 1, BATCH), (BOUNDS.body_bytes * 10, BATCH), (BOUNDS.body_bytes + 1, REPLACEMENTS)],
    ids=['one over', 'far over', 'one over, replacements'],
)
def test_a_body_declared_over_the_limit_is_refused_before_any_of_it_is_read(declared: int, path: str) -> None:
    """Given a `Content-Length` over the body limit, when the batch is sent, then 413 `payload-too-large` and the
    service never asked for a piece of the body."""
    response, asked = streamed(exactly(declared), declared, path)

    _ = assert_problem(response, '/problems/payload-too-large')
    assert asked == 0


@pytest.mark.usefixtures('loaded')
def test_a_declared_length_written_with_leading_zeros_is_its_number() -> None:
    """Given the service in a real server and a batch of exactly the body limit whose `Content-Length` has as many
    leading zeros as the limit has digits (RFC 9110, 8.6: `1*DIGIT`; the server takes up to 20 digits), when it is
    sent, then it is answered: the length declared is its number, not its count of digits."""
    body = exactly(BOUNDS.body_bytes)
    length = str(len(body))
    head = (
        f'POST {BATCH} HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: {JSON}\r\n'
        f'Content-Length: {"0" * len(length)}{length}\r\nConnection: close\r\n\r\n'
    )
    with serving(create_app()) as port, socket.create_connection(('127.0.0.1', port), timeout=10) as connection:
        connection.sendall(head.encode('ascii') + body)
        response = http.client.HTTPResponse(connection)
        response.begin()
        answer = json.loads(response.read())

    assert response.status == 200, answer
    assert [(result['key'], result['outcome']) for result in answer['results']] == [(FOUND, 'found')]


@pytest.mark.usefixtures('loaded')
@BOTH
def test_a_body_without_a_declared_length_is_read_no_further_than_the_limit(path: str) -> None:
    """Given a body of ten times the limit in pieces, with no `Content-Length`, when it is sent, then 413
    `payload-too-large` and the service asked for no piece after the one that passed the limit."""
    response, asked = streamed(exactly(BOUNDS.body_bytes * 10), None, path)

    _ = assert_problem(response, '/problems/payload-too-large')
    assert asked <= BOUNDS.body_bytes // PIECE + 1


@pytest.mark.usefixtures('loaded')
def test_a_body_refused_as_too_large_closes_the_connection_without_waiting_for_the_body() -> None:
    """Given the service in a real server and a batch declared ten times the body limit, its body not sent, when the
    413 is answered, then it says `Connection: close` and the server closes the connection, waiting for none of the
    body it refused (kept alive, the server would read the refused body to the end before the next request)."""
    head = (
        f'POST {BATCH} HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: {JSON}\r\n'
        f'Content-Length: {BOUNDS.body_bytes * 10}\r\n\r\n'
    )
    with serving(create_app()) as port, socket.create_connection(('127.0.0.1', port), timeout=10) as connection:
        connection.sendall(head.encode('ascii'))
        response = http.client.HTTPResponse(connection)
        response.begin()
        _ = response.read()

        assert (response.status, response.getheader('connection')) == (413, 'close')
        assert connection.recv(1) == b''


def test_exactly_the_most_keys_are_all_answered(client: TestClient) -> None:
    """Given as many keys as the contract's `maxItems`, when they are read, then each is answered, in order."""
    keys = [FOUND, *(f'C{900_000_000 + number}' for number in range(BOUNDS.items - 2)), 'C13111']

    answered = outcomes(post(client, keys))

    assert answered == [(key, 'found' if key in {FOUND, 'C13111'} else 'not-found') for key in keys]


@pytest.mark.parametrize(
    'keys',
    [[f'C{900_000_000 + number}' for number in range(BOUNDS.items + 1)], [FOUND] * (BOUNDS.items + 1)],
    ids=['distinct keys', 'one key repeated'],
)
def test_one_key_more_than_the_most_is_refused_naming_the_bound(client: TestClient, keys: list[str]) -> None:
    """Given one key more than `maxItems`, distinct or one key repeated, then 400 `invalid-request` whose detail names
    the bound: nothing is cut, and the bound answers before the repeat."""
    body = assert_problem(post(client, keys), '/problems/invalid-request')

    assert re.search(rf'\b{BOUNDS.items}\b', body.get('detail', '')), body


def test_the_longest_keys_are_answered_as_many_as_the_most_keys(client: TestClient) -> None:
    """Given keys of exactly `maxLength` code points, one of the code's pattern (past a code's length, so `malformed`)
    and ones of characters outside the basic plane (four bytes each in UTF-8, two units in UTF-16), `maxItems` of them
    sent as UTF-8, then all are answered: the length is counted in code points, and the longest legal keys sent so fit
    the body limit."""
    code = 'C' + '9' * (BOUNDS.key_length - 1)
    astral = [chr(0x1F600 + number) * BOUNDS.key_length for number in range(BOUNDS.items - 1)]

    response = send(client, json.dumps({'codes': [code, *astral]}, ensure_ascii=False).encode('utf-8'))

    assert outcomes(response) == [(code, 'malformed'), *((key, 'malformed') for key in astral)]


@pytest.mark.parametrize(
    'key',
    [
        f'{SENTINEL}\ud800',
        f'\udfff{SENTINEL}',
        f'{SENTINEL}\x00',
        f'{SENTINEL}\t',
        f'C12578\n{SENTINEL}',
        f'{SENTINEL}\x1f',
        f'{SENTINEL}\x7f',
        f'{SENTINEL}\x85',
        f'{SENTINEL}\u00a0x',
        f'{SENTINEL}\u200bx',
        f'{SENTINEL}\u2028x',
        f'{SENTINEL}\ufeffx',
        f'{SENTINEL}\uffffx',
        SENTINEL + 'x' * (BOUNDS.key_length + 1 - len(SENTINEL)),
        SENTINEL * 4000,
    ],
    ids=[
        'lone high surrogate',
        'lone low surrogate',
        'NUL',
        'tab',
        'newline',
        'unit separator',
        'delete',
        'C1 control',
        'no-break space',
        'zero-width space',
        'line separator',
        'byte order mark',
        'unassigned code point',
        'one past the longest',
        'of great length',
    ],
)
def test_a_key_that_is_not_printable_or_is_too_long_refuses_the_batch_naming_its_position_only(
    client: TestClient, key: str
) -> None:
    """Given a batch whose key at position 17 holds a character `str.isprintable` refuses, or is longer than
    `maxLength`, then 400 `invalid-request`, the detail names that position, and nothing of the key is in the answer
    (read from the whole body as sent: the key holds a sentinel)."""
    keys = [*(f'C{900_000_000 + number}' for number in range(POSITION)), key, FOUND]

    response = post(client, keys)

    body = assert_problem(response, '/problems/invalid-request')
    assert re.search(rf'\b{POSITION}\b', body.get('detail', '')), body
    assert SENTINEL not in response.text


NAMES_CODES: Final = r'\bcodes\b'
NAMES_BODY: Final = r'\b(body|codes)\b'


@pytest.mark.parametrize(
    ('content', 'names'),
    [
        (b'', NAMES_BODY),
        (b'{"codes": ["C12578"]', NAMES_BODY),
        (b'\xff\xfe{}', NAMES_BODY),
        (b'[' * 60_000, NAMES_BODY),
        (b'{"codes": ' + b'[' * 30_000 + b']' * 30_000 + b'}', NAMES_BODY),
        (b'{"codes": [' + b'1' * 5000 + b']}', NAMES_BODY),
        (b'["C12578"]', NAMES_BODY),
        (b'"C12578"', NAMES_BODY),
        (b'null', NAMES_BODY),
        (b'{}', NAMES_CODES),
        (b'{"Codes": ["C12578"]}', NAMES_CODES),
        (b'{"codes": ["C12578"], "view": "full"}', NAMES_BODY),
        (b'{"codes": ["C12578"], "\\ud800": 1}', NAMES_BODY),
        (b'{"codes": ["C12578"], "codes": ["C12578"]}', NAMES_BODY),
        (b'{"codes": []}', NAMES_CODES),
        (b'{"codes": "C12578"}', NAMES_CODES),
        (b'{"codes": {"C12578": 1}}', NAMES_CODES),
        (b'{"codes": null}', NAMES_CODES),
        (b'{"codes": ["C12578", 12578]}', NAMES_CODES),
        (b'{"codes": ["C12578", null]}', NAMES_CODES),
        (b'{"codes": [["C12578"]]}', NAMES_CODES),
        (b'{"codes": [true]}', NAMES_CODES),
    ],
    ids=[
        'empty',
        'JSON cut short',
        'not UTF-8',
        'nested past any parser, unclosed',
        'nested past any parser',
        'a number of 5000 digits',
        'a list',
        'a string',
        'null',
        'no member',
        'codes in another case',
        'another member',
        'another member named by a lone surrogate',
        'codes given twice',
        'codes empty',
        'codes a string',
        'codes an object',
        'codes null',
        'a key that is a number',
        'a key that is null',
        'a key that is a list',
        'a key that is a boolean',
    ],
)
def test_a_body_that_is_not_an_object_of_codes_alone_is_an_invalid_request_naming_the_fault(
    client: TestClient, content: bytes, names: str
) -> None:
    """Given a body within the size limit that is not JSON, not an object, lacks `codes`, has another member or one
    given twice, or whose
    `codes` is not a non-empty list of strings, then 400 `invalid-request`, and the detail says where the fault is (the
    wording is not asserted)."""
    assert len(content) <= BOUNDS.body_bytes

    body = assert_problem(send(client, content), '/problems/invalid-request')

    assert re.search(names, body.get('detail', '')), body


@pytest.mark.parametrize(
    ('version', 'terminology', 'asked'),
    [('99.99z', 'ncit', 'ncit@99.99z'), ('26.09d', 'nope', 'nope@26.09d'), ('Current', 'ncit', 'ncit@Current')],
    ids=['a version never loaded', 'a terminology never loaded', 'Current: the alias is case-sensitive'],
)
@pytest.mark.parametrize('key', [FOUND, 'not a code'], ids=['a code', 'no code at all'])
def test_a_batch_from_a_state_that_is_not_loaded_is_an_unknown_state(
    client: TestClient, version: str, terminology: str, asked: str, key: str
) -> None:
    """Given the fixture state loaded, when a batch is read from another version or terminology, whatever its keys,
    then 404 `unknown-state` as A2 answers it: no `state`, and the detail names the state asked for."""
    body = assert_problem(post(client, [key], batch_path(version, terminology)), '/problems/unknown-state')

    assert 'state' not in body
    assert body['detail'] == f'no content state {asked} is loaded'


@pytest.mark.parametrize(
    'query', ['view=brief', 'view=', 'view=full&view=summary', 'view=full&view=full', 'color=blue', 'codes=C12578']
)
def test_a_query_other_than_one_listed_view_is_an_invalid_request(client: TestClient, query: str) -> None:
    """Given a view the contract does not list, `view` twice or another query parameter, when a batch is sent, then
    400 `invalid-request`."""
    _ = assert_problem(post(client, [FOUND], f'{BATCH}?{query}'), '/problems/invalid-request')


@pytest.mark.parametrize('view', ['brief', ''], ids=['another view', 'an empty view'])
def test_a_view_the_contract_does_not_list_is_refused_naming_the_views_it_lists(client: TestClient, view: str) -> None:
    """Given a batch asked in a view the contract does not list, then 400 `invalid-request` whose detail names each
    view the contract lists."""
    body = assert_problem(post(client, [FOUND], f'{BATCH}?view={view}'), '/problems/invalid-request')

    assert all(re.search(rf'\b{listed}\b', body.get('detail', '')) for listed in ('summary', 'full')), body


@pytest.mark.parametrize(
    ('content_type', 'content', 'path', 'problem_type'),
    [
        ('text/plain', b'{"codes": ["C12578"]}', BATCH, '/problems/unsupported-media-type'),
        (JSON, b'[]', BATCH, '/problems/invalid-request'),
        (JSON, b'{"codes": ["C12578"]}', batch_path('99.99z'), '/problems/unknown-state'),
    ],
    ids=['unsupported media type', 'invalid request', 'unknown state'],
)
def test_a_refusal_other_than_too_large_leaves_the_connection_open(
    client: TestClient, content_type: str, content: bytes, path: str, problem_type: str
) -> None:
    """Given a batch refused for its media type, its body or its state, then the problem does not say `Connection:
    close`: only a body too large to read closes a kept-alive connection."""
    response = send(client, content, content_type, path)

    _ = assert_problem(response, problem_type)
    assert 'connection' not in response.headers


# The order of the checks, the first that fails answering: media type, body size, body form and keys, query, state.


def test_a_wrong_media_type_answers_before_the_bodys_size(client: TestClient) -> None:
    """Given a body over the limit sent as `text/plain`, then 415 `unsupported-media-type`, not 413."""
    response = send(client, exactly(BOUNDS.body_bytes + 1), 'text/plain')

    _ = assert_problem(response, '/problems/unsupported-media-type')


def test_the_bodys_size_answers_before_its_form(client: TestClient) -> None:
    """Given a body over the limit that is not JSON, then 413 `payload-too-large`, not 400."""
    response = send(client, b'x' * (BOUNDS.body_bytes + 1))

    _ = assert_problem(response, '/problems/payload-too-large')


@pytest.mark.parametrize('query', ['view=brief', 'color=blue'])
@pytest.mark.parametrize('codes', [[], ['\x00']], ids=['a bad form', 'a bad key'])
def test_a_bad_body_answers_before_a_bad_query(client: TestClient, codes: list[str], query: str) -> None:
    """Given a body with no key or an unprintable one, and a query the contract does not allow, then 400
    `invalid-request` whose detail names the body."""
    body = assert_problem(post(client, codes, f'{BATCH}?{query}'), '/problems/invalid-request')

    assert re.search(r'\bbody\b', body.get('detail', '')), body


@pytest.mark.parametrize('query', ['view=brief', 'color=blue'])
def test_a_bad_query_answers_before_an_unknown_state(client: TestClient, query: str) -> None:
    """Given a query the contract does not allow and a version that is not loaded, then 400 `invalid-request`, not
    404."""
    response = post(client, [FOUND], f'{batch_path("99.99z")}?{query}')

    _ = assert_problem(response, '/problems/invalid-request')


def test_a_bad_body_answers_before_an_unknown_state(client: TestClient) -> None:
    """Given a body with no key and a version that is not loaded, then 400 `invalid-request`, not 404."""
    _ = assert_problem(post(client, [], batch_path('99.99z')), '/problems/invalid-request')


@pytest.mark.parametrize(
    ('method', 'path'),
    [*((method, BATCH) for method in ('GET', 'PUT', 'PATCH', 'DELETE')), ('GET', REPLACEMENTS)],
    ids=['GET', 'PUT', 'PATCH', 'DELETE', 'GET, replacements'],
)
def test_the_batch_route_offers_post_alone(client: TestClient, method: str, path: str) -> None:
    """Given the batch route, when it is requested by another method, then 405 `method-not-allowed` with `Allow`
    naming POST only."""
    response = client.request(method, path)

    _ = assert_problem(response, '/problems/method-not-allowed')
    assert [name.strip() for name in response.headers['allow'].split(',')] == ['POST']


@BOTH
def test_a_state_in_a_layout_the_service_cannot_read_is_not_implemented(
    database: Database, loaded: State, path: str
) -> None:
    """Given a catalogue row whose layout is 1, when a batch is read from it, then 501 `unreadable-layout` naming the
    state."""
    sql(database, 'update oncospec.states set layout = 1')

    with TestClient(create_app(), follow_redirects=False) as running:
        body = assert_problem(post(running, [FOUND], path), '/problems/unreadable-layout')

    assert body['state']['version'] == loaded.version


@pytest.mark.parametrize('route', [(BATCH, 'A3'), (REPLACEMENTS, 'A7')], ids=['A3', 'A7'])
def test_a_batch_that_outlasts_its_operations_time_limit_is_unavailable_and_leaves_no_query_behind(
    database: Database, loaded: State, reader: Reader, monkeypatch: pytest.MonkeyPatch, route: tuple[str, str]
) -> None:
    """Given the state's `concepts` table held locked, the route's time limit half a second and every other far past the
    lock's end, when a batch is read, then 503 `store-unavailable` naming the state, and no session of the reader still
    waits on the lock: the batch runs under its own limit and its query is cancelled on the server."""
    path, operation = route
    for other in service.TIME_LIMITS:
        monkeypatch.setitem(service.TIME_LIMITS, other, BACKSTOP * 6)
    monkeypatch.setitem(service.TIME_LIMITS, operation, 0.5)

    with TestClient(create_app(), follow_redirects=False) as running, locked_concepts(database, loaded):
        response = post(running, [FOUND], path)
        left_waiting = lock_waiters(database, reader)

    body = assert_problem(response, '/problems/store-unavailable')
    assert body['state']['version'] == loaded.version
    assert left_waiting == 0


KEY: Final = b'{"codes": ["C12578"]}'
UNHELD: Final = '99.99z'


def codes_body(codes: list[str]) -> bytes:
    return json.dumps({'codes': codes}).encode('ascii')


@pytest.mark.parametrize(
    ('sent', 'at', 'problem_type'),
    [
        (('text/plain', KEY), ('', '26.09d'), '/problems/unsupported-media-type'),
        (('text/plain', b'x' * (BOUNDS.body_bytes + 1)), ('', '26.09d'), '/problems/unsupported-media-type'),
        ((JSON, b'x' * (BOUNDS.body_bytes + 1)), ('', '26.09d'), '/problems/payload-too-large'),
        ((JSON, b'["C12578"]'), ('', '26.09d'), '/problems/invalid-request'),
        ((JSON, codes_body([])), ('', '26.09d'), '/problems/invalid-request'),
        ((JSON, codes_body([FOUND, f'{SENTINEL}\x00'])), ('', '26.09d'), '/problems/invalid-request'),
        ((JSON, codes_body([MISSING, FOUND, FOUND])), ('', '26.09d'), '/problems/invalid-request'),
        ((JSON, codes_body([FOUND] * (BOUNDS.items + 1))), ('', '26.09d'), '/problems/invalid-request'),
        ((JSON, codes_body([])), ('?color=blue', '26.09d'), '/problems/invalid-request'),
        ((JSON, codes_body([])), ('', UNHELD), '/problems/invalid-request'),
        ((JSON, KEY), ('', UNHELD), '/problems/unknown-state'),
    ],
    ids=[
        'media type',
        'media type before size',
        'size before form',
        'form',
        'no key',
        'a key that is not printable',
        'a repeated key',
        'one key past the bound',
        'body before query',
        'body before state',
        'unknown state',
    ],
)
def test_the_replacements_route_refuses_a_body_in_the_words_the_batch_read_does(
    client: TestClient, sent: tuple[str, bytes], at: tuple[str, str], problem_type: str
) -> None:
    """Given a request the batch read refuses by its body rules or their order, when it is sent to both routes, then
    `concepts:replacements` answers the same problem type, status and detail."""
    (content_type, content), (query, version) = sent, at
    batch = assert_problem(send(client, content, content_type, batch_path(version) + query), problem_type)

    path = batch_path(version, route=REPLACEMENTS_ROUTE) + query
    body = assert_problem(send(client, content, content_type, path), problem_type)

    assert body.get('detail') == batch.get('detail')


def test_a_bad_query_of_the_replacements_route_answers_before_an_unknown_state(client: TestClient) -> None:
    """Given a query parameter and a version that is not loaded, when replacements are asked, then 400
    `invalid-request`, not 404."""
    path = f'{batch_path(UNHELD, route=REPLACEMENTS_ROUTE)}?color=blue'

    _ = assert_problem(post(client, [FOUND], path), '/problems/invalid-request')
