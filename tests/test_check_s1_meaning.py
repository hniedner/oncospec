# pyright: reportAny=false, reportExplicitAny=false
"""`python -m scripts.check_s1_meaning <state-dir> <report.json> --model <model-dir> [--others N] [--sample ...]` (#42):
does the search by meaning find a concept by a synonym the index does not hold?

The release is written here, built and indexed for real in the test's database, with the tests' own model
(tests/meaning_support.py), in which two texts are near where their words say so. So where each concept comes is worked
out by hand: `pole` and `n<k>` stand for directions, `k` half degrees apart. Not seen: the real model and release.
"""

import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

import pytest

from scripts import check_s1_meaning
from tests.meaning_support import WordModel
from tests.meaning_support import build_release
from tests.meaning_support import meaning_schemas
from tests.store_support import FIXTURE_VERSION

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from tests.store_support import Database

type Body = dict[str, Any]


def concept(code: str, preferred: str, *more: tuple[str, str], retired: bool = False) -> str:
    texts = ''.join(f'<{kind}>{value}</{kind}>' for kind, value in (('P108', preferred), *more))
    status = '<P310>Retired_Concept</P310>' if retired else ''
    about = f'http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#{code}'
    return f'<owl:Class rdf:about="{about}"><NHC0>{code}</NHC0>{texts}{status}</owl:Class>\n'


ASKED: Final = {
    # code: preferred name, the synonym to be taken away, where the meaning puts the concept
    'C1': ('neoplasm', 'tumour lumpish', 1),
    'C2': ('n360', 'n361 faraway', 1),
    'C3': ('n10', 'pole xrayzzzz', 4),
    'C4': ('n12', 'pole yankeezz', 5),
    'C5': ('n240', 'pole charliez', None),
    'C6': ('n250', 'pole deltazzzz', None),
}
FILLERS: Final = [2, 4, 6, *range(14, 41, 2)]
"""The directions of concepts with a name alone: three nearer to `pole` than C3 and C4, and in all far more than ten
nearer than C5 and C6."""
UNFIT: Final = {
    'one word': ('alpha', [('P90', 'supercalifragile')], False),
    'under 8 letters': ('beta', [('P90', 'ab cdefg 12')], False),
    'a word of the name': ('gamma ray', [('P90', 'ray of something')], False),
    'a word of a synonym': ('delta', [('P90', 'quite another'), ('P90', 'another story')], False),
    'a word of a definition': ('epsilon', [('P90', 'wholly separate'), ('P97', 'it is separate')], False),
    'a word of another definition': ('zeta', [('P90', 'entirely distinct'), ('P325', 'Distinct, it is')], False),
    'retired': ('eta', [('P90', 'fitting synonym')], True),
    'a definition that fits': ('theta', [('P97', 'never asked for')], False),
}


def release(directory: Path) -> Path:
    body = [
        concept(code, preferred, ('P90', synonym), ('P90', preferred), ('P90', synonym))
        for code, (preferred, synonym, _) in ASKED.items()
    ]
    body += [concept(f'C{100 + step}', f'step n{step}') for step in FILLERS]
    body += [
        concept(f'C{200 + number}', preferred, *more, retired=retired)
        for number, (preferred, more, retired) in enumerate(UNFIT.values())
    ]
    # Another concept holds a word of C1's synonym, so words alone find something for it, but not C1.
    body.append(concept('C300', 'lumpish other'))
    # One without any searched text, which no index holds.
    body.append(concept('C301', 'x').replace('<P108>x</P108>', '<P106>Finding</P106>'))
    return build_release(directory, ''.join(body), FIXTURE_VERSION)  # which declares the properties


@pytest.fixture(scope='module')
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return release(tmp_path_factory.mktemp('s1-meaning') / 'release')


class Run:
    def __init__(self, database: Database, state_dir: Path, directory: Path) -> None:
        self.database: Database = database
        self.state: Path = state_dir
        self.directory: Path = directory
        self.folders: list[Path] = []
        self.model: WordModel = WordModel()

    def provider(self, folder: Path) -> WordModel:
        self.folders.append(folder)
        return self.model

    def __call__(self, *extra: str) -> tuple[int, Body]:
        report = self.directory / 'report.json'
        arguments = [str(self.state), str(report), '--model', str(self.directory / 'model'), *extra]
        status = check_s1_meaning.main(arguments, model=self.provider)
        return status, json.loads(report.read_text(encoding='utf-8'))


@pytest.fixture
def check(database: Database, built: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Run:
    monkeypatch.setattr(check_s1_meaning, 'SAMPLE', 3)
    return Run(database, built, tmp_path)


def places(report: Body) -> dict[str, int | None]:
    return {answer['code']: answer['meaning']['place'] for answer in report['answers']}


def both(check: Run, monkeypatch: pytest.MonkeyPatch) -> tuple[Body, Body]:
    """The reports of the two samples."""
    _, trial = check()
    monkeypatch.setattr(check_s1_meaning, 'FLOORS', (0, 1))
    _, held = check('--sample', 'check')
    return trial, held


def test_each_concept_is_asked_by_the_synonym_taken_out_and_placed(check: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    """Given six concepts with a synonym that fits and others with one that does not, when both samples are asked, then
    they are three each of the six, each asked by that synonym, at the place its direction gives it; words alone find
    none of them."""
    trial, held = both(check, monkeypatch)

    assert (trial['failures'], held['failures']) == ([], [])
    assert not set(places(trial)) & set(places(held))
    assert places(trial) | places(held) == {code: place for code, (_, _, place) in ASKED.items()}
    answers = {answer['code']: answer for answer in [*trial['answers'], *held['answers']]}
    assert {code: answer['q'] for code, answer in answers.items()} == {
        code: synonym for code, (_, synonym, _) in ASKED.items()
    }
    assert [answer['words']['place'] for answer in answers.values()] == [None] * 6
    assert answers['C1']['words']['first'] == 'C300'
    for report in (trial, held):
        found = list(places(report).values())
        assert report['meaning']['first'] == found.count(1)
        assert report['meaning']['in_ten'] == 3 - found.count(None)
        assert report['meaning']['neither'] == found.count(None)
        assert report['meaning']['in_ten_percent'] == round(100 * report['meaning']['in_ten'] / 3, 1)
        assert report['words'] == {
            'first': 0,
            'in_ten': 0,
            'neither': 3,
            'first_percent': 0.0,
            'in_ten_percent': 0.0,
            'neither_percent': 100.0,
        }
    assert (trial['sample'], held['sample'], trial['n'], trial['seed']) == ('trial', 'check', 3, 20261229)
    assert trial['model'] == {'name': 'words', 'revision': 'r1'}
    assert 'words and meaning' in trial['ranking']
    assert check.folders == [check.directory / 'model'] * 2
    assert trial['state'] == {'terminology': 'ncit', 'version': FIXTURE_VERSION}
    assert (trial['others'], held['floors']) == (30000, {'first_percent': 0, 'in_ten_percent': 1})


def test_the_index_holds_the_drawn_concepts_and_as_many_others_as_asked(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given `--others 0`, then the index holds the six drawn alone and every one is among the first ten; by default it
    holds every concept with a text. (Asked of the check sample, which holds the two that many others push out.)"""
    monkeypatch.setattr(check_s1_meaning, 'FLOORS', (0, 1))
    _, alone = check('--sample', 'check', '--others', '0')
    _, some = check('--sample', 'check', '--others', '5')
    _, whole = check('--sample', 'check')

    assert [report['concepts'] for report in (alone, some, whole)] == [6, 11, 6 + len(FILLERS) + len(UNFIT) + 1]
    assert alone['meaning']['in_ten'] == 3
    assert whole['meaning']['in_ten'] < 3


def test_two_runs_give_the_same_report(check: Run) -> None:
    assert check('--others', '10') == check('--others', '10')


def test_a_state_with_too_few_concepts_to_ask_fails(check: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(check_s1_meaning, 'SAMPLE', 7)

    status, report = check()

    assert status == 1
    assert report['failures'] == ['trial: 6 concepts to ask for, the rule asks 7']


@pytest.mark.parametrize('measure', [0, 1], ids=['first', 'in ten'])
def test_the_check_sample_is_held_to_its_floors_and_the_trial_is_not(
    check: Run, monkeypatch: pytest.MonkeyPatch, measure: int
) -> None:
    """Given floors just at and just above what the check sample reaches, then it passes at them and fails above; the
    trial passes with floors nothing reaches."""
    monkeypatch.setattr(check_s1_meaning, 'FLOORS', (0, 1))
    _, held = check('--sample', 'check')
    name = ('first', 'in_ten')[measure]
    count = held['meaning'][name]
    reached = 100 * count // 3
    floors = [0, 0]

    for floor, failures in (
        (reached, []),
        (reached + 1, [f'check: {name} {count} of 3, under the floor of {reached + 1} %']),
    ):
        floors[measure] = floor
        monkeypatch.setattr(check_s1_meaning, 'FLOORS', (floors[0], floors[1]) if floor else (0, 1))
        status, report = check('--sample', 'check')
        assert (status, report['failures']) == (len(failures), failures)

    monkeypatch.setattr(check_s1_meaning, 'FLOORS', (0, 100))
    _, all_found = check('--sample', 'check', '--others', '0')
    assert (all_found['meaning']['in_ten'], all_found['failures']) == (3, [])

    monkeypatch.setattr(check_s1_meaning, 'FLOORS', (100, 100))
    status, report = check()
    assert (status, report['failures']) == (0, [])


def test_the_check_sample_is_not_looked_at_before_the_floors_are_filled_in(
    check: Run, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(check_s1_meaning, 'FLOORS', (0, 0))

    with pytest.raises(SystemExit) as stopped:
        _ = check('--sample', 'check')

    assert stopped.value.code == 2
    assert 'FLOORS are not filled in' in capsys.readouterr().err
    assert not check.folders
    assert not (check.directory / 'report.json').exists()


def test_the_schema_is_dropped_after_a_run_and_after_a_failure(check: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    _ = check()
    assert meaning_schemas(check.database) == []

    def broke(_text: str) -> Sequence[float]:
        raise RuntimeError('the model broke')

    monkeypatch.setattr(check.model, 'embed_query', broke)
    with pytest.raises(Exception, match='the model broke'):
        _ = check()

    assert meaning_schemas(check.database) == []
