# pyright: reportAny=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false
# (onnxruntime is untyped)
"""Behaviour of `oncospec.model` (S1, #42), the model of the search by meaning: which files it takes, and what it makes
of what the network says.

The network's files are not in this repository. The files here are the tests' own, their SHA-256 put in the place of
the real ones, with a real tokenizer over a few words and a session in the place of ONNX Runtime's: what the network
computes is not tested, only what is done with its answer.
"""

from dataclasses import replace
import hashlib
import os
import subprocess
import sys
import threading
from typing import TYPE_CHECKING
from typing import Final
from typing import final

import numpy as np
import onnxruntime
import pytest
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Whitespace

from oncospec import model
from oncospec.search import SearchError

if TYPE_CHECKING:
    from pathlib import Path

    from numpy.typing import NDArray

FILES: Final = ('model.onnx', 'tokenizer.json')


def test_the_library_that_runs_the_model_reports_nothing_to_its_publisher(tmp_path: Path) -> None:
    """Given a process that nobody told anything about it, when `oncospec.model` is imported, then ONNX Runtime makes
    neither the device's identifier nor the queue of messages that it else sends to Microsoft."""
    told = {name: value for name, value in os.environ.items() if name != 'ORT_DISABLE_TELEMETRY'}
    home = {'HOME': str(tmp_path), 'XDG_CACHE_HOME': str(tmp_path), 'TMPDIR': str(tmp_path)}

    _ = subprocess.run([sys.executable, '-B', '-c', 'import oncospec.model'], env=told | home, check=True)

    assert list(tmp_path.rglob('*')) == []


def test_padding_does_not_count_and_every_vector_has_length_one() -> None:
    """Given two texts of one and of three tokens, the first filled up with vectors that must not count, when their
    token vectors are averaged, then each is the mean of its own tokens at length 1."""
    states = np.array([[[3.0, 4.0], [100.0, -7.0], [9.0, 9.0]], [[1.0, 0.0], [0.0, 1.0], [0.0, 0.0]]], np.float32)
    held = np.array([[1, 0, 0], [1, 1, 1]], np.int64)

    found = model.averaged(states, held)

    assert found[0] == pytest.approx([0.6, 0.8])
    assert found[1] == pytest.approx([2**-0.5, 2**-0.5])


@final
class _Session:
    """Each token's vector is (its number, 1), so a text's mean tells which tokens were read."""

    def __init__(self, *_args: object, **_kwargs: object) -> None:
        self.threads: Final[set[str]] = set()

    def run(self, _names: list[str], asked: dict[str, NDArray[np.int64]]) -> list[NDArray[np.float32]]:
        self.threads.add(threading.current_thread().name)
        ids = asked['input_ids'].astype(np.float32)
        return [np.stack([ids, np.ones_like(ids)], axis=2)]


WORDS: Final = {'[PAD]': 0, '[UNK]': 1} | {f'w{number}': number + 2 for number in range(40)}


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder of two files of the tests' own, taken for the model's."""
    tokenizer = Tokenizer(WordLevel(WORDS, unk_token='[UNK]'))  # noqa: S106 - the word for an unknown word
    tokenizer.pre_tokenizer = Whitespace()
    tokenizer.save(str(tmp_path / 'tokenizer.json'))
    _ = (tmp_path / 'model.onnx').write_bytes(b'weights')
    files = {name: hashlib.sha256((tmp_path / name).read_bytes()).hexdigest() for name in FILES}
    monkeypatch.setattr(model, 'SETTINGS', replace(model.SETTINGS, files=files))
    monkeypatch.setattr(onnxruntime, 'InferenceSession', _Session)
    return tmp_path


def _expected(text: str) -> list[float]:
    mean = np.array([np.mean([WORDS[word] for word in text.split()]), 1.0])
    return list(mean / np.linalg.norm(mean))


@pytest.mark.parametrize('cores', [1, 4])
def test_one_vector_for_each_text_in_the_order_given(folder: Path, cores: int) -> None:
    """Given 30 texts of mixed lengths, more than go through the model at once, when they are computed on one core or on
    four, then the vectors come in the order of the texts, each that of its own words alone."""
    texts = [' '.join(f'w{(number + part) % 40}' for part in range(1 + (number * 7) % 9)) for number in range(30)]

    vectors = model.Model(folder, cores=cores, settings=model.SETTINGS).embed(iter(texts))

    assert [list(vector) for vector in vectors] == [pytest.approx(_expected(text)) for text in texts]


def test_a_search_computes_its_text_alone(folder: Path) -> None:
    assert list(model.Model(folder, settings=model.SETTINGS).embed_query('w3 w5')) == pytest.approx(_expected('w3 w5'))


@pytest.mark.parametrize('name', FILES)
def test_a_missing_file_is_refused_by_name(folder: Path, name: str) -> None:
    (folder / name).unlink()

    with pytest.raises(SearchError, match=f'the model cannot be read: .*{name}'):
        _ = model.Model(folder, settings=model.SETTINGS)


@pytest.mark.parametrize('name', FILES)
def test_a_damaged_file_is_refused_by_name(folder: Path, name: str) -> None:
    with (folder / name).open('ab') as file:
        _ = file.write(b' ')

    with pytest.raises(SearchError, match=f'{name} is not the file of the model'):
        _ = model.Model(folder, settings=model.SETTINGS)


def test_each_file_is_held_to_its_own_digest(folder: Path) -> None:
    """Given the two files in each other's place, both of the right content for another name, then refused."""
    weights, vocabulary = ((folder / name).read_bytes() for name in FILES)
    _ = (folder / 'model.onnx').write_bytes(vocabulary)
    _ = (folder / 'tokenizer.json').write_bytes(weights)

    with pytest.raises(SearchError, match=r'model\.onnx is not the file of the model'):
        _ = model.Model(folder, settings=model.SETTINGS)


def test_another_file_than_the_published_one_is_refused(tmp_path: Path) -> None:
    """Given a folder with files of the right names and other content, and nothing put in the place of the real digests,
    then refused: the digests the service ships are held to."""
    for name in FILES:
        _ = (tmp_path / name).write_bytes(b'another model')

    with pytest.raises(SearchError, match=r'model\.onnx is not the file of the model'):
        _ = model.Model(tmp_path)


def test_every_setting_that_changes_a_vector_changes_the_revision() -> None:
    """The index records the revision and is served only with it: it names the weights by the start of their SHA-256,
    and two settings that differ in anything but the public name have two revisions."""
    shipped = model.SETTINGS
    others = [
        replace(shipped, weights='another commit'),
        replace(shipped, files={**shipped.files, 'model.onnx': '0' * 64}),
        replace(shipped, pooling='another way'),
        replace(shipped, longest=256),
        replace(shipped, before_text='text: '),
        replace(shipped, before_question='text: '),
    ]

    assert shipped.files['model.onnx'][:8] in shipped.revision
    assert len({settings.revision for settings in (shipped, *others)}) == 1 + len(others)


def test_other_settings_are_what_the_model_then_does(folder: Path) -> None:
    """Given settings with a word before each text, another before each question and two tokens at most, then a text and
    a question are read so, and the model goes by its own name and revision."""
    settings = replace(model.SETTINGS, model='another/model', longest=2, before_text='w9 ', before_question='w30 ')

    other = model.Model(folder, settings=settings)

    assert list(other.embed(['w1 w2'])[0]) == pytest.approx(_expected('w9 w1'))
    assert list(other.embed_query('w1 w2')) == pytest.approx(_expected('w30 w1'))
    assert (other.model, other.longest_input, other.revision) == ('another/model', '2 tokens', settings.revision)
