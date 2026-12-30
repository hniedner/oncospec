# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# (the answers are JSON)
"""What the tests of the checking scripts that go through HTTP share: the service wrapper in
which differences are planted, and the run of a script against it."""

from contextlib import contextmanager
from dataclasses import dataclass
import json
import time
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast
from typing import final

import pytest

from tests.service_support import serving

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Generator
    from collections.abc import Sequence
    from pathlib import Path

    from starlette.types import ASGIApp
    from starlette.types import Message
    from starlette.types import Receive
    from starlette.types import Scope
    from starlette.types import Send


@final
class Front:
    """The service with every request recorded: `seen` the URL and the client's port of each. `change` may replace
    the status and body of an answer (`times` the number of times the same URL was asked before); `seconds` moves the
    clock `now` by each answer's duration; `forward` rewrites the query the service gets. The service is served below
    the path `mount` (a request outside it is a 404), and a URL `gateway` picks is answered 502 with an HTML page."""

    MOST: Final = 3000
    """More requests than any run here needs: a walk that does not end is refused from then on."""

    def __init__(self, app: ASGIApp) -> None:
        self.app: ASGIApp = app
        self.seen: list[tuple[str, int]] = []
        self.now: float = 0.0
        self.change: Callable[[str, int, dict[str, Any]], tuple[int, dict[str, Any]]] = lambda _url, _times, body: (
            200,
            body,
        )
        self.seconds: Callable[[str, int], float] = lambda _url, _times: 0.001
        self.forward: Callable[[str], str] = lambda query: query
        self.mount: str = ''
        self.gateway: Callable[[str], bool] = lambda _url: False

    def urls(self) -> list[str]:
        return [url for url, _port in self.seen]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        query = scope['query_string'].decode()
        path = scope['path'].removeprefix(self.mount) if scope['path'].startswith(f'{self.mount}/') else '/outside'
        url = path + (f'?{query}' if query else '')
        times = self.urls().count(url)
        self.seen.append((url, scope['client'][1]))
        messages: list[Message] = []

        async def keep(message: Message) -> None:
            messages.append(message)

        await self.app({**scope, 'path': path, 'query_string': self.forward(query).encode()}, receive, keep)
        content = b''.join(message.get('body', b'') for message in messages[1:])
        status, content = self._answer(url, times, messages[0]['status'], content)
        self.now += self.seconds(url, times)
        headers = [(name, value) for name, value in messages[0]['headers'] if name.lower() != b'content-length']
        headers.append((b'content-length', str(len(content)).encode()))
        await send({'type': 'http.response.start', 'status': status, 'headers': headers})
        await send({'type': 'http.response.body', 'body': content})

    def _answer(self, url: str, times: int, status: int, content: bytes) -> tuple[int, bytes]:
        """The status and body sent for the service's."""
        if len(self.seen) > self.MOST:
            return 500, b'{}'
        if self.gateway(url):
            return 502, b'<html>Bad gateway</html>'
        if status == 200:
            status, body = self.change(url, times, json.loads(content))
            content = json.dumps(body).encode()
        return status, content


@final
class Run:
    """A checking script (`main`) run against `front`, served on `port`, over the loaded state's directory `state`
    with a cut of recordings holding `recorded()`'s bodies or the bodies given."""

    def __init__(
        self,
        main: Callable[[Sequence[str]], int],
        state: Path,
        front: Front,
        port: int,
        recorded: Callable[[], dict[str, dict[str, Any]]],
    ) -> None:
        self.main: Callable[[Sequence[str]], int] = main
        self.state: Path = state
        self.directory: Path = state.parent
        self.front: Front = front
        self.url: str = f'http://127.0.0.1:{port}'
        self.recorded: Callable[[], dict[str, dict[str, Any]]] = recorded

    def __call__(self, *extra: str, bodies: dict[str, dict[str, Any]] | None = None) -> tuple[int, dict[str, Any]]:
        """The script's exit status and its report."""
        cut = self.directory / 'cut.json'
        concepts = {
            code: {'recorded_on': '2026-10-02', 'path': f'/c/{code}', 'body': {'code': code, **body}}
            for code, body in (self.recorded() if bodies is None else bodies).items()
        }
        _ = cut.write_text(json.dumps({'source': {}, 'conceptStatuses': [], 'concepts': concepts}), encoding='utf-8')
        report = self.directory / 'report.json'
        status = self.main([str(self.state), str(cut), str(report), '--base-url', self.url, *extra])
        return status, json.loads(report.read_text(encoding='utf-8'))


type View = Callable[[dict[str, object], str], dict[str, object]]
"""`concept_view`: A2's concept from the stored document, in a view."""


def _stated_types(document: dict[str, object]) -> list[str]:
    """The document's P106 values as the file wrote them."""
    annotations = cast('list[dict[str, str]]', document['annotations'])
    return [entry['value'] for entry in annotations if entry['code'] == 'P106']


WRONG_TYPES: Final[dict[str, Callable[[list[str]], list[str]]]] = {
    'left out': lambda _stated: [],
    'another value': lambda stated: ['Another Type'] if stated else [],
    'another order': sorted,
    'made up where none is stated': lambda stated: stated or ['Another Type'],
}
"""What a wrong service makes of a concept's semantic types."""


def with_wrong_types(view: View, wrong: Callable[[list[str]], list[str]], seen: list[list[str]]) -> View:
    """`view` with `semanticTypes` as `wrong` makes them of the document's, none where that is empty; `seen` collects
    the stated types of every document shown with another list."""

    def shown(document: dict[str, object], name: str) -> dict[str, object]:
        stated = _stated_types(document)
        served = wrong(stated)
        if served != stated:
            seen.append(stated)
        concept = {key: value for key, value in view(document, name).items() if key != 'semanticTypes'}
        return concept | ({'semanticTypes': served} if served else {})

    return shown


async def send_json(send: Send, status: int, body: dict[str, Any], etag: str) -> None:
    """A fake service's answer: JSON where it is 200, a problem otherwise."""
    kind = b'application/json' if status == 200 else b'application/problem+json'
    headers = [(b'content-type', kind), (b'etag', etag.encode())]
    await send({'type': 'http.response.start', 'status': status, 'headers': headers})
    await send({'type': 'http.response.body', 'body': json.dumps(body).encode()})


@dataclass
class ReleaseRun[F: ASGIApp]:
    """A checking script (`main`) that reads a release's OWL file, run against the service `fake` behind `front`."""

    main: Callable[[Sequence[str]], int]
    release: str
    directory: Path
    front: Front
    fake: F
    url: str

    def __call__(self, *extra: str, release: str | None = None) -> tuple[int, dict[str, Any]]:
        """The script's exit status and its report."""
        source, report = self.directory / 'Thesaurus.owl', self.directory / 'report.json'
        _ = source.write_text(self.release if release is None else release, encoding='utf-8')
        status = self.main([str(source), str(report), '--base-url', self.url, *extra])
        return status, json.loads(report.read_text(encoding='utf-8'))


@contextmanager
def release_run[F: ASGIApp](
    main: Callable[[Sequence[str]], int], release: str, fake: F, directory: Path
) -> Generator[ReleaseRun[F]]:
    """`main` ready to run on the OWL text `release` against `fake`, with a clock that moves only as `Front` answers."""
    front = Front(fake)
    with pytest.MonkeyPatch.context() as patch, serving(front) as port:
        patch.setattr(time, 'perf_counter', lambda: front.now)
        yield ReleaseRun(main, release, directory, front, fake, f'http://127.0.0.1:{port}')
