# pyright: reportAny=false, reportExplicitAny=false
"""`oncospec serve --meaning <folder>` in a process of its own that watches itself (tests/test_nothing_goes_out.py): it
starts, loads the model from the folder, answers one search by meaning, and writes the answer's status and every address
outside this machine that Python was asked to look up, to connect to or to send to, and every program it started.

What a library does without Python is not seen here; the test looks for what such a one leaves."""

import json
import os
from pathlib import Path
import sys
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast

if TYPE_CHECKING:
    from starlette.types import ASGIApp

CONTACTS: Final[list[str]] = []
_HERE: Final = {'localhost', '127.0.0.1', '::1', '', None, os.environ.get('PGHOST')}
_TO_A_HOST: Final = {'socket.getaddrinfo': 0, 'socket.gethostbyname': 0, 'socket.connect': 1, 'socket.sendto': 1}
_PROGRAMS: Final = {'subprocess.Popen', 'os.posix_spawn', 'os.exec', 'os.system'}


def watch(event: str, given: tuple[Any, ...]) -> None:
    """Note the event where it leaves this machine or this process. A path is the address of a socket in a file."""
    if event in _PROGRAMS:
        CONTACTS.append(f'{event} {given[0]}')
    elif event in _TO_A_HOST:
        asked: object = given[_TO_A_HOST[event]]
        if event.endswith(('connect', 'sendto')):
            asked = cast('tuple[object, ...]', asked)[0] if isinstance(asked, tuple) else None
        host = asked.decode() if isinstance(asked, bytes) else asked
        if host not in _HERE:
            CONTACTS.append(f'{event} {host}')


def main(folder: Path, files: dict[str, str]) -> None:
    """Serve with the model in `folder`, whose files have the SHA-256 `files`."""
    from fastapi.testclient import TestClient  # noqa: PLC0415 - watched from its import on, as all that follow
    import uvicorn  # noqa: PLC0415

    from oncospec import cli  # noqa: PLC0415
    from oncospec import model  # noqa: PLC0415

    def ask(app: ASGIApp, **_options: object) -> None:
        with TestClient(app, follow_redirects=False) as running:
            answer = running.get('/semantic/search?q=pole&types=concept&mode=hybrid')
        print(json.dumps({'status': answer.status_code, 'contacts': CONTACTS}))  # noqa: T201

    uvicorn.run = ask
    cast('dict[str, str]', model.SETTINGS.files).update(files)
    sys.exit(cli.main(['serve', '--meaning', str(folder)]))


if __name__ == '__main__':
    sys.addaudithook(watch)
    main(Path(sys.argv[1]), json.loads(sys.argv[2]))
