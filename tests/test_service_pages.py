# pyright: reportAny=false
"""Behaviour of the web pages `oncospec serve --pages <dir>` serves beside the API (#114; `docs/CONCEPT-PAGE.md`,
Addresses and Safety): the built shell and its files, the headers on them, what stays the API's, and the folders the
command refuses. Each test writes a small built folder of its own.
"""

from contextlib import contextmanager
import http.client
import json
import os
import sys
from typing import TYPE_CHECKING
from typing import Final

from fastapi.testclient import TestClient
import pytest
import uvicorn

from oncospec.cli import main
from oncospec.service import create_app
from tests.service_support import Proxy
from tests.service_support import assert_problem
from tests.service_support import concept_path
from tests.service_support import free_port
from tests.service_support import rows_read
from tests.service_support import serving
from tests.service_support import serving_process

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    from fastapi import FastAPI
    from httpx2 import Response

    from oncospec.store import State

SCRIPT_HASH: Final = "'sha256-ItmeOc6b7d4Tadnbls5ohJgZFBzo4lQYRTVSnHHBFSE='"
POLICY: Final = (
    f"default-src 'self'; object-src 'none'; script-src 'self' {SCRIPT_HASH}; style-src 'self'; "
    "style-src-attr 'unsafe-hashes' 'sha256-S8qMpvofolR8Mpjy4kQvEm7m1q8clzU4dfDH0AmvZjo='; base-uri 'none'"
)
"""The policy in the shape the web build writes it: `'unsafe-hashes'` for one style attribute, a hash for the script."""
OTHER_POLICY: Final = "default-src 'none'; script-src 'self'"

ASSETS: Final = {
    'favicon.svg': (b'<svg xmlns="http://www.w3.org/2000/svg"><title>\xc3\xb6</title></svg>\n', 'image/svg+xml'),
    '_app/version.json': (b'{"version":"1798353130287"}', 'application/json'),
    '_app/immutable/entry/start.C2EVYGvs.js': (
        b'export const start = 1;\r\nexport default start;\n',
        'text/javascript',
    ),
    '_app/immutable/assets/0.UvsfbNRW.css': (b'body { margin: 0 }\n', 'text/css'),
    '_app/immutable/assets/mark.BW4nKDVn.svg': (b'<svg xmlns="http://www.w3.org/2000/svg"/>\n', 'image/svg+xml'),
}
"""Every file of the built folder beside the shell: its bytes and media type."""

PAGE: Final = '/ncit@26.09d/concepts/C4817'
SHELL_PATHS: Final = (
    '/',
    PAGE,
    '/ncit@current',
    '/ncit@current/concepts/C4817',
    '/ncit@26.09d',
    '/ncit@99.99z/concepts/C999999999',
    '/nosuch_2@1.0-a_b/any/depth/at/all',
    '/cadsr@2026-07-01/data-elements/2179689',
    f'{PAGE}?view=graph&filter=recurrent&order=-name&page=2&unknown=1',
)
NOT_PAGES: Final = (
    '/ncit',
    '/NCIT@1',
    '/ncit@',
    '/@26.09d',
    '/1ncit@1',
    '/ncit@-1',
    '/ncit@1@2',
    f'/{"n" * 33}@1',
    f'/ncit@{"1" * 33}',
    '/concepts/C1',
    '/ncit@26.09d/',
    f'{PAGE}/',
    '/ncit@26.09d//concepts',
    '//',
    '//ncit@26.09d',
    '/ncit@26.09d%2Fconcepts/C4817',
    '/index.html',
    '/notes.txt',
    '/favicon.ico',
    '/_app',
    '/_app/',
    '/_app/immutable',
    '/_app/immutable/',
    '/_app/immutable/entry/missing.js',
    '/_app%2Fversion.json',
    '/_app/immutable%2Fentry%2Fstart.C2EVYGvs.js',
    '/platform/nothing',
    '/terminology/ncit@26.09d/nothing',
)
SECRET: Final = b'outside the pages folder'


def shell(policy: str | None = POLICY) -> bytes:
    """An `index.html` as the web build writes it, with `policy` in its `<meta>`, or with none."""
    meta = '' if policy is None else f'<meta http-equiv="content-security-policy" content="{policy}">'
    return (
        f'<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8" />\n{meta}\n</head>\n'
        '<body>\n<div>OncoSpec \u00b7 <script>\n  start();\n</script></div>\n</body>\n</html>\n'
    ).encode()


def built(folder: Path, index: bytes | None = None) -> Path:
    """A built folder at `folder`: the shell, `ASSETS`, and one file the service has no address for."""
    files = {name: content for name, (content, _) in ASSETS.items()}
    files |= {'index.html': shell() if index is None else index, 'notes.txt': b'no page and no file of one'}
    for name, content in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        _ = (folder / name).write_bytes(content)
    return folder


def app_with(pages: Path | None) -> FastAPI:
    """`create_app` with a pages folder, in one place."""
    return create_app(pages=pages)


@pytest.fixture
def pages(tmp_path: Path) -> Path:
    return built(tmp_path / 'pages')


@contextmanager
def site(pages: Path) -> Generator[TestClient]:
    """The service with the pages, lifespan run, redirects not followed. A test uses it over `reader`, whose database
    holds no content state: no page needs one."""
    with TestClient(app_with(pages), follow_redirects=False) as running:
        yield running


def get(client: TestClient, path: str, **headers: str) -> Response:
    """A GET of `path` as written: a path that begins with `//` is not read as another host."""
    return client.get(f'http://testserver{path}', headers=headers)


def directives(policy: str) -> dict[str, list[str]]:
    """A content security policy as its directives, each with its sources."""
    parts = [part.split() for part in policy.split(';') if part.strip()]
    found = {words[0].lower(): sorted(words[1:]) for words in parts}
    assert len(found) == len(parts), f'a directive stands twice: {policy}'
    return found


def raw(port: int, method: str, target: str) -> tuple[int, dict[str, str], bytes]:
    """A request whose target is sent exactly as written (an HTTP client would remove dot segments): the status, the
    headers by lower-case name and the body."""
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
    try:
        connection.request(method, target)
        answer = connection.getresponse()
        return answer.status, {name.lower(): value for name, value in answer.getheaders()}, answer.read()
    finally:
        connection.close()


# the switch


@pytest.mark.usefixtures('reader')
def test_the_pages_are_served_only_where_a_folder_is_given(pages: Path) -> None:
    """Given the service without `pages`, then the addresses of the pages and their files are `unknown-route`; with a
    built folder, the same addresses answer."""
    addresses = ['/', PAGE, '/favicon.svg', '/_app/version.json']

    with TestClient(create_app(), follow_redirects=False) as without:
        for path in addresses:
            _ = assert_problem(get(without, path), '/problems/unknown-route')
    with TestClient(app_with(pages), follow_redirects=False) as with_pages:
        assert [get(with_pages, path).status_code for path in addresses] == [200] * len(addresses)


def test_the_api_answers_the_same_with_and_without_the_pages(loaded: State, pages: Path) -> None:
    """Given a loaded state, when the API's routes and its contract are read from the service with pages and without,
    then status, body and headers are the same, `traceparent` apart."""
    del loaded
    paths = ['/openapi.json', '/platform/states', '/terminology', concept_path('C12578'), '/terminology/ncit@26.09d']

    def answers(app_pages: Path | None) -> list[tuple[int, bytes, dict[str, str]]]:
        with TestClient(app_with(app_pages), follow_redirects=False) as running:
            found = [running.get(path, headers={'Origin': 'https://example.org'}) for path in paths]
        return [
            (answer.status_code, answer.content, {k: v for k, v in answer.headers.items() if k != 'traceparent'})
            for answer in found
        ]

    without = answers(None)

    assert [status for status, _, _ in without] == [200, 200, 200, 200, 404]
    assert answers(pages) == without


@pytest.mark.usefixtures('reader')
def test_the_command_serves_the_folder_it_is_given(pages: Path) -> None:
    """Given `oncospec serve --pages <dir>` with a relative folder, then the running service answers the shell and a
    file of that folder."""
    port = free_port()
    command = [sys.executable, '-c', 'from oncospec.cli import main; raise SystemExit(main())']
    command += ['serve', '--port', str(port), '--pages', pages.name]

    with serving_process(command, dict(os.environ), cwd=pages.parent):
        page = raw(port, 'GET', PAGE)
        file = raw(port, 'GET', '/_app/version.json')

    assert (page[0], page[2]) == (200, shell())
    assert (file[0], file[2]) == (200, ASSETS['_app/version.json'][0])


# the shell


@pytest.mark.usefixtures('reader')
@pytest.mark.parametrize('path', SHELL_PATHS)
def test_every_page_address_is_answered_with_the_shell(pages: Path, path: str) -> None:
    """Given `/`, or a path whose first part has the form `{terminology}@{version}`, whether or not such a thing
    exists and whatever its query, when it is read, then 200 with the bytes of `index.html` as HTML."""
    with site(pages) as running:
        response = get(running, path)

    assert response.status_code == 200
    assert response.content == shell()
    assert response.headers['content-type'].lower() == 'text/html; charset=utf-8'


@pytest.mark.usefixtures('reader')
def test_head_of_a_page_or_file_is_the_get_without_its_body(pages: Path) -> None:
    """Given a page and a file, when each is asked by HEAD of a running server, then the status and the headers of
    GET, `Content-Length` included, and no body."""
    expected = {'/': shell(), PAGE: shell(), '/favicon.svg': ASSETS['favicon.svg'][0]}

    with serving(app_with(pages)) as port:
        for path, content in expected.items():
            status, headers, body = raw(port, 'HEAD', path)
            _, read, _ = raw(port, 'GET', path)

            assert (status, body) == (200, b''), path
            assert headers['content-length'] == str(len(content)), path
            for name in ('content-type', 'etag', 'cache-control', 'x-content-type-options'):
                assert headers[name] == read[name], (path, name)
            assert headers.get('content-security-policy') == read.get('content-security-policy'), path


@pytest.mark.usefixtures('reader')
def test_the_shell_is_answered_without_asking_the_store(pages: Path) -> None:
    """Given a running service, when pages are read, then no query is run; and when the store is then taken away, so
    that an API read is 503, the pages are answered as before. Queries of a server-side cursor are not counted."""
    proxy = Proxy(os.environ.get('PGHOST', 'localhost'), int(os.environ.get('PGPORT', '5432')))
    try:
        with pytest.MonkeyPatch.context() as patch:  # undone before the fixtures drop their role and database
            patch.setenv('PGHOST', '127.0.0.1')
            patch.setenv('PGPORT', str(proxy.port))
            with TestClient(app_with(pages), follow_redirects=False) as running:
                queries = rows_read(patch)
                up = [get(running, path) for path in SHELL_PATHS]
                asked = len(queries)
                proxy.close()
                _ = assert_problem(running.get('/platform/states'), '/problems/store-unavailable')
                away = [get(running, path) for path in SHELL_PATHS]
    finally:
        proxy.close()

    assert asked == 0
    for response in up + away:
        assert (response.status_code, response.content) == (200, shell())


# what stays the API's


@pytest.mark.usefixtures('reader')
@pytest.mark.parametrize('path', NOT_PAGES)
def test_a_path_that_is_no_page_and_no_file_stays_an_unknown_route(pages: Path, path: str) -> None:
    """Given the pages, when a path is read that is neither a page's address nor a file of one, then the problem
    `unknown-route`."""
    with site(pages) as running:
        _ = assert_problem(get(running, path), '/problems/unknown-route')


@pytest.mark.usefixtures('reader')
@pytest.mark.parametrize('method', ['POST', 'PUT', 'DELETE'])
@pytest.mark.parametrize('path', ['/', PAGE, '/favicon.svg', '/_app/version.json'])
def test_a_page_or_file_is_only_read(pages: Path, method: str, path: str) -> None:
    """Given a page or a file, when another method than GET or HEAD is used, then `method-not-allowed` with the
    `Allow` the service gives on a read of the API."""
    with site(pages) as running:
        response = running.request(method, path)
        elsewhere = running.request(method, '/platform/limits').headers['allow']

    _ = assert_problem(response, '/problems/method-not-allowed')
    assert sorted(response.headers['allow'].split(', ')) == sorted(elsewhere.split(', '))


# the files


@pytest.mark.usefixtures('reader')
@pytest.mark.parametrize('name', ASSETS)
def test_a_built_file_is_served_byte_for_byte_with_its_media_type(pages: Path, name: str) -> None:
    """Given a file below `_app/`, or `favicon.svg`, when it is read, then its bytes and its media type."""
    content, media_type = ASSETS[name]

    with site(pages) as running:
        response = running.get(f'/{name}')

    assert response.status_code == 200
    assert response.content == content
    assert response.headers['content-type'].split(';')[0] == media_type


@pytest.mark.usefixtures('reader')
def test_a_built_file_of_an_unknown_kind_is_served_as_plain_bytes(pages: Path) -> None:
    """Given a file below `_app/` whose name says no media type, such as a source map, when it is read, then its
    bytes as `application/octet-stream`."""
    name, content = '_app/immutable/entry/start.C2EVYGvs.js.map', b'{"version":3}'
    _ = (pages / name).write_bytes(content)

    with site(pages) as running:
        response = running.get(f'/{name}')

    assert (response.status_code, response.content) == (200, content)
    assert response.headers['content-type'] == 'application/octet-stream'


@pytest.mark.usefixtures('reader')
@pytest.mark.parametrize(
    'target',
    [
        '/../secret.txt',
        '/%2e%2e/secret.txt',
        '/_app/../../secret.txt',
        '/_app/immutable/../../../secret.txt',
        '/_app/%2e%2e/%2e%2e/secret.txt',
        '/_app/..%2F..%2Fsecret.txt',
        '/_app/%2e%2e%2f%2e%2e%2fsecret.txt',
        '/_app/..\\..\\secret.txt',
        '/_app/..%5C..%5Csecret.txt',
        '/_app/{absolute}',
        '/_app/%2F{absolute}',
    ],
)
def test_nothing_outside_the_folder_is_served(pages: Path, target: str) -> None:
    """Given a file beside the folder, when a running server is asked for it by dot segments, plain or encoded, by
    encoded slashes, by backslashes or by its absolute path, then `unknown-route` and nothing of the file."""
    secret = pages.parent / 'secret.txt'
    _ = secret.write_bytes(SECRET)

    with serving(app_with(pages)) as port:
        status, headers, body = raw(port, 'GET', target.format(absolute=secret))

    assert SECRET not in body
    assert status == 404
    assert headers['content-type'] == 'application/problem+json'
    assert json.loads(body)['type'] == '/problems/unknown-route'


# the headers


@pytest.mark.usefixtures('reader')
@pytest.mark.parametrize('policy', [POLICY, OTHER_POLICY], ids=['as built', 'another'])
def test_the_shells_policy_header_is_the_pages_own_policy_and_no_framing(tmp_path: Path, policy: str) -> None:
    """Given the policy in the `<meta>` of `index.html`, when a page is read, then one `Content-Security-Policy`
    header holds its directives and `frame-ancestors 'none'`, and nothing else."""
    folder = built(tmp_path / 'pages', shell(policy))

    with TestClient(app_with(folder), follow_redirects=False) as running:
        answers = [get(running, '/'), get(running, PAGE)]

    for response in answers:
        headers = response.headers.get_list('content-security-policy')
        assert len(headers) == 1
        assert directives(headers[0]) == directives(policy) | {'frame-ancestors': ["'none'"]}


@pytest.mark.usefixtures('reader')
@pytest.mark.parametrize(
    ('path', 'lifetime'),
    [
        ('/', 'no-cache'),
        (PAGE, 'no-cache'),
        ('/favicon.svg', 'no-cache'),
        ('/_app/version.json', 'no-cache'),
        ('/_app/immutable/entry/start.C2EVYGvs.js', 'public, max-age=31536000, immutable'),
        ('/_app/immutable/assets/0.UvsfbNRW.css', 'public, max-age=31536000, immutable'),
    ],
)
def test_a_page_or_file_is_cached_revalidated_and_not_shared_across_origins(
    pages: Path, path: str, lifetime: str
) -> None:
    """Given a page or a file, when another origin reads it, then `nosniff`, its cache lifetime, a strong `ETag` and
    no `Access-Control-Allow-Origin`; a matching `If-None-Match` is 304 without a body, another tag the answer."""
    origin = 'https://example.org'

    with site(pages) as running:
        answer = get(running, path, Origin=origin)
        tag = answer.headers.get('etag', '')
        same = get(running, path, Origin=origin, **{'If-None-Match': tag})
        other = get(running, path, **{'If-None-Match': '"other"'})

    assert answer.status_code == 200
    assert tag.startswith('"'), f'no strong ETag: {tag!r}'
    assert tag.endswith('"')
    assert answer.headers.get('x-content-type-options') == 'nosniff'
    assert answer.headers.get('cache-control') == lifetime
    assert (same.status_code, same.content) == (304, b'')
    assert (same.headers.get('etag'), same.headers.get('cache-control')) == (tag, lifetime)
    assert (other.status_code, other.content) == (200, answer.content)
    assert 'access-control-allow-origin' not in answer.headers
    assert 'access-control-allow-origin' not in same.headers


@pytest.mark.usefixtures('reader')
def test_a_changed_build_has_new_tags(tmp_path: Path) -> None:
    """Given the tags of one build's shell and favicon, when a service is started on a build whose files differ, then
    the old tags do not match: the new bytes are answered."""
    first, second = built(tmp_path / 'first'), built(tmp_path / 'second', shell(OTHER_POLICY))
    changed = (second / 'favicon.svg').read_bytes() + b'<!-- 2 -->\n'
    _ = (second / 'favicon.svg').write_bytes(changed)
    with TestClient(app_with(first)) as running:
        tags = {path: get(running, path).headers['etag'] for path in ('/', '/favicon.svg')}

    with TestClient(app_with(second)) as running:
        answers = [get(running, path, **{'If-None-Match': tag}) for path, tag in tags.items()]

    assert [(answer.status_code, answer.content) for answer in answers] == [(200, shell(OTHER_POLICY)), (200, changed)]


# read once


@pytest.mark.usefixtures('reader')
def test_the_folder_is_read_once_at_start(pages: Path) -> None:
    """Given a running service, when files of its folder are then changed, removed or added, then every address is
    answered as before, and the added file is no route."""
    paths = ['/', *(f'/{name}' for name in ASSETS)]

    with site(pages) as running:

        def answers() -> list[tuple[int, bytes, str | None]]:
            found = [running.get(path) for path in paths]
            return [(a.status_code, a.content, a.headers.get('content-security-policy')) for a in found]

        before = answers()
        assert [status for status, _, _ in before] == [200] * len(paths)

        _ = (pages / 'index.html').write_bytes(shell(OTHER_POLICY))
        _ = (pages / 'favicon.svg').write_bytes(b'changed')
        _ = (pages / '_app/version.json').write_bytes(b'{}')
        (pages / '_app/immutable/entry/start.C2EVYGvs.js').unlink()
        _ = (pages / '_app/immutable/entry/later.js').write_bytes(b'later')

        assert answers() == before
        _ = assert_problem(running.get('/_app/immutable/entry/later.js'), '/problems/unknown-route')


# refused at start


def serve_command(monkeypatch: pytest.MonkeyPatch, folder: Path) -> tuple[int | str | None, list[object]]:
    """`oncospec serve --pages <folder>` with uvicorn's `run` replaced, so that a folder that is not refused ends the
    command instead of serving for ever: the exit status, and the apps it would have served."""
    served: list[object] = []

    def run(app: object, **_options: object) -> None:
        served.append(app)

    monkeypatch.setattr(uvicorn, 'run', run)
    try:
        return main(['serve', '--pages', str(folder)]), served
    except SystemExit as exited:  # the parser's own exit
        return exited.code, served


def assert_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], folder: Path, *named: str
) -> None:
    """The command exits 1 without serving, with one line on stderr that names the folder and `named`."""
    status, served = serve_command(monkeypatch, folder)
    lines = capsys.readouterr().err.splitlines()

    assert (status, served) == (1, []), lines
    assert len(lines) == 1, lines
    for name in (str(folder), *named):
        assert name.lower() in lines[0].lower()


@pytest.mark.usefixtures('reader')
def test_a_folder_that_does_not_exist_is_refused_at_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given `--pages` naming no folder, then the command refuses to start."""
    assert_refused(monkeypatch, capsys, tmp_path / 'nowhere')


@pytest.mark.usefixtures('reader')
def test_a_folder_without_the_shell_is_refused_at_start(
    pages: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given a folder without `index.html`, then the command refuses to start and names the file."""
    (pages / 'index.html').unlink()

    assert_refused(monkeypatch, capsys, pages, 'index.html')


@pytest.mark.usefixtures('reader')
@pytest.mark.parametrize(
    ('policy', 'named'),
    [
        (None, 'policy'),
        ("default-src 'self'; script-src 'self' 'unsafe-inline'", 'unsafe-inline'),
        ("default-src 'self'; script-src 'self'; script-src-elem 'self' 'unsafe-inline'", 'unsafe-inline'),
        ("default-src 'self'; script-src 'self'; script-src-attr 'unsafe-inline'", 'unsafe-inline'),
        ("default-src 'self'; style-src 'self'", 'script-src'),
        ("default-src 'self'; script-src *", '*'),
        ("default-src 'self'; script-src 'self' data:", 'data:'),
        ("default-src 'self'; script-src 'self' 'unsafe-eval'", 'unsafe-eval'),
        ("default-src 'self'; script-src 'self'; script-src-elem https://cdn.example.org", 'https://cdn.example.org'),
        ("default-src 'self'; script-src 'self' 'nonce-c2VjcmV0'", 'nonce-'),
        ("default-src 'self'; script-src 'self' 'strict-dynamic'", 'strict-dynamic'),
        ("default-src 'self'; script-src 'self' 'sha256-'", 'sha256-'),
        ("default-src 'self'; script-src 'self' 'sha256-\u00f6'", 'ASCII'),
    ],
    ids=[
        *('no policy', 'inline scripts', 'inline script elements', 'inline handlers', 'no script-src'),
        *('any origin', 'data addresses', 'eval', 'another origin for elements', 'a nonce anyone can read'),
        *('what a trusted script loads', 'a hash without a value', 'a letter no header can hold'),
    ],
)
def test_a_shell_without_a_policy_that_holds_scripts_is_refused_at_start(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    policy: str | None,
    named: str,
) -> None:
    """Given an `index.html` with no policy, or one that lets in scripts other than the service's own files and the
    hashed one of the shell, or cannot be sent as a header, then the command refuses to start and says which."""
    folder = built(tmp_path / 'pages', shell(policy))

    assert_refused(monkeypatch, capsys, folder, 'index.html', named)


@pytest.mark.usefixtures('reader')
@pytest.mark.parametrize(
    ('link', 'target'),
    [
        ('_app/immutable/entry/leak.js', 'outside/secret.txt'),
        ('_app/immutable/leaked', 'outside'),
        ('favicon.svg', 'outside/secret.txt'),
        ('index.html', 'outside/index.html'),
    ],
    ids=['a file below _app', 'a directory below _app', 'the favicon', 'the shell'],
)
def test_a_folder_with_a_link_that_leaves_it_is_refused_at_start(
    pages: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    link: str,
    target: str,
) -> None:
    """Given a symbolic link in the folder that leads outside it, then the command refuses to start and names it."""
    outside = pages.parent / 'outside'
    outside.mkdir()
    _ = (outside / 'secret.txt').write_bytes(SECRET)
    _ = (outside / 'index.html').write_bytes(shell())
    (pages / link).unlink(missing_ok=True)
    (pages / link).symlink_to(pages.parent / target)

    assert_refused(monkeypatch, capsys, pages, link.rsplit('/', 1)[-1])


@pytest.mark.usefixtures('reader')
def test_a_shell_that_is_not_utf_8_is_refused_at_start(
    pages: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given an `index.html` whose bytes are not UTF-8, then the command refuses to start and names the file."""
    _ = (pages / 'index.html').write_bytes(shell().replace('\u00b7'.encode(), b'\xff'))

    assert_refused(monkeypatch, capsys, pages, 'index.html')


@pytest.mark.usefixtures('reader')
@pytest.mark.parametrize('name', ['{x:path}', '{x:nope}.js'])
def test_a_file_whose_name_would_be_read_as_a_pattern_is_refused_at_start(
    pages: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    """Given a file below `_app/` with braces in its name, which the router would take for a pattern that answers other
    paths, then the command refuses to start and names it."""
    _ = (pages / '_app' / name).write_bytes(SECRET)

    assert_refused(monkeypatch, capsys, pages, name)


@pytest.mark.usefixtures('reader')
def test_a_policy_over_several_lines_goes_out_as_one_and_no_frame_directive_of_its_own_counts(pages: Path) -> None:
    """Given a shell whose policy is written over two lines and allows framing, then the header is one line, and its
    first `frame-ancestors`, the one browsers follow, is `'none'`."""
    _ = (pages / 'index.html').write_bytes(shell("default-src 'none';\n  script-src 'self'; frame-ancestors *"))

    with TestClient(app_with(pages), follow_redirects=False) as client:
        policy = client.get('/').headers['content-security-policy']

    assert '\n' not in policy
    framing = [part.strip() for part in policy.split(';') if part.strip().startswith('frame-ancestors')]
    assert framing[0] == "frame-ancestors 'none'"


@pytest.mark.usefixtures('reader')
def test_a_folder_given_by_a_link_is_served(pages: Path) -> None:
    """Given `pages` as a symbolic link to a built folder, then its shell and files are served: the refusal of links is
    for those inside the folder that leave it."""
    link = pages.parent / 'current'
    link.symlink_to(pages)

    with TestClient(app_with(link), follow_redirects=False) as running:
        answers = [running.get('/'), running.get('/_app/version.json')]

    assert [(a.status_code, a.content) for a in answers] == [(200, shell()), (200, ASSETS['_app/version.json'][0])]
