# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of `scripts.compare_model` (#42): what the comparison of the model with its original refuses."""

import json
from typing import TYPE_CHECKING

import numpy as np
import pytest

from oncospec import model
from scripts import compare_model

if TYPE_CHECKING:
    from pathlib import Path

    from numpy.typing import NDArray


@pytest.fixture(name='original')
def _original() -> NDArray[np.float32]:
    """Thirty texts that turn step by step from one direction to another: the nearest of each is never in doubt."""
    angles = np.cumsum(np.linspace(0.01, 0.05, 30))
    return np.stack([np.cos(angles), np.sin(angles), np.zeros(30)], axis=1).astype(np.float32)


def test_the_same_vectors_pass(original: NDArray[np.float32]) -> None:
    report = compare_model.compared(original, original.copy())

    assert report['failures'] == []
    assert report['largest_difference'] == 0
    assert report['same_nearest_in_order'] == report['same_nearest_as_a_set'] == report['asked'] == len(original)


def test_a_vector_that_points_elsewhere_is_refused(original: NDArray[np.float32]) -> None:
    turned = original.copy()
    turned[29] = [np.cos(1.5), np.sin(1.5), 0]  # further out than the last: no text gets another nearest one

    report = compare_model.compared(original, turned)

    assert json.dumps(report['failures']).startswith('["text 29: cosine 0.')


def test_another_nearest_text_is_refused_and_one_as_near_is_not(original: NDArray[np.float32]) -> None:
    swapped = original.copy()
    swapped[[10, 20]] = original[[20, 10]]
    twice = np.concatenate([original, original[:1]])  # the first text stands at the end again
    bent = twice.copy()
    bent[-1] += np.array([0, 0, 0.0005], np.float32)  # by far less than a failure, but another order

    report = compare_model.compared(original, swapped)

    assert 'text 10: the nearest text is another' in json.dumps(report['failures'])
    assert compare_model.compared(twice, bent)['failures'] == []


def test_the_texts_are_drawn_from_the_searched_ones_and_the_same_each_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(compare_model, 'TEXTS', 4)
    kinds = ('P108', 'P90', 'P97', 'P325', 'P207', 'P90')
    values = ('name', 'synonym', 'definition', 'other definition', 'C0000001', 'name')
    concept = {'annotations': [{'code': kind, 'value': value} for kind, value in zip(kinds, values, strict=True)]}
    _ = (tmp_path / 'concepts.jsonl').write_text(json.dumps(concept) + '\n', encoding='utf-8')

    found = compare_model.drawn(tmp_path)

    assert sorted(found) == ['definition', 'name', 'other definition', 'synonym']
    assert compare_model.drawn(tmp_path) == found


@pytest.mark.parametrize('same', [True, False])
def test_the_report_names_the_original_the_files_and_what_was_compared(
    original: NDArray[np.float32], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, same: bool
) -> None:
    """Given the original's vectors in a file, when they are compared, then the texts of that file go through the model
    of the folder, the report is written, and the exit status says whether anything failed."""
    texts = [f'text {number}' for number in range(len(original))]
    np.savez(tmp_path / 'original.npz', texts=np.array(texts), vectors=original)
    asked: list[object] = []

    class Model:
        def __init__(self, folder: Path) -> None:
            asked.append(folder)

        def embed(self, given: list[str]) -> list[list[float]]:
            asked.append(given)
            return (original if same else original[::-1]).tolist()

    monkeypatch.setattr(model, 'Model', Model)
    report = tmp_path / 'report.json'

    status = compare_model.main(['compare', str(tmp_path / 'original.npz'), str(tmp_path / 'model'), str(report)])

    said = json.loads(report.read_text(encoding='utf-8'))
    assert asked == [tmp_path / 'model', texts]
    assert said['original'] == 'cambridgeltl/SapBERT-from-PubMedBERT-fulltext@' + compare_model.REVISION
    assert said['files'] == model.SETTINGS.files
    assert said['texts'] == len(texts)
    assert (status, said['failures'] == []) == ((0, True) if same else (1, False))
    assert (said['least_cosine'] > 0.999) == same


def test_the_arguments_for_the_original_are_the_state_and_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    written: list[tuple[Path, Path]] = []

    def write(state_dir: Path, target: Path) -> None:
        written.append((state_dir, target))

    monkeypatch.setattr(compare_model, 'write_original', write)

    assert compare_model.main(['original', str(tmp_path), str(tmp_path / 'there.npz')]) == 0

    assert written == [(tmp_path, tmp_path / 'there.npz')]


def test_a_call_without_its_arguments_says_how_to_call(capsys: pytest.CaptureFixture[str]) -> None:
    assert compare_model.main(['compare']) == 2
    assert 'Usage' in capsys.readouterr().err
