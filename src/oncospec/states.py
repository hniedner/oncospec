"""Writing a content state: what the NCIt and caDSR builders share.

A state is written into a temporary sibling of its directory and renamed into place, so a failed build leaves
nothing; the directory must not exist or be empty, since a built state is never changed, and may be neither a symbolic
link nor under a file. Each file is JSON lines,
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
    """Refuse a state directory that is a symbolic link, a file, under a file or a dangling symbolic link, inside a
    published state, or holds anything."""
    if state_dir.is_symlink():
        raise BuildError(f'{state_dir} is a symbolic link; a state is written into a directory of its own')
    dangling = next((path for path in state_dir.parents if path.is_symlink() and not path.exists()), None)
    if dangling is not None:
        raise BuildError(f'{state_dir} is under {dangling}, a symbolic link to nothing')
    existing = next((path for path in (state_dir, *state_dir.parents) if path.exists()), state_dir)
    if not existing.is_dir():
        where = '' if existing == state_dir else f' under {existing}, which'
        raise BuildError(f'{state_dir}{where} is not a directory')
    check_outside_states(state_dir)
    if existing == state_dir and any(state_dir.iterdir()):
        raise BuildError(f'{state_dir} is not empty: a built state is never changed')


def check_outside_states(state_dir: Path) -> None:
    """Refuse a state directory inside a published state (a directory holding `manifest.json`), by its real path, so
    that a symbolic link on the way does not hide one."""
    held = next((path for path in state_dir.resolve().parents if (path / 'manifest.json').exists()), None)
    if held is not None:
        rule = f'a directory holding {held / "manifest.json"} is taken as one'
        raise BuildError(f'{state_dir} is inside the published state {held}: a built state is never changed ({rule})')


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
        check_outside_states(state_dir)  # again at the rename: a state may have been published around it meanwhile
        _ = temporary.replace(state_dir)
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
