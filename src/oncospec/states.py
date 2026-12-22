"""Writing a content state: what the NCIt and caDSR builders share.

A state is written into a temporary sibling of its directory and renamed into place, so a failed build leaves
nothing; the directory must not exist or be empty, since a built state is never changed. Each file is JSON lines,
compact, UTF-8 and ended by a line feed, and its SHA-256 is that of the bytes written.
"""

from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Generator
    from collections.abc import Iterable


class BuildError(Exception):
    """The source cannot be built faithfully; the message says why and where."""


def check_target(state_dir: Path) -> None:
    """Refuse a state directory that is a file or holds anything."""
    if state_dir.exists() and not state_dir.is_dir():
        raise BuildError(f'{state_dir} is not a directory')
    if state_dir.exists() and any(state_dir.iterdir()):
        raise BuildError(f'{state_dir} is not empty: a built state is never changed')


def json_line(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8')


def write_lines(path: Path, lines: Iterable[bytes]) -> str:
    """Write `lines` to a new file at `path`; the SHA-256 of the bytes written."""
    digest = hashlib.sha256()
    with path.open('xb') as file:
        for line in lines:
            _ = file.write(line)
            digest.update(line)
    return digest.hexdigest()


@contextmanager
def publishing(state_dir: Path) -> Generator[Path]:
    """A temporary directory beside `state_dir` to write the state into; renamed to `state_dir` when the block ends,
    removed when it raises."""
    state_dir.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=f'.{state_dir.name}.', dir=state_dir.parent))
    try:
        yield temporary
        _ = temporary.replace(state_dir)
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
