"""Behaviour of the whole service towards the rest of the world (#42): it sends nothing out. Whoever searches may type
what is nobody else's business, and a library can have habits of its own, as ONNX Runtime 1.32 has (THREATS.md).

The model is a network of four steps, written here by hand in ONNX's own format, so the real library runs."""

from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Whitespace

from oncospec import model
from tests import alone
from tests.meaning_support import main_release
from tests.meaning_support import make_index
from tests.store_support import load_current

if TYPE_CHECKING:
    from tests.service_support import Reader
    from tests.store_support import Database

_ROOT = Path(__file__).parents[1]


def _number(value: int) -> bytes:
    out = b''
    while value > 0x7F:
        out += bytes([value & 0x7F | 0x80])
        value >>= 7
    return out + bytes([value])


def _message(*fields: tuple[int, int | str | bytes]) -> bytes:
    """A message of Protocol Buffers: the number of each field and its value."""
    out = b''
    for field, value in fields:
        if isinstance(value, int):
            out += _number(field << 3) + _number(value)
        else:
            held = value.encode() if isinstance(value, str) else value
            out += _number(field << 3 | 2) + _number(len(held)) + held
    return out


def _step(kind: str, given: list[str], made: str, **options: int) -> tuple[int, bytes]:
    attributes = [(5, _message((1, name), (3, value), (20, 2))) for name, value in options.items()]
    return 1, _message(*[(1, name) for name in given], (2, made), (4, kind), *attributes)


def _named(name: str, kind: int, *sizes: str) -> bytes:
    shape = _message(*[(1, _message((2, size))) for size in sizes])
    return _message((1, name), (2, _message((1, _message((1, kind), (2, shape))))))


def _network() -> bytes:
    """For each token the numbers (its own number, 1), as a network with the inputs and the output of BERT's."""
    number, whole = 1, 7
    tokens = ['input_ids', 'attention_mask', 'token_type_ids']
    graph = _message(
        _step('Cast', ['input_ids'], 'ids', to=number),
        _step('Cast', ['attention_mask'], 'mask', to=number),
        _step('Unsqueeze', ['ids', 'last'], 'one'),
        _step('Unsqueeze', ['mask', 'last'], 'two'),
        _step('Concat', ['one', 'two'], 'last_hidden_state', axis=2),
        (2, 'four steps'),
        (5, _message((1, 1), (2, whole), (7, _number(2)), (8, 'last'))),
        *[(11, _named(name, whole, 'texts', 'tokens')) for name in tokens],
        (12, _named('last_hidden_state', number, 'texts', 'tokens', 'numbers')),
    )
    return _message((1, 8), (7, graph), (8, _message((1, ''), (2, 17))))


@pytest.fixture
def files(tmp_path: Path) -> dict[str, str]:
    """The two files of a small model in `tmp_path`/model, with their SHA-256."""
    folder = tmp_path / 'model'
    folder.mkdir()
    _ = (folder / 'model.onnx').write_bytes(_network())
    words = {word: number for number, word in enumerate(['[UNK]', 'pole', 'step', 'neoplasm'], start=1)}
    tokenizer = Tokenizer(WordLevel(words, unk_token='[UNK]'))  # noqa: S106 - the word for an unknown word
    tokenizer.pre_tokenizer = Whitespace()
    tokenizer.save(str(folder / 'tokenizer.json'))
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(folder.iterdir())}


def test_the_service_starts_and_searches_by_meaning_without_a_word_to_the_outside(
    database: Database, reader: Reader, files: dict[str, str], tmp_path: Path
) -> None:
    """Given a release with an index, when a service is started in a home folder of its own, loads the model and answers
    a search by meaning, then it has asked for no address but this machine's, started no other program, and nothing was
    put into its home folder, where a library would keep what it is going to send."""
    del reader
    release = main_release(tmp_path / 'release')
    _ = load_current(database, release)
    folder, home = tmp_path / 'model', tmp_path / 'home'
    home.mkdir()
    make_index(database, release, model.Model(folder, settings=replace(model.SETTINGS, files=files)))
    told = {name: value for name, value in os.environ.items() if name != 'ORT_DISABLE_TELEMETRY'}
    places = dict.fromkeys(('HOME', 'TMPDIR', 'XDG_CACHE_HOME', 'XDG_DATA_HOME', 'XDG_CONFIG_HOME'), str(home))

    done = subprocess.run(  # noqa: S603 - this test suite's own program
        [sys.executable, '-B', '-m', 'tests.alone', str(folder), json.dumps(files)],
        cwd=_ROOT,
        env=told | places,
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout.splitlines()[-1]) == {'status': 200, 'contacts': []}
    assert list(home.rglob('*')) == []


@pytest.mark.parametrize(
    ('event', 'given', 'noted'),
    [
        ('socket.getaddrinfo', ('example.org', 443, 0, 0, 0), ['socket.getaddrinfo example.org']),
        ('socket.connect', (None, ('192.0.2.1', 443)), ['socket.connect 192.0.2.1']),
        ('socket.sendto', (None, ('192.0.2.1', 53)), ['socket.sendto 192.0.2.1']),
        ('subprocess.Popen', ('curl', 'curl', None, None), ['subprocess.Popen curl']),
        ('socket.connect', (None, ('127.0.0.1', 5432)), []),
        ('socket.connect', (None, '/tmp/.s.PGSQL.5432'), []),  # noqa: S108 - a name, no file
        ('socket.getaddrinfo', (b'localhost', 5432, 0, 0, 0), []),
    ],
)
def test_the_watch_notes_what_leaves_this_machine_and_only_that(
    monkeypatch: pytest.MonkeyPatch, event: str, given: tuple[object, ...], noted: list[str]
) -> None:
    contacts: list[str] = []
    monkeypatch.setattr(alone, 'CONTACTS', contacts)

    alone.watch(event, given)

    assert contacts == noted
