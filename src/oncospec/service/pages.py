"""The web pages' built files, served beside the API when `oncospec serve --pages <dir>` asks for them (#114;
docs/CONCEPT-PAGE.md, Addresses and Safety).

A page is one built shell, `index.html`, which reads the address in the browser: the service gives it for `/` and for
every path whose first part has the form `{terminology}@{version}`, also for a code or a release that does not exist.
The files below `_app/` and `favicon.svg` are served by their own paths, and nothing else of the folder is. The folder
is read once, when the app is made, so no request opens a file. A page answers no terminology content and is no part of
the contract: what it shows it asks of the API.
"""

from dataclasses import dataclass
from html.parser import HTMLParser
import mimetypes
import re
from typing import TYPE_CHECKING
from typing import Final
from typing import final
from typing import override

from fastapi.responses import Response
from starlette.convertors import Convertor
from starlette.convertors import register_url_convertor

from oncospec.contract import max_length
from oncospec.contract import pattern
from oncospec.service.answers import tagged_answer
from oncospec.service.reads import ServiceError

if TYPE_CHECKING:
    from pathlib import Path

    from fastapi import FastAPI
    from fastapi import Request

_SHELL: Final = 'index.html'
_FRAMED: Final = "frame-ancestors 'none'"  # counts only in a header; first, since the first of two is followed
_SCRIPTS: Final = re.compile(r"'self'|'none'|'sha(?:256|384|512)-[a-z0-9+/_-]+={0,2}'")
"""The sources a script may have: the service's own files, and what the shell's policy names by its hash."""
_HASHED: Final = '_app/immutable/'  # the web build names these files by their content
_METHODS: Final = ['GET', 'HEAD']
_TYPES: Final = mimetypes.MimeTypes()  # Python's own table, not the machine's


@final
class _Address(Convertor[str]):
    """A page's path after its first slash: `{t}@{v}` by the contract's patterns and lengths, then parts that are not
    empty."""

    regex = (
        rf'(?=[^/@]{{1,{max_length("terminology")}}}@[^/]{{1,{max_length("version")}}}(?:/|$))'
        rf'{pattern("terminology").strip("^$")}@{pattern("version").strip("^$")}(?:/[^/]+)*'
    )

    @override
    def convert(self, value: str) -> str:
        return value

    @override
    def to_string(self, value: str) -> str:
        return value


@dataclass(frozen=True)
class _File:
    """A file as it is served: its bytes, its media type and its headers."""

    content: bytes
    media_type: str
    headers: dict[str, str]

    async def answer(self, request: Request) -> Response:
        return tagged_answer(request, Response(self.content, media_type=self.media_type), dict(self.headers))


class _Policy(HTMLParser):
    """The content of the shell's `<meta http-equiv="content-security-policy">`, if it has one."""

    def __init__(self) -> None:
        super().__init__()
        self.found: str | None = None

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        held = dict(attrs)
        if tag == 'meta' and (held.get('http-equiv') or '').lower() == 'content-security-policy':
            self.found = held.get('content')


def add_pages(app: FastAPI, folder: Path) -> None:
    """The routes of the built pages in `folder`; ServiceError where it is no such folder, or its policy or a link in it
    would let in what the pages must not."""
    shell = _shell(folder)
    register_url_convertor('page', _Address())
    for path in ('/', '/{address:page}'):
        app.add_route(path, shell.answer, methods=_METHODS)
    for name, file in _files(folder).items():
        app.add_route(f'/{name}', file.answer, methods=_METHODS)


def _shell(folder: Path) -> _File:
    try:
        content = (folder / _SHELL).read_bytes()
        text = content.decode()
    except OSError as error:
        raise ServiceError(f'{folder}: no {_SHELL} to read there; build the pages first') from error
    except UnicodeDecodeError as error:
        raise ServiceError(f'{folder}: {_SHELL} is not UTF-8') from error
    parser = _Policy()
    parser.feed(text)
    policy = ' '.join((parser.found or '').split())
    if fault := _policy_fault(policy):
        raise ServiceError(f'{folder}: the policy in {_SHELL} {fault}')
    return _File(content, 'text/html', {'Content-Security-Policy': f'{_FRAMED}; {policy}', **_headers(_SHELL)})


def _policy_fault(policy: str) -> str | None:
    """Why the policy may let in a script that is neither a file of the service nor hashed, or cannot be sent."""
    if not policy.isascii():
        return 'is not ASCII, as a header must be'
    directives = [part.lower().split() for part in policy.split(';') if part.strip()]
    if 'script-src' not in [name for name, *_ in directives]:
        return 'has no script-src'
    sources = [source for name, *listed in directives if name.startswith('script-src') for source in listed]
    refused = [source for source in sources if not _SCRIPTS.fullmatch(source)]
    return f'lets in scripts by {refused[0]}' if refused else None


def _headers(name: str) -> dict[str, str]:
    lifetime = 'public, max-age=31536000, immutable' if name.startswith(_HASHED) else 'no-cache'
    return {'Cache-Control': lifetime, 'X-Content-Type-Options': 'nosniff'}


def _files(folder: Path) -> dict[str, _File]:
    """The served files by their path in the folder. A link that leaves the folder is refused, wherever it stands."""
    root = folder.resolve()
    found: dict[str, _File] = {}
    for path in sorted(folder.rglob('*')):
        name = path.relative_to(folder).as_posix()
        if not path.resolve().is_relative_to(root):
            raise ServiceError(f'{folder}: {name} is a link out of the folder')
        if path.is_file() and (name == 'favicon.svg' or name.startswith('_app/')):
            if '{' in name or '}' in name:  # the router would read a pattern, which answers other paths too
                raise ServiceError(f'{folder}: {name} has a brace in its name')
            media_type = _TYPES.guess_type(name)[0] or 'application/octet-stream'
            found[name] = _File(path.read_bytes(), media_type, _headers(name))
    return found
