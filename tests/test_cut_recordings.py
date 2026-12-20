# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of scripts/cut_recordings.py: cut the compared fields of nci-sip-mcp's recorded EVS concepts for the
fixture's codes into one JSON file.

The tests cut from small hand-made trees in the layout of the recordings (`concepts/<code>.json`,
`concept-statuses.json`), in which each recording holds more than the cut keeps. One test checks the committed file
against the real recordings (nci-sip-mcp at 84b2dce): it runs when `ONCOSPEC_EVS_RECORDINGS` names that commit's
`acceptance/fixtures/recorded/evs/` directory (`gh api repos/CBIIT/nci-sip-mcp/tarball/84b2dce`, unpacked).
"""

import json
import os
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

import pytest

from scripts.cut_recordings import main
from tests.service_support import ROOT

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

COMMITTED: Final = ROOT / 'tests' / 'fixtures' / 'recorded' / 'evs-26.09d-concepts.json'
FIXTURE_CODES: Final = ROOT / 'tests' / 'fixtures' / 'ncit' / 'fixture-codes.txt'
RECORDINGS: Final = os.environ.get('ONCOSPEC_EVS_RECORDINGS')
SOURCE: Final = {
    'repository': 'CBIIT/nci-sip-mcp',
    'commit': '84b2dcecd2fe95daef8e442e39bd5789c45501ce',
    'licence': 'Apache-2.0',
    'note': 'cut down to the compared fields by scripts/cut_recordings.py',
}
STATUSES: Final = ['Header_Concept', 'Retired_Concept']


def recording(code: str, on: str, body: dict[str, Any]) -> dict[str, Any]:
    """A recording as the repository stores it: the request, the response and what the cut leaves out."""
    return {
        'kind': 'recorded',
        'recorded_on': on,
        'request': {'surface': 'evs', 'method': 'GET', 'path': f'/api/v1/concept/ncit_26.09d/{code}', 'params': {}},
        'response': {'status': 200, 'body': body},
    }


def tree(root: Path, concepts: dict[str, dict[str, Any]]) -> Path:
    """An `evs/` directory holding the statuses recording and one recording per code."""
    (root / 'concepts').mkdir(parents=True)
    _ = (root / 'concept-statuses.json').write_text(
        json.dumps({'kind': 'recorded', 'recorded_on': '2026-10-26', 'response': {'status': 200, 'body': STATUSES}}),
        encoding='utf-8',
    )
    for code, content in concepts.items():
        _ = (root / 'concepts' / f'{code}.json').write_text(json.dumps(content), encoding='utf-8')
    return root


def codes_file(directory: Path, codes: Sequence[str]) -> Path:
    path = directory / 'codes.txt'
    _ = path.write_text(''.join(f'{code}\n' for code in codes), encoding='utf-8')
    return path


@pytest.fixture
def evs(tmp_path: Path) -> Path:
    """Two recordings: C1 with every compared field and the fields the cut drops; C2 with a name and no synonyms,
    definitions or properties, and a non-ASCII name."""
    full = {
        'code': 'C1',
        'name': 'One',
        'terminology': 'ncit',
        'version': '26.09d',
        'conceptStatus': 'DEFAULT',
        'leaf': False,
        'active': True,
        'synonyms': [{'name': 'One', 'type': 'FULL_SYN', 'typeCode': 'P90'}],
        'definitions': [{'definition': 'The first.', 'code': 'P97', 'type': 'DEFINITION'}],
        'properties': [{'code': 'P106', 'type': 'Semantic_Type', 'value': 'Cell'}],
        'parents': [{'code': 'C9'}],
        'children': [{'code': 'C8'}],
        'history': [],
        'roles': [{'code': 'R1', 'relatedCode': 'C7', 'relatedName': 'Seven', 'type': 'Has_Seven'}],
        'inverseRoles': [],
        'associations': [{'code': 'A8', 'relatedCode': 'C6', 'relatedName': 'Six', 'type': 'Concept_In_Subset'}],
        'inverseAssociations': [{'code': 'A8', 'relatedCode': 'C5', 'relatedName': 'Five', 'type': 'Subset_Of'}],
        'maps': [{'name': 'not compared'}],
    }
    sparse = {'code': 'C2', 'name': 'Zwei Größe', 'conceptStatus': 'Retired_Concept', 'active': False, 'leaf': True}
    return tree(
        tmp_path / 'evs', {'C1': recording('C1', '2026-10-02', full), 'C2': recording('C2', '2026-10-03', sparse)}
    )


def test_the_cut_keeps_the_compared_fields_of_the_listed_codes_in_the_recorded_shape(tmp_path: Path, evs: Path) -> None:
    """Given two recordings, when they are cut, then the file holds the source, the recorded statuses and, per code,
    the date and request path of the recording and only the compared fields of its body (the hierarchy, roles,
    associations and their inverses among them, not the history or the maps); a field the recording lacks is left
    out, not defaulted, and one it holds empty is kept."""
    out = tmp_path / 'out.json'

    assert main([str(evs), str(codes_file(tmp_path, ['C1', 'C2'])), str(out)]) == 0

    cut = json.loads(out.read_text(encoding='utf-8'))
    assert cut == {
        'source': SOURCE,
        'conceptStatuses': STATUSES,
        'concepts': {
            'C1': {
                'recorded_on': '2026-10-02',
                'path': '/api/v1/concept/ncit_26.09d/C1',
                'body': {
                    'code': 'C1',
                    'name': 'One',
                    'conceptStatus': 'DEFAULT',
                    'active': True,
                    'synonyms': [{'name': 'One', 'type': 'FULL_SYN', 'typeCode': 'P90'}],
                    'definitions': [{'definition': 'The first.', 'code': 'P97', 'type': 'DEFINITION'}],
                    'properties': [{'code': 'P106', 'type': 'Semantic_Type', 'value': 'Cell'}],
                    'parents': [{'code': 'C9'}],
                    'children': [{'code': 'C8'}],
                    'leaf': False,
                    'roles': [{'code': 'R1', 'relatedCode': 'C7', 'relatedName': 'Seven', 'type': 'Has_Seven'}],
                    'inverseRoles': [],
                    'associations': [
                        {'code': 'A8', 'relatedCode': 'C6', 'relatedName': 'Six', 'type': 'Concept_In_Subset'}
                    ],
                    'inverseAssociations': [
                        {'code': 'A8', 'relatedCode': 'C5', 'relatedName': 'Five', 'type': 'Subset_Of'}
                    ],
                },
            },
            'C2': {
                'recorded_on': '2026-10-03',
                'path': '/api/v1/concept/ncit_26.09d/C2',
                'body': {
                    'code': 'C2',
                    'name': 'Zwei Größe',
                    'conceptStatus': 'Retired_Concept',
                    'active': False,
                    'leaf': True,
                },
            },
        },
    }


def test_only_the_listed_codes_are_cut(tmp_path: Path, evs: Path) -> None:
    """Given two recordings and a list of one code, when they are cut, then only that code is in the file."""
    out = tmp_path / 'out.json'

    assert main([str(evs), str(codes_file(tmp_path, ['C2'])), str(out)]) == 0

    assert list(json.loads(out.read_text(encoding='utf-8'))['concepts']) == ['C2']


def test_a_rerun_is_byte_identical_and_written_as_stable_utf8_json(tmp_path: Path, evs: Path) -> None:
    """Given a cut and the same cut again with the codes listed in another order, then both files are the same bytes:
    sorted keys, two-space indent, UTF-8 not escaped, one final newline."""
    first, second = tmp_path / 'first.json', tmp_path / 'second.json'

    assert main([str(evs), str(codes_file(tmp_path, ['C1', 'C2'])), str(first)]) == 0
    assert main([str(evs), str(codes_file(tmp_path, ['C2', 'C1'])), str(second)]) == 0

    data = first.read_bytes()
    assert data == second.read_bytes()
    document = json.loads(data)
    assert data == (json.dumps(document, sort_keys=True, indent=2, ensure_ascii=False) + '\n').encode('utf-8')
    assert 'Größe'.encode() in data


def test_a_code_with_no_recording_is_refused_with_the_reason_and_nothing_is_written(
    tmp_path: Path, evs: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given a listed code that has no recording, when the cut runs, then it returns 1, names the code on stderr, and
    writes no file."""
    out = tmp_path / 'out.json'

    assert main([str(evs), str(codes_file(tmp_path, ['C1', 'C404'])), str(out)]) == 1

    assert 'C404' in capsys.readouterr().err
    assert not out.exists()


def test_a_recording_that_is_not_a_200_answer_of_that_concept_or_not_json_is_refused_naming_the_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given one listed code whose recording is an error answer (404), one whose body is another concept, and one that
    is not JSON, when each is cut, then it returns 1, names the recording's file on stderr, and writes nothing: an
    empty or wrong body would compare nothing and pass."""
    error = recording('C1', '2026-10-02', {'status': 404, 'error': 'Not Found'})
    error['response'] = {'status': 404, 'body': {'status': 404, 'error': 'Not Found'}}
    other = recording('C2', '2026-10-02', {'code': 'C3', 'name': 'Three'})
    evs = tree(tmp_path / 'evs', {'C1': error, 'C2': other})
    _ = (evs / 'concepts' / 'C4.json').write_text('{not json', encoding='utf-8')

    for code in ('C1', 'C2', 'C4'):
        out = tmp_path / f'{code}.json'

        assert main([str(evs), str(codes_file(tmp_path, [code])), str(out)]) == 1

        err = capsys.readouterr().err
        assert f'{code}.json' in err
        assert code != 'C1' or '404' in err
        assert not out.exists()


def test_a_tree_without_the_status_recording_is_refused_naming_it(
    tmp_path: Path, evs: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given recordings without `concept-statuses.json`, when they are cut, then it returns 1 naming that file, not a
    traceback, and writes nothing."""
    (evs / 'concept-statuses.json').unlink()
    out = tmp_path / 'out.json'

    assert main([str(evs), str(codes_file(tmp_path, ['C1'])), str(out)]) == 1

    assert 'concept-statuses.json' in capsys.readouterr().err
    assert not out.exists()


@pytest.mark.skipif(RECORDINGS is None, reason='ONCOSPEC_EVS_RECORDINGS names no recordings directory')
def test_the_committed_file_is_what_the_script_makes_from_the_recordings(tmp_path: Path) -> None:
    """Given nci-sip-mcp's recordings at 84b2dce and the fixture's codes, when they are cut, then the result is
    byte-identical to the committed tests/fixtures/recorded/evs-26.09d-concepts.json."""
    assert RECORDINGS is not None
    out = tmp_path / 'out.json'

    assert main([RECORDINGS, str(FIXTURE_CODES), str(out)]) == 0

    assert out.read_bytes() == COMMITTED.read_bytes()
