# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# (the answers and the report are JSON)
"""`python -m scripts.check_a3 <state-dir> <report.json> --base-url URL [--passes N] [--untimed]` (#46): A3's batch
read through HTTP, each result against A2's answer for the same concept and view, timed.

The state is synthetic: 420 concepts whose full views, as the service renders them, have sizes the test chooses, one
with a long name, twelve of them retired, written out of code order. The service is a fake (`Fake`), served by uvicorn
on a port, that answers A2's GET and A3's POST as the contract says, records every request, and lets a test change any
answer, its status, headers or size, or how long it takes. Times come from a clock the fake moves: no real time is
asserted.

Contract with the script, beside its docstring: `main(argv) -> int`; it times a request with `time.perf_counter`,
reads the load with `os.getloadavg`, and warms every batch up before the first timed pass. The report holds
`failures`; `machine.load` with `start`, `before` and `after`; `bound` with `maxItems` and `maxBytes`; `all`, over
the batches read; `bytes`, the largest answer; `largest`, the batch of the largest concepts in the full view; and
`batches`, each with `name`, `view`, `keys`, `status`, `bytes` and `n`, `p50`, `p95`, `p99`, `max`.

Not seen: the real service (A3's own tests hold it) and the full release (that run is recorded by hand).
"""

from dataclasses import dataclass
from dataclasses import field
import http.client
import json
import math
import os
import re
import time
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from urllib.parse import parse_qsl
from urllib.parse import urlsplit

from fastapi.responses import JSONResponse
import pytest

from oncospec.service.terminology import concept_view
from scripts import check_a3
from tests.service_support import serving

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from collections.abc import Mapping
    from pathlib import Path

    from starlette.types import Receive
    from starlette.types import Scope
    from starlette.types import Send

type Body = dict[str, Any]

ROOT: Final = '/terminology/ncit@26.09d/concepts'
BATCH: Final = f'{ROOT}:batchGet'
STATE: Final = {'terminology': 'ncit', 'version': '26.09d', 'date': 'September 28, 2026'}
"""The state A2 names, with the release's date, which the manifest does not hold."""
LICENSE: Final = {'name': 'CC BY 4.0', 'statedBy': 'a test'}
MAX_ITEMS: Final = 100
"""The contract's `maxItems` for a batch."""
CODE: Final = re.compile(r'C[1-9][0-9]{0,8}')  # A2's code form: the contract's pattern within its ten characters
"""The contract's code form."""

COUNT: Final = 420
RETIRED: Final = ('C3', 'C11', 'C40', 'C41', 'C99', 'C150', 'C151', 'C200', 'C333', 'C350', 'C401', 'C415')
FIRST_RETIRED: Final = RETIRED[:10]
OBSOLETE: Final = 'C12'
"""A status that is not retired."""
ABSENT: Final = 'C421'
"""The number past the state's highest."""


LONG_NAMED: Final = 7
"""The concept whose long name, served twice in the full view (as the name and in its entry), makes its stored line
far shorter than its full view's place gives."""


def size(number: int) -> int:
    """The byte size of a concept's full view as the service renders it: by number, but C7 as large as C420, the
    largest, and C5 as large as C372, so that the two share the 50th and 51st places."""
    return {LONG_NAMED: 1020, 5: 972}.get(number, 600 + number)


def name_of(number: int) -> str:
    return f'Concept {number}' + (' of a long name' * 12 if number == LONG_NAMED else '')


LARGEST: Final = (
    'C7',
    'C420',
    *(f'C{number}' for number in range(419, 372, -1)),
    'C5',
    'C372',
    *(f'C{number}' for number in range(371, 0, -1) if number not in {5, 7}),
)
"""Every concept, the largest full view first, a tie to the lower number."""
FIRST: Final = tuple(f'C{number}' for number in range(1, 101))
SIZED: Final = {
    'largest 50': LARGEST[:50],
    'largest 100': LARGEST[:100],
    'refusal: largest 200': LARGEST[:200],
    'refusal: largest 400': LARGEST[:400],
}
REPEATED: Final = 'refusal: the largest 100 times'
FIXED: Final = {**SIZED, REPEATED: (LARGEST[0],) * MAX_ITEMS, 'first 100': FIRST}
"""The batches the rules give that the test can name, by name."""
VIEWS: Final = ('summary', 'full')


def annotations(number: int) -> list[dict[str, Any]]:
    code = f'C{number}'
    held = [
        {'code': 'NHC0', 'type': 'code', 'value': code},
        {'code': 'P108', 'type': 'Preferred_Name', 'value': name_of(number)},
    ]
    if code in RETIRED:
        held.append({'code': 'P310', 'type': 'Concept_Status', 'value': 'Retired_Concept'})
    if code == OBSOLETE:
        held.append({'code': 'P310', 'type': 'Concept_Status', 'value': 'Obsolete_Concept'})
    return held


def served(document: Body) -> int:
    """The bytes of the concept's full view as the service renders it."""
    return len(JSONResponse(concept_view(document, 'full')).body)


def line(number: int) -> str:
    """The concept's stored line, padded by a synonym so that its full view has its `size`."""

    def document(padding: str) -> Body:
        pad = {'code': 'P90', 'type': 'FULL_SYN', 'value': padding}
        return {'code': f'C{number}', 'annotations': [*annotations(number), pad]}

    missing = size(number) - served(document(''))
    assert missing >= 0
    return json.dumps(document('x' * missing)) + '\n'


def is_refused(codes: tuple[str, ...]) -> bool:
    return len(codes) > MAX_ITEMS or len(set(codes)) < len(codes)


def write_state(directory: Path) -> dict[str, list[dict[str, Any]]]:
    """The state's manifest and concepts, highest number first; its annotations by code."""
    directory.mkdir()
    manifest = {'format': 3, 'terminology': STATE['terminology'], 'version': STATE['version']}
    _ = (directory / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    numbers = range(COUNT, 0, -1)
    _ = (directory / 'concepts.jsonl').write_text(''.join(line(number) for number in numbers), encoding='utf-8')
    return {f'C{number}': annotations(number) for number in numbers}


def view_of(held: list[dict[str, Any]], view: str) -> Body:
    """The fake's own projection of a concept (any will do: the check compares A3 with A2)."""
    summary: Body = {'code': held[0]['value'], 'name': held[1]['value']}
    status = [entry['value'] for entry in held if entry['code'] == 'P310']
    summary.update({'status': status} if status else {})
    return summary if view == 'summary' else {**summary, 'properties': held}


@dataclass
class Request:
    """A request the fake had: its method, path, `view`, the keys posted (None for a GET), how many times the same
    request came before, and its `Content-Type` (None for none)."""

    method: str
    path: str
    view: str | None
    codes: tuple[str, ...] | None
    times: int
    media: str | None = None


@dataclass
class Answer:
    """What the fake sends: the status, the headers, the body (JSON, or bytes sent as they are) and, where `size` is
    given, that many bytes, the JSON padded with spaces."""

    status: int
    headers: dict[str, str]
    body: Any
    size: int | None = None

    def content(self) -> bytes:
        if isinstance(self.body, bytes):
            return self.body
        content = json.dumps(self.body).encode()
        return content + b' ' * ((self.size or 0) - len(content))


def problem(status: int, kind: str, detail: str) -> Answer:
    headers = {'content-type': 'application/problem+json', 'cache-control': 'no-store'}
    return Answer(status, headers, {'type': f'/problems/{kind}', 'title': kind, 'status': status, 'detail': detail})


@dataclass
class Fake:
    """A2 and A3 as the contract says, over the state's concepts. `change` may alter any answer; `seconds` moves the
    clock `now` by each answer's duration."""

    concepts: dict[str, list[dict[str, Any]]]
    seen: list[tuple[Request, int]] = field(default_factory=list)
    now: float = 0.0
    change: Callable[[Request, Answer], None] = lambda _request, _answer: None
    seconds: Callable[[Request], float] = lambda _request: 0.001

    def requests(self) -> list[Request]:
        return [request for request, _port in self.seen]

    def posts(self) -> list[Request]:
        return [request for request in self.requests() if request.codes is not None]

    def concept(self, code: str, view: str | None) -> Answer:
        if code not in self.concepts:
            return problem(404, 'unknown-concept', f'no concept {code}')
        body = {'state': STATE, 'license': LICENSE, 'concept': view_of(self.concepts[code], view or 'summary')}
        headers = {'content-type': 'application/json', 'etag': '"a"', 'cache-control': 'max-age=86400'}
        return Answer(200, {**headers, 'content-location': f'{ROOT}/{code}'}, body)

    def result(self, key: str, view: str) -> Body:
        if not CODE.fullmatch(key):
            return {'key': key, 'outcome': 'malformed'}
        if key not in self.concepts:
            return {'key': key, 'outcome': 'not-found'}
        return {'key': key, 'outcome': 'found', 'concept': view_of(self.concepts[key], view)}

    def batch(self, codes: tuple[str, ...], view: str | None) -> Answer:
        if len(codes) > MAX_ITEMS:
            return problem(400, 'invalid-request', f'{len(codes)} keys; at most {MAX_ITEMS}')
        again = next((at for at, key in enumerate(codes) if key in codes[:at]), None)
        if again is not None:
            return problem(400, 'invalid-request', f'key {again} repeats key {codes.index(codes[again])}')
        view = view or 'summary'
        results = [self.result(key, view) for key in codes]
        body = {'state': STATE, 'license': LICENSE, 'view': view, 'results': results}
        return Answer(200, {'content-type': 'application/json', 'cache-control': 'no-store', 'vary': 'Origin'}, body)

    def answer(self, method: str, url: str, content: bytes, port: int, media: str | None = None) -> Answer:
        split = urlsplit(url)
        view = dict(parse_qsl(split.query)).get('view')
        codes = tuple(json.loads(content)['codes']) if method == 'POST' else None
        times = sum(
            (seen.method, seen.path, seen.view, seen.codes) == (method, split.path, view, codes)
            for seen in self.requests()
        )
        request = Request(method, split.path, view, codes, times, media)
        self.seen.append((request, port))
        if codes is not None and split.path == BATCH:
            answer = self.batch(codes, view)
        elif method == 'GET' and split.path.startswith(f'{ROOT}/'):
            answer = self.concept(split.path.removeprefix(f'{ROOT}/'), view)
        else:
            answer = problem(404, 'unknown-route', url)
        self.change(request, answer)
        self.now += self.seconds(request)
        return answer

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] == 'lifespan':
            while (message := await receive())['type'] != 'lifespan.shutdown':
                await send({'type': f'{message["type"]}.complete'})
            await send({'type': 'lifespan.shutdown.complete'})
            return
        content, more = b'', True
        while more:
            message = await receive()
            content, more = content + message.get('body', b''), message.get('more_body', False)
        query = scope['query_string'].decode()
        url = scope['path'] + (f'?{query}' if query else '')
        media = next((value.decode() for name, value in scope['headers'] if name == b'content-type'), None)
        answer = self.answer(scope['method'], url, content, scope['client'][1], media)
        sent = answer.content()
        headers = [(name.encode(), value.encode()) for name, value in answer.headers.items()]
        headers.append((b'content-length', str(len(sent)).encode()))
        await send({'type': 'http.response.start', 'status': answer.status, 'headers': headers})
        await send({'type': 'http.response.body', 'body': sent})


@dataclass
class Run:
    """The check run against the fake served on `port`, over the state in `state`."""

    fake: Fake
    state: Path
    port: int

    def __call__(self, *extra: str) -> tuple[int, Body]:
        """The script's exit status and its report."""
        report = self.state.parent / 'report.json'
        status = check_a3.main([str(self.state), str(report), '--base-url', f'http://127.0.0.1:{self.port}', *extra])
        return status, json.loads(report.read_text(encoding='utf-8'))


@pytest.fixture
def check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Run]:
    fake = Fake(write_state(tmp_path / 'state'))
    monkeypatch.setattr(time, 'perf_counter', lambda: fake.now)
    with serving(fake) as port:
        yield Run(fake, tmp_path / 'state', port)


def is_mixed(request: Request) -> bool:
    return request.codes is not None and ABSENT in request.codes


def named(failures: list[str], *parts: str) -> None:
    """There is a failure, and each one names every part."""
    assert failures
    for failure in failures:
        assert all(part in failure for part in parts), failure


# --- a clean run: the batches, the requests, the report ---


def test_a_run_on_a_service_that_agrees_with_a2_passes_and_reports_every_batch(check: Run) -> None:
    """Given a service whose batch answers are A2's answers, key for key, and that refuses a batch over the bound or
    with a key sent twice, when the check runs, then it exits 0 with no failure, and the report names each batch with
    its view, its keys, the status the contract gives it (200 within `maxItems` and without a repeat, else 400, each
    such batch labelled a refusal) and its largest answer in bytes, states the bounds, and gives the answer of the
    largest concepts in the full view, the bound's evidence."""
    status, report = check('--passes', '1')

    assert (status, report['failures']) == (0, [])
    found = {(entry['name'], entry['view']): (entry['keys'], entry['status']) for entry in report['batches']}
    expected = {
        (name, view): (len(codes), 400 if is_refused(codes) else 200) for name, codes in FIXED.items() for view in VIEWS
    }
    assert {key: value for key, value in found.items() if key[0] != 'mixed'} == expected
    assert {key for key in found if key[0] == 'mixed'} == {('mixed', None), *(('mixed', view) for view in VIEWS)}
    assert report['bound'] == {'maxItems': MAX_ITEMS, 'maxBytes': 2_000_000}
    assert report['limit_ms'] == 300
    bytes_of = {(entry['name'], entry['view']): entry['bytes'] for entry in report['batches']}
    largest = len(check.fake.batch(LARGEST[:100], 'full').content())
    assert bytes_of['largest 100', 'full'] == largest
    assert report['largest'] == {'name': 'largest 100', 'view': 'full', 'keys': 100, 'bytes': largest}
    assert report['bytes'] == max(bytes_of.values())
    assert all(name.startswith('refusal: ') == (status == 400) for (name, _), (_, status) in found.items())


def test_the_sized_batches_are_the_largest_full_views_a_tie_to_the_lower_number(check: Run) -> None:
    """Given full views whose sizes, as the service renders them, tie at the top and across the 50th place, and a
    concept whose long name puts its stored line far below its full view's place, when the check runs, then each sized
    batch sends the 50, 100, 200 or 400 largest concepts by full view, largest first, a tie going to the lower number;
    the repeated batch sends the largest of all as many times as the bound; and the first batch sends the 100 lowest
    numbers in their order, though the file holds them highest first."""
    lines = (check.state / 'concepts.jsonl').read_bytes().splitlines()
    by_line = sorted(((len(text), json.loads(text)['code']) for text in lines), key=lambda item: -item[0])
    assert f'C{LONG_NAMED}' not in [code for _, code in by_line[:50]]

    _ = check('--passes', '1', '--untimed')

    sent = {(request.codes, request.view) for request in check.fake.posts() if not is_mixed(request)}
    assert sent == {(codes, view) for codes in FIXED.values() for view in VIEWS}


def test_the_mixed_batch_holds_held_retired_absent_and_malformed_keys_each_once(check: Run) -> None:
    """Given the state, when the check runs, then one batch sends the ten lowest numbers, the ten retired concepts of
    lowest number (not the eleventh, not a concept of another status), the code past the highest number, and keys of
    printable text that are not of the code form, the empty key among them, each key once, within the bound."""
    _ = check('--passes', '1', '--untimed')

    mixed = {request.codes for request in check.fake.posts() if is_mixed(request)}
    assert len(mixed) == 1
    codes = mixed.pop()
    assert codes is not None
    assert len(codes) <= MAX_ITEMS
    held = [key for key in codes if CODE.fullmatch(key)]
    assert set(held) == {*FIRST[:10], *FIRST_RETIRED, ABSENT}
    assert len(set(codes)) == len(codes)
    assert RETIRED[10] not in codes
    malformed = [key for key in codes if not CODE.fullmatch(key)]
    assert '' in malformed
    assert len(malformed) >= 3
    assert all(len(key) <= 64 and (key.isprintable() or not key) for key in malformed)


@pytest.mark.parametrize(('options', 'passes'), [((), 5), (('--passes', '2'), 2)], ids=['default', 'two'])
def test_every_batch_is_sent_once_to_warm_up_and_once_a_pass_and_a2_read_once_a_key_and_view(
    check: Run, options: tuple[str, ...], passes: int
) -> None:
    """Given the batches the rules give, when the check runs, then each batch, in each of its views, is posted to the
    pinned release once to warm up and once a pass, the timed ones on one connection; A2 is asked once for each key of
    the code form in each view the batches send it in, and never for a malformed key; the report counts each batch's
    timed answers, and `all` the timed answers of the batches read. A batch refused is not compared, so A2 is not read
    for it."""
    _, report = check(*options)

    posts = check.fake.posts()
    assert all(request.path == BATCH for request in posts)
    kinds = [(request.codes, request.view) for request in posts]
    assert {kinds.count(kind) for kind in kinds} == {passes + 1}
    assert len(set(kinds)) == len(report['batches']) == len(FIXED) * 2 + 3
    read = [entry for entry in report['batches'] if entry['status'] == 200]
    gets = [
        (request.path.removeprefix(f'{ROOT}/'), request.view)
        for request in check.fake.requests()
        if request.codes is None
    ]
    wanted = {
        (key, view)
        for codes, view in set(kinds)
        if codes is not None and not is_refused(codes)
        for key in codes
        if CODE.fullmatch(key)
    }
    assert len(gets) == len(set(gets))
    assert set(gets) == wanted
    assert all(entry['n'] == passes for entry in report['batches'])
    assert report['all']['n'] == passes * len(read) == passes * (len(FIXED) - 3) * 2 + passes * 3
    timed = check.fake.seen[-passes * len(report['batches']) :]
    assert len({port for _request, port in timed}) == 1


def test_a_batch_is_posted_as_json_and_a_get_names_no_media_type(check: Run) -> None:
    """Given the batches the rules give, when the check runs, then every POST says its body is `application/json`, as
    A3 requires (else 415; the media type in any case, RFC 9110, 8.3.1), and no GET, which has no body, names one."""
    _ = check('--passes', '1', '--untimed')

    assert {(request.media or '').lower() for request in check.fake.posts()} == {'application/json'}
    assert {request.media for request in check.fake.requests() if request.codes is None} == {None}


def test_a_kept_alive_connection_the_server_closed_before_a_batch_is_opened_again_for_that_batch(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a server that has closed the kept-alive connection when the first batch is posted (as uvicorn does after
    five idle seconds), when the check runs, then it connects again and posts the same batch once more: the run is
    clean, as if nothing had closed."""
    request, getresponse = http.client.HTTPConnection.request, http.client.HTTPConnection.getresponse
    methods: list[str] = []

    def noted(
        self: http.client.HTTPConnection, method: str, url: str, body: bytes | None, headers: Mapping[str, str]
    ) -> None:
        methods.append(method)
        request(self, method, url, body, headers)

    def closed_once(self: http.client.HTTPConnection) -> http.client.HTTPResponse:
        if methods == ['POST']:
            methods.append('closed')
            self.close()
            raise http.client.RemoteDisconnected('Remote end closed connection without response')
        return getresponse(self)

    monkeypatch.setattr(http.client.HTTPConnection, 'request', noted)
    monkeypatch.setattr(http.client.HTTPConnection, 'getresponse', closed_once)

    status, report = check('--passes', '1', '--untimed')

    assert methods[:3] == ['POST', 'closed', 'POST']
    assert (status, report['failures']) == (0, [])


def test_a_media_type_with_a_parameter_is_that_media_type(check: Run) -> None:
    """Given every answer's media type with a `charset` parameter (RFC 9110, 8.3.1), when the check runs, then it
    passes: the media type is the part before the parameters."""

    def plant(_request: Request, answer: Answer) -> None:
        answer.headers['content-type'] += '; charset=utf-8'

    check.fake.change = plant

    status, report = check('--passes', '1', '--untimed')

    assert (status, report['failures']) == (0, [])


def test_the_report_holds_the_load_at_the_start_before_the_passes_and_after_them(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a load average that reads as the number of requests the service has had, when the check runs, then
    `machine.load` holds it at the start (none), before the passes (every batch warmed up, A2 read) and after them."""
    monkeypatch.setattr(os, 'getloadavg', lambda: (float(len(check.fake.seen)),) * 3)

    _, report = check('--passes', '2')

    total = len(check.fake.seen)
    batches = len(report['batches'])
    load = report['machine']['load']
    assert [load[point] for point in ('start', 'before', 'after')] == [
        [0.0] * 3,
        [float(total - 2 * batches)] * 3,
        [float(total)] * 3,
    ]


# --- a planted difference in an answer ---


def is_sized(size: int) -> Callable[[Request], bool]:
    return lambda request: request.codes == next(codes for name, codes in SIZED.items() if name.endswith(f' {size}'))


def is_repeated(request: Request) -> bool:
    return request.codes == FIXED[REPEATED]


def in_full(chosen: Callable[[Request], bool]) -> Callable[[Request], bool]:
    return lambda request: chosen(request) and request.view == 'full'


def first_full(request: Request) -> bool:
    return request.codes == FIRST and request.view == 'full'


def default_view(request: Request) -> bool:
    return is_mixed(request) and request.view is None


def result_of(answer: Answer, key: str, occurrence: int = 0) -> Body:
    return [result for result in answer.body['results'] if result['key'] == key][occurrence]


def _drop(answer: Answer) -> None:
    del answer.body['results'][-1]


def _swap(answer: Answer) -> None:
    results = answer.body['results']
    results[3], results[4] = results[4], results[3]


def _key(answer: Answer) -> None:
    answer.body['results'][5]['key'] = 'C99999'


def _name(answer: Answer) -> None:
    answer.body['results'][6]['concept']['name'] = 'Something else'


def _other_view(answer: Answer) -> None:
    concept = answer.body['results'][7]['concept']
    del concept['properties']


def _default_full(answer: Answer) -> None:
    for result in answer.body['results']:
        if 'concept' in result:
            result['concept']['properties'] = []


def _retired_not_found(answer: Answer) -> None:
    result = result_of(answer, FIRST_RETIRED[-1])
    del result['concept']
    result['outcome'] = 'not-found'


def _absent_found(answer: Answer) -> None:
    result_of(answer, ABSENT).update({'outcome': 'found', 'concept': {'code': ABSENT}})


def _malformed_not_found(answer: Answer) -> None:
    result_of(answer, '')['outcome'] = 'not-found'


def _extra_in_result(answer: Answer) -> None:
    answer.body['results'][0]['note'] = 'more'


def _extra_in_answer(answer: Answer) -> None:
    answer.body['total'] = len(answer.body['results'])


def _state(answer: Answer) -> None:
    answer.body['state'] = {**STATE, 'version': '26.08e'}


def _license(answer: Answer) -> None:
    answer.body['license'] = {'name': 'other'}


def _view(answer: Answer) -> None:
    answer.body['view'] = 'summary'


def _etag(answer: Answer) -> None:
    answer.headers['etag'] = '"b"'


def _stored(answer: Answer) -> None:
    answer.headers['cache-control'] = 'max-age=60'


def _no_cache_control(answer: Answer) -> None:
    del answer.headers['cache-control']


def _content_location(answer: Answer) -> None:
    answer.headers['content-location'] = BATCH


def _plain_text(answer: Answer) -> None:
    answer.headers['content-type'] = 'text/plain'


def _cut(answer: Answer) -> None:
    replaced = Fake({}).batch(LARGEST[:MAX_ITEMS], 'summary')
    answer.status, answer.headers, answer.body = replaced.status, replaced.headers, replaced.body


def _too_large(answer: Answer) -> None:
    answer.status = answer.body['status'] = 413
    answer.body['type'] = '/problems/payload-too-large'


def _other_type(answer: Answer) -> None:
    answer.body['type'] = '/problems/payload-too-large'


def _other_status_in_body(answer: Answer) -> None:
    answer.body['status'] = 413


def _bound_unnamed(answer: Answer) -> None:
    answer.body['detail'] = 'too many keys'


def _positions_unnamed(answer: Answer) -> None:
    answer.body['detail'] = 'a key twice'


def _other_positions(answer: Answer) -> None:
    answer.body['detail'] = 'key 2 repeats key 0'


def _problem_as_json(answer: Answer) -> None:
    answer.headers['content-type'] = 'application/json'


def _gateway(answer: Answer) -> None:
    answer.status, answer.headers, answer.body = 502, {'content-type': 'text/html'}, b'<html>Bad gateway</html>'


def _not_json(answer: Answer) -> None:
    answer.body = b'{"results": ['


def _json_list(answer: Answer) -> None:
    answer.body = b'[]'


DIFFERENCES: Final[dict[str, tuple[Callable[[Request], bool], str, Callable[[Answer], None]]]] = {
    'a result dropped': (first_full, 'first 100', _drop),
    'two results swapped': (first_full, 'first 100', _swap),
    'a key changed': (first_full, 'first 100', _key),
    "a concept's name changed": (first_full, 'first 100', _name),
    'a concept in the other view': (first_full, 'first 100', _other_view),
    'the default view answered as full': (default_view, 'mixed', _default_full),
    'a retired concept not found': (is_mixed, 'mixed', _retired_not_found),
    'an absent code found': (is_mixed, 'mixed', _absent_found),
    'the empty key not found': (is_mixed, 'mixed', _malformed_not_found),
    'a member more in a result': (first_full, 'first 100', _extra_in_result),
    'a member more in the answer': (first_full, 'first 100', _extra_in_answer),
    'another state': (first_full, 'first 100', _state),
    'another licence': (first_full, 'first 100', _license),
    'another view named': (first_full, 'first 100', _view),
    'an ETag': (first_full, 'first 100', _etag),
    'stored for a minute': (first_full, 'first 100', _stored),
    'no Cache-Control': (first_full, 'first 100', _no_cache_control),
    'a Content-Location': (first_full, 'first 100', _content_location),
    'not said to be JSON': (first_full, 'first 100', _plain_text),
    'a body that is not JSON': (first_full, 'first 100', _not_json),
    'a body that is JSON but not an object': (first_full, 'first 100', _json_list),
    'a batch past the bound answered, cut to the bound': (is_sized(400), 'refusal: largest 400', _cut),
    'a batch past the bound refused as too large': (is_sized(200), 'refusal: largest 200', _too_large),
    'a refusal of another type': (is_sized(400), 'refusal: largest 400', _other_type),
    'a refusal whose body says another status': (is_sized(400), 'refusal: largest 400', _other_status_in_body),
    'a refusal that does not name the bound': (is_sized(200), 'refusal: largest 200', _bound_unnamed),
    'a refusal with an ETag': (is_sized(400), 'refusal: largest 400', _etag),
    'a refusal that may be stored': (is_sized(400), 'refusal: largest 400', _stored),
    'a refusal said to be plain JSON': (is_sized(400), 'refusal: largest 400', _problem_as_json),
    'a refusal that is JSON but not an object': (is_sized(400), 'refusal: largest 400', _json_list),
    'a key sent twice answered': (is_repeated, REPEATED, _cut),
    'a key sent twice refused without naming the positions': (is_repeated, REPEATED, _positions_unnamed),
    'a key sent twice refused naming other positions': (is_repeated, REPEATED, _other_positions),
    "a gateway's error page": (is_sized(50), 'largest 50', _gateway),
}
"""Which batch's answers are changed, the batch's name, and the change."""


@pytest.mark.parametrize(('chosen', 'name', 'change'), DIFFERENCES.values(), ids=DIFFERENCES.keys())
def test_a_batch_answer_that_is_not_the_contracts_fails_naming_the_batch(
    check: Run, chosen: Callable[[Request], bool], name: str, change: Callable[[Answer], None]
) -> None:
    """Given every answer to one batch changed from what A2's answers and the contract give, when the check runs, then
    it exits 1 and every failure names that batch."""
    planted: list[Request] = []

    def plant(request: Request, answer: Answer) -> None:
        if chosen(request):
            change(answer)
            planted.append(request)

    check.fake.change = plant

    status, report = check('--passes', '1', '--untimed')

    assert planted, 'the batch this test changes was never sent'
    named(report['failures'], f'batch {name} ')
    assert status == 1


def test_a_difference_names_the_view_and_the_position_of_the_first_differing_key(check: Run) -> None:
    """Given the full view of the first batch answered with the 6th result's name changed, when the check runs, then
    its failure names the view and position 6 with its key."""

    def plant(request: Request, answer: Answer) -> None:
        if first_full(request):
            _name(answer)

    check.fake.change = plant

    status, report = check('--passes', '1', '--untimed')

    assert status == 1
    named(report['failures'], 'batch first 100 (full)', 'position 6', repr(FIRST[6]))


def test_a_found_result_must_be_a2s_answer_not_the_fakes_own_projection(check: Run) -> None:
    """Given A2 answering one concept with another name, and the batch answering it as before, when the check runs,
    then it exits 1 naming each batch that holds that concept: the check's expected result is A2's answer."""
    changed = 'C2'

    def plant(request: Request, answer: Answer) -> None:
        if request.codes is None and request.path == f'{ROOT}/{changed}':
            answer.body['concept']['name'] = 'Renamed'

    check.fake.change = plant

    status, report = check('--passes', '1', '--untimed')

    assert status == 1
    assert {failure.split(' (')[0] for failure in report['failures']} == {'batch first 100', 'batch mixed'}


@pytest.mark.parametrize('answered', [500, 400], ids=['an error', 'a refusal'])
def test_a2_answering_neither_200_nor_404_for_a_key_fails_naming_the_key(check: Run, answered: int) -> None:
    """Given A2 answering a code of the state 500 or 400, when the check runs, then it exits 1 with a failure naming
    A2 and that code, and that key is not judged in the batches."""

    def plant(request: Request, answer: Answer) -> None:
        if request.codes is None and request.path == f'{ROOT}/C2':
            answer.status = answered

    check.fake.change = plant

    status, report = check('--passes', '1', '--untimed')

    assert status == 1
    named(report['failures'], 'A2', "'C2'", str(answered))


def test_a2_finding_no_key_fails_every_batch_read_and_the_report_is_still_written(check: Run) -> None:
    """Given A2 answering 404 for every key, and the batches answering as before, when the check runs, then it exits 1
    and every batch read fails, naming it: no A2 answer gives the state, the licence or a found result."""

    def plant(request: Request, answer: Answer) -> None:
        if request.codes is None:
            answer.status = 404

    check.fake.change = plant

    status, report = check('--passes', '1', '--untimed')

    assert status == 1
    read = {
        f'batch {entry["name"]} ({entry["view"] or "no view"})' for entry in report['batches'] if entry['status'] == 200
    }
    assert {failure.split(':')[0] for failure in report['failures']} == read


@pytest.mark.parametrize(
    'chosen',
    [first_full, is_sized(400)],
    ids=['a batch within the bound', 'a batch past it'],
)
def test_another_status_in_a_timed_pass_fails_naming_the_batch(check: Run, chosen: Callable[[Request], bool]) -> None:
    """Given one batch answered 503 only after its warm-up, when the check runs, then it exits 1 and every failure
    names that batch and the status."""

    def plant(request: Request, answer: Answer) -> None:
        if chosen(request) and request.times:
            answer.status = 503

    check.fake.change = plant

    status, report = check('--passes', '1', '--untimed')

    assert status == 1
    named(report['failures'], 'batch ', '503')


# --- timing and size ---

SLOW: Final = 0.301
FAST: Final = 0.299
AT_LIMIT: Final = 0.3


@pytest.mark.parametrize('seconds', [FAST, AT_LIMIT], ids=['under the limit', 'at the limit'])
def test_a_time_up_to_the_limit_passes_and_the_report_gives_it_in_milliseconds(check: Run, seconds: float) -> None:
    """Given every answer taking 299 ms, or the limit's 300 ms, when the check runs, then no failure, and each batch's
    and the whole's p50, p95, p99 and max are that time."""
    check.fake.seconds = lambda _request: seconds

    status, report = check('--passes', '2')

    assert (status, report['failures']) == (0, [])
    for part in (report['all'], *report['batches']):
        assert [part[key] for key in ('p50', 'p95', 'p99', 'max')] == [pytest.approx(seconds * 1000, abs=0.05)] * 4


def over_p95(samples: int) -> int:
    """The fewest slow samples of `samples` that make the nearest-rank p95 (`reports.percentile`) a slow one."""
    return samples - math.ceil(0.95 * samples) + 1


@pytest.mark.parametrize('over', [False, True], ids=['at the p95', 'one sample more'])
@pytest.mark.parametrize(
    ('chosen', 'name'),
    [
        (in_full(is_sized(100)), 'largest 100'),
        (in_full(is_sized(400)), 'refusal: largest 400'),
        (default_view, 'mixed'),
    ],
    ids=['at the bound', 'refused past it', 'the default view'],
)
def test_each_batch_is_judged_on_its_own_p95(
    check: Run, chosen: Callable[[Request], bool], name: str, *, over: bool
) -> None:
    """Given as many slow timed answers of one batch as leave its p95 fast, then no failure; given one more, then the
    check exits 1 naming that batch, though the p95 of all answers is fast."""
    passes = 20
    slow = over_p95(passes) - (0 if over else 1)
    slowed: list[Request] = []

    def seconds(request: Request) -> float:
        if request.times and chosen(request) and len(slowed) < slow:
            slowed.append(request)
            return SLOW
        return FAST

    check.fake.seconds = seconds

    status, report = check('--passes', str(passes))

    assert len(slowed) == slow
    assert report['all']['p95'] == pytest.approx(299.0, abs=0.05)
    if over:
        named(report['failures'], f'batch {name} ', 'p95')
        assert status == 1
    else:
        assert (status, report['failures']) == (0, [])


@pytest.mark.parametrize(('options', 'warm_only'), [((), True), (('--untimed',), False)], ids=['warm-up', 'untimed'])
def test_slow_answers_do_not_fail_in_the_warm_up_or_with_untimed(
    check: Run, options: tuple[str, ...], *, warm_only: bool
) -> None:
    """Given ten-second answers, in the warm-up alone or, with `--untimed`, everywhere, then no failure and exit 0."""
    check.fake.seconds = lambda request: 10.0 if not (warm_only and request.times) else 0.001

    status, report = check('--passes', '1', *options)

    assert (status, report['failures']) == (0, [])


@pytest.mark.parametrize(
    ('size', 'options', 'fails'),
    [(2_000_000, (), False), (2_000_001, (), True), (2_000_001, ('--untimed',), False)],
    ids=['at the bound', 'a byte more', 'a byte more, untimed'],
)
def test_an_answer_over_two_megabytes_fails_unless_untimed_and_its_size_is_reported(
    check: Run, size: int, options: tuple[str, ...], *, fails: bool
) -> None:
    """Given the full view of the 100 largest answered, in one timed pass only, with as many bytes as given (the same
    JSON, padded), when the check runs, then the batch and the report give that size, and the check fails naming the
    batch exactly when it is over 2,000,000 bytes and timed."""

    def plant(request: Request, answer: Answer) -> None:
        if is_sized(100)(request) and request.view == 'full' and request.times == 1:
            answer.size = size

    check.fake.change = plant

    status, report = check('--passes', '2', *options)

    entry = next(entry for entry in report['batches'] if (entry['name'], entry['view']) == ('largest 100', 'full'))
    assert (entry['bytes'], report['bytes']) == (size, size)
    if fails:
        named(report['failures'], 'batch largest 100 (full)', 'bytes')
        assert status == 1
    else:
        assert (status, report['failures']) == (0, [])


# --- the command line ---


@pytest.mark.parametrize(
    ('arguments', 'code', 'said'),
    [
        (('state', 'report', '--base-url', 'http://127.0.0.1', '--passes', '0'), 2, '0: at least 1'),
        (('state', 'report'), 2, '--base-url'),
        (('state', 'cut', 'report', '--base-url', 'http://127.0.0.1'), 2, 'unrecognized arguments'),
        (('--help',), 0, 'batch read through HTTP'),
    ],
    ids=['no pass at all', 'no base URL', 'a cut of recordings', 'help'],
)
def test_the_command_line_refuses_what_it_cannot_run_and_says_what_it_does(
    capsys: pytest.CaptureFixture[str], arguments: tuple[str, ...], code: int, said: str
) -> None:
    """Given `--passes 0`, no `--base-url` or a third path, then a usage error that says why, before any file is read;
    given `--help`, then what the script checks."""
    with pytest.raises(SystemExit) as stopped:
        _ = check_a3.main(list(arguments))

    assert stopped.value.code == code
    output = capsys.readouterr()
    assert said in ' '.join((output.out + output.err).split())
