"""Which codes of a value meaning have an origin where the export's lists are of unequal length (D52), through the
builder; the rules of lists that pair by place are in test_build_cadsr.py."""

from typing import TYPE_CHECKING
from typing import cast

import pytest

from tests.test_build_cadsr import CONCEPT_USAGE
from tests.test_build_cadsr import NCIT
from tests.test_build_cadsr import build_rows
from tests.test_build_cadsr import coded
from tests.test_build_cadsr import jsonl
from tests.test_build_cadsr import meaning
from tests.test_build_cadsr import pv
from tests.test_build_cadsr import row
from tests.test_build_cadsr import with_values

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    ('codes', 'origins', 'given'),
    [
        pytest.param('CL035093,C62484', NCIT, [None, NCIT], id='beside-a-code-of-another-form'),
        pytest.param('C12745,C45255::9,C0225794', f'{NCIT},{NCIT}', [NCIT, NCIT, None], id='compound-and-leading-zero'),
        pytest.param('CL1,C1,C2', NCIT, [None, None, None], id='fewer-origins-than-codes-of-the-form'),
        pytest.param('CL1,CL2,C1', f'{NCIT},{NCIT}', [None, None, None], id='more-origins-than-codes-of-the-form'),
        pytest.param('CL1,C1', 'CTCAE', [None, None], id='ctcae-is-not-placed'),
        pytest.param('CL1,C1,C2', f'{NCIT},RadLex', [None, None, None], id='two-origins'),
        pytest.param('CL1,C1,C2', f'{NCIT},,{NCIT},{NCIT}', [None, None, None], id='an-empty-origin'),
        pytest.param('CL1,C1', None, [None, None], id='no-origins'),
    ],
)
def test_one_origin_written_for_as_many_codes_as_have_ncits_form_is_theirs(
    tmp_path: Path, codes: str, origins: str | None, given: list[str | None]
) -> None:
    """Given lists of unequal length, then the codes of NCIt's form (also compound) have the origin NCI Thesaurus
    exactly where every origin written is that and there are as many as such codes (D52); the limit on the lists
    stays, and a code without an origin has the limit `no-origin`."""
    built = build_rows(tmp_path, with_values(row(), pv('x', '5', **coded(codes, origins))))

    reading = cast('dict[str, object]', meaning(built, '5')['parsed_by_builder'])
    concepts = cast('list[dict[str, str]]', reading['concepts'])
    lines = {line['code']: line for line in jsonl(built, CONCEPT_USAGE)}

    assert reading['limits'] == ['unequal-lists']
    assert [each.get('origin') for each in concepts] == given
    for code, origin in zip(codes.split(','), given, strict=True):
        assert lines[code].get('origin') == origin
        assert lines[code]['ncit'] == (origin is not None and ':' not in code)
        assert ('no-origin' in lines[code]['limits']) == (origin is None)
