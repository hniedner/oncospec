"""Reading a source file: what the NCIt and caDSR builders share.

A source must be a regular file: a FIFO, a device or a directory is refused before a byte is read (a FIFO is opened
without waiting for a writer). A zip must begin with its first member's local header (or its end, in a zip of none),
with no bytes before it, another zip included. An XML document is read as UTF-8 only: one that declares another
encoding, or begins with anything but `<` or holds a NUL byte (a byte order mark, UTF-16 or UTF-32), is refused, and
so is any document type declaration, since one can give attributes defaults and declare entities the parser would add
to the content. A refusal quotes at most `MAX_QUOTED` characters of a value the source holds.
"""

import hashlib
import os
import re
import stat
from typing import TYPE_CHECKING
from typing import Final
from xml.etree.ElementTree import ParseError

from defusedxml import DefusedXmlException
from defusedxml import ElementTree

from oncospec.states import BuildError

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from io import BufferedReader
    from pathlib import Path
    from typing import IO
    from xml.etree.ElementTree import Element
    import zipfile

    from _typeshed import SupportsRead

MAX_QUOTED: Final = 200
"""The most characters of a source's value a refusal quotes."""
# The signatures a zip begins with when nothing comes before it: a member's local header, or, in a zip of no member,
# the end of its central directory.
_ZIP_STARTS: Final = (b'PK\x03\x04', b'PK\x05\x06')
_HEAD: Final = 1024  # the bytes read for the XML declaration, which must end within them
_DECLARATION: Final = re.compile(
    rb'<\?xml\s+version\s*=\s*(["\'])[^"\']*\1(?:\s+encoding\s*=\s*(["\'])([^"\']*)\2)?'
    + rb'(?:\s+standalone\s*=\s*(["\'])(?:yes|no)\4)?\s*\?>'
)


def open_regular(path: Path) -> BufferedReader:
    """`path` open for reading, if it is a regular file; else BuildError, before a byte is read."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError as error:
        raise BuildError(f'{path}: {error.strerror}') from error
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise BuildError(f'{path}: not a regular file')
    os.set_blocking(descriptor, True)
    return os.fdopen(descriptor, 'rb')


def check_zip_start(handle: IO[bytes], name: str) -> None:
    """Refuse a zip with bytes before its first member (or its end, in a zip of none); `handle` is left at its start.
    This is the early refusal, before zipfile reads anything; the guard is `check_zip_members`, which refuses such a
    zip on its own."""
    if handle.read(4) not in _ZIP_STARTS:
        raise BuildError(f'{name}: does not begin with a zip member (bytes before its first local header, or no zip)')
    _ = handle.seek(0)


def check_zip_members(archive: zipfile.ZipFile, name: str) -> None:
    """Refuse a zip whose first member does not start at its first byte: zipfile reads members by the last central
    directory and skips whatever stands before them, another whole zip included."""
    first = min((info.header_offset for info in archive.infolist()), default=0)
    if first:
        raise BuildError(f'{name}: {first} bytes stand before its first member')


def check_declaration(handle: IO[bytes], name: str) -> None:
    """Refuse a document not read as UTF-8: an XML declaration of another encoding, or a first byte other than `<`.
    `handle` is left at its start."""
    head = handle.read(_HEAD)
    _ = handle.seek(0)
    if not head.startswith(b'<') or b'\x00' in head:
        raise BuildError(
            f'{name}: does not begin with "<"; only a document in UTF-8, without a byte order mark, is read'
        )
    if re.match(rb'<\?xml\s', head) is None:
        return
    declared = _DECLARATION.match(head)
    if declared is None:
        raise BuildError(f'{name}: an XML declaration that does not end within its first {_HEAD} bytes as one does')
    encoding = (declared[3] or b'utf-8').decode('ascii', errors='replace')
    if encoding.casefold() != 'utf-8':
        raise BuildError(f'{name}: declares the encoding {quoted(encoding)}; only UTF-8 is read')


def events(handle: SupportsRead[bytes]) -> Iterator[tuple[str, Element]]:
    """The start and end events of the document in `handle`; a document type declaration or an entity raises
    `DefusedXmlException`."""
    return ElementTree.iterparse(handle, events=('start', 'end'), forbid_dtd=True)


def read_xml[T](path: Path, read: Callable[[IO[bytes]], T], what: str) -> tuple[T, dict[str, object]]:
    """What `read` makes of the XML document `path`, and the document's name, size and SHA-256 as read: one open
    file, its declaration checked, parsed, then hashed. `what` names the document in a refusal."""
    try:
        with open_regular(path) as handle:
            check_declaration(handle, path.name)
            result = read(handle)
            _ = handle.seek(0)
            digest = hashlib.file_digest(handle, 'sha256').hexdigest()
            return result, {'name': path.name, 'bytes': handle.tell(), 'sha256': digest}
    except (ParseError, DefusedXmlException) as error:
        raise BuildError(f'{path.name}: not a well-formed {what}: {error}') from error
    except OSError as error:
        raise BuildError(f'{path.name}: {error.strerror or error}') from error


def quoted(text: str) -> str:
    """`text` as a refusal quotes it: its repr, cut after `MAX_QUOTED` characters with its length named."""
    if len(text) <= MAX_QUOTED:
        return repr(text)
    return f'{text[:MAX_QUOTED]!r}… ({len(text)} characters)'


def cut(text: str) -> str:
    """`text` as a refusal writes it bare: cut after `MAX_QUOTED` characters with its length named."""
    return text if len(text) <= MAX_QUOTED else f'{text[:MAX_QUOTED]}… ({len(text)} characters)'
