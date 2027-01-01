# pyright: reportAny=false
"""Helpers for the tests of the search by words and by meaning (S1): a model of their own, two synthetic releases, the
index of a loaded one, and a relay to PostgreSQL that can fail the search's connections alone.

The model is small enough to work out every answer by hand. A word of `_AXES` stands for one direction, a word `n<k>`
for the direction `k` half degrees from that of `pole`, and a text without any such word for a direction of its own. So
two texts are near exactly where their words say so, whatever letters they share: `tumour` is nearest to `neoplasm`.

`MAIN` is loaded as 26.09d, `SMALL` as the synthetic version. No concept of them has a real NCIt meaning.
"""

from contextlib import contextmanager
from contextlib import suppress
import math
import os
import socket
import struct
import threading
from typing import TYPE_CHECKING
from typing import Final
from typing import final
from typing import override
from urllib.parse import quote

from terminology_semantic_index.embeddings import EmbeddingProvider

from oncospec import meaning
from oncospec.connections import Connections
from tests.ncit_support import DEPRECATED
from tests.ncit_support import STATUS_LIST
from tests.ncit_support import association
from tests.ncit_support import build_document
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import parent
from tests.service_support import Proxy
from tests.store_support import FIXTURE_VERSION
from tests.store_support import SYNTHETIC_VERSION

if TYPE_CHECKING:
    from collections.abc import Generator
    from collections.abc import Iterable
    from collections.abc import Sequence
    from pathlib import Path

    from tests.store_support import Database

PATIENCE: Final = 30.0
"""The longest any wait here lasts; no passing test reaches it."""

_AXES: Final = {
    'neoplasm': 0,
    'tumour': 0,
    'heart': 1,
    'liver': 2,
    'kidney': 3,
    'lung': 4,
    'bone': 5,
    'skin': 6,
    'brain': 7,
    'eye': 8,
    'spleen': 9,
}
_OTHER: Final = 10
_POLE: Final = 11
_DIMENSIONS: Final = 13


def _directions(word: str) -> list[tuple[int, float]]:
    if word == 'pole':
        return [(_POLE, 1.0)]
    if word.startswith('n') and word[1:].isdigit():
        angle = math.radians(int(word[1:]) / 2)
        return [(_POLE, math.cos(angle)), (_POLE + 1, math.sin(angle))]
    return [(_AXES[word], 1.0)] if word in _AXES else []


def _vector(text: str) -> list[float]:
    vector = [0.0] * _DIMENSIONS
    for word in text.lower().split():
        for axis, weight in _directions(word):
            vector[axis] += weight
    if not any(vector):
        vector[_OTHER] = 1
    length = math.hypot(*vector)
    return [value / length for value in vector]


@final
class WordModel(EmbeddingProvider):
    """The model. A test can hold its searches (`holding`): each has then begun and does not end until released."""

    def __init__(self, revision: str = 'r1', name: str = 'words') -> None:
        self.name: str = 'test'
        self.model: str = name
        self.revision: str | None = revision
        self.began = 0
        self.running = 0
        self.most = 0
        self._change: Final = threading.Condition()
        self._open: Final = threading.Event()
        self._open.set()

    @override
    def embed(self, texts: Iterable[str]) -> Sequence[Sequence[float]]:
        return [_vector(text) for text in texts]

    @override
    def embed_query(self, text: str) -> Sequence[float]:
        with self._change:
            self.began += 1
            self.running += 1
            self.most = max(self.most, self.running)
            self._change.notify_all()
        try:
            assert self._open.wait(PATIENCE), 'a held search was never released'
            return _vector(text)
        finally:
            with self._change:
                self.running -= 1
                self._change.notify_all()

    def wait_began(self, count: int) -> bool:
        with self._change:
            return self._change.wait_for(lambda: self.began >= count, PATIENCE)

    def wait_idle(self) -> bool:
        with self._change:
            return self._change.wait_for(lambda: not self.running, PATIENCE)

    def release(self) -> None:
        self._open.set()

    @contextmanager
    def holding(self) -> Generator[None]:
        """Every search held until released; all are released when the block ends."""
        self._open.clear()
        try:
            yield
        finally:
            self.release()


# --- the releases ---


def _concept(code: str, preferred: str, *lines: str, **others: str) -> str:
    """A class named `preferred`, with `P90`, `P97` and `P325` given by name."""
    texts = f'<P108>{preferred}</P108>' + ''.join(f'<{key}>{value}</{key}>' for key, value in others.items())
    return klass(code, texts, *lines)


LONG_DEFINITION: Final = 'A spleen &amp; more:  two blanks,\na new line, Ménière, <b>. ' + 'filler ' * 700 + 'end.'
"""Written into the release as XML; `LONG_TEXT` is what a reader of it gets."""
LONG_TEXT: Final = LONG_DEFINITION.replace('&amp;', '&').replace(' <b>.', ' .')
STEPS: Final = 103
"""The concepts of `MAIN` that stand ever farther from `pole`: more than a search offers."""
NEAREST_STEPS: Final = [f'C{600 - step}' for step in range(1, STEPS + 1)]
"""Their codes, nearest first: the order of the codes is the opposite, so the two cannot be mistaken."""
SMALL_STEPS: Final = 39
SMALL_NEAREST: Final = NEAREST_STEPS[:SMALL_STEPS]
"""The same in `SMALL`, which holds them and one more concept: 40 in all, two full pages."""


def _steps(number: int) -> list[str]:
    return [_concept(f'C{600 - step}', f'step n{step}') for step in range(1, number + 1)]


def _main() -> str:
    return ''.join(
        [
            _concept('C1', 'neoplasm', '<P106>Neoplastic Process</P106>'),
            _concept('C2', 'plain two', parent('C1')),
            _concept('C4', 'plain four', P97='a swelling of no kind'),
            _concept('C11', 'heart'),
            _concept('C12', 'plain twelve', P90='liver'),
            _concept('C13', 'plain thirteen', P97='kidney is filtering'),
            _concept('C14', 'plain fourteen', P325='lung breathes'),
            _concept('C15', 'bone', P90='bone'),
            _concept('C16', 'plain sixteen', P90='skin', P97='skin'),
            _concept('C17', 'plain seventeen', P97='brain', P325='brain'),
            _concept('C18', 'eye', '<P310>Retired_Concept</P310>', DEPRECATED),
            _concept('C19', 'plain nineteen', P97=LONG_DEFINITION.replace('<b>', '')),
            klass('C20'),  # no name and no definition: nothing of it can be searched
            *_steps(STEPS),
        ]
    )


def _small() -> str:
    return ''.join([_concept('C1', 'neoplasm'), *_steps(SMALL_STEPS)])


def build_release(directory: Path, body: str, version: str) -> Path:
    """Build a release of `version` holding the classes `body` into a state directory below `directory`."""
    directory.mkdir(parents=True)
    names = (('P108', 'Preferred_Name'), ('P90', 'FULL_SYN'), ('P97', 'DEFINITION'), ('P325', 'ALT_DEFINITION'))
    declared = STATUS_LIST + ''.join(association(code, label) for code, label in names)
    declared += association('P310', 'Concept_Status') + association('P106', 'Semantic_Type')
    return build_document(directory, document(declared + body, version=version))


def main_release(directory: Path) -> Path:
    return build_release(directory, _main(), FIXTURE_VERSION)


def small_release(directory: Path) -> Path:
    return build_release(directory, _small(), SYNTHETIC_VERSION)


def make_index(database: Database, state_dir: Path, model: EmbeddingProvider) -> None:
    """The index by meaning of the loaded state built in `state_dir`, made as the admin user."""
    state = database.run(lambda connection: meaning.prepared(connection, state_dir))
    user = os.environ['PGUSER']
    connections = Connections(user, os.environ.get('PGPASSWORD'), {})
    try:
        meaning.build(state_dir, state, model, meaning.tables_of(state.state, connections, user), lambda _done: None)
    finally:
        connections.close()


def meaning_schemas(database: Database) -> list[str]:
    query = r"select nspname from pg_namespace where nspname like 'meaning\_%' order by 1"
    return [row['nspname'] for row in database.run(lambda connection: connection.fetch(query))]


def semantic(text: str, release: str | None = None, cursor: str | None = None) -> str:
    """The search for `text`, written as the service writes `next`."""
    url = f'/semantic/search?q={quote(text, safe="")}&types=concept&mode=hybrid'
    url += '' if release is None else f'&terminology={release}'
    return url if cursor is None else f'{url}&cursor={cursor}'


# --- the relay ---


_PROTOCOL_3: Final = 3


def _startup(data: bytes) -> dict[str, str]:
    """The parameters of a PostgreSQL startup packet, {} for any other message."""
    if len(data) < 8 or struct.unpack('!IH', data[:6]) != (len(data), _PROTOCOL_3):
        return {}
    words = data[8:].split(b'\0')
    return {key.decode(): value.decode() for key, value in zip(words[::2], words[1::2], strict=False) if key}


def _cut(*ends: socket.socket) -> None:
    for end in ends:
        with suppress(OSError):
            end.shutdown(socket.SHUT_RDWR)


@final
class Relay(Proxy):
    """A `Proxy` that tells the search's connections from the reader's others by their startup packet (only they ask
    for `work_mem`), and can make the server silent on those alone."""

    def __init__(self) -> None:
        super().__init__(os.environ.get('PGHOST', 'localhost'), int(os.environ.get('PGPORT', '5432')))
        self.started: Final[list[dict[str, str]]] = []
        """The startup parameters of every connection, in order."""
        self._searching: Final[set[socket.socket]] = set()
        self._lost: Final[set[socket.socket]] = set()
        self._silent: Final = threading.Event()

    @override
    def _pipe(self, source: socket.socket, sink: socket.socket) -> None:
        with suppress(OSError):  # cut
            while data := source.recv(65536):
                self._forwarded(data, source, sink)
        _cut(source, sink)  # what one side closed, the other sees closed

    def _forwarded(self, data: bytes, source: socket.socket, sink: socket.socket) -> None:
        parameters = _startup(data)
        if parameters:
            self.started.append(parameters)
        if 'work_mem' in parameters:
            self._searching.update((source, sink))
        if self._silent.is_set() and source in self._searching:
            self._lost.update((source, sink))  # a connection that lost a message stays dead
        if source not in self._lost:
            sink.sendall(data)

    @property
    def searching(self) -> int:
        """The search connections opened so far."""
        return sum('work_mem' in parameters for parameters in self.started)

    def silence(self) -> None:
        self._silent.set()

    def speak(self) -> None:
        """New search connections work again; those that lost a message stay dead."""
        self._silent.clear()
