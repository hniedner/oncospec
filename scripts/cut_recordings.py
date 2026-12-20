"""Cut the compared fields of nci-sip-mcp's recorded EVS concepts for the fixture's codes.

Usage: python scripts/cut_recordings.py <evs-recordings-dir> <codes.txt> <out.json>

`<evs-recordings-dir>` is `acceptance/fixtures/recorded/evs/` of CBIIT/nci-sip-mcp at commit `COMMIT` (Apache-2.0),
for example from `gh api repos/CBIIT/nci-sip-mcp/tarball/84b2dce`, unpacked; the script reads files only. It keeps
the recorded status list and, for each listed code, the date and request path of the recording and the fields of its
body that the comparison with A2 uses (`FIELDS`); a field the recording lacks stays absent. The maps and history of
the recordings are not copied. The output names its source and is written with sorted keys, so a
re-run is byte-identical. It refuses, and then writes nothing, a listed code with no recording, a recording that is
not JSON or does not hold a 200 answer, and a concept recording whose body is not that concept.
"""

import json
from pathlib import Path
import sys
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

if TYPE_CHECKING:
    from collections.abc import Sequence

_OK: Final = 200
COMMIT: Final = '84b2dcecd2fe95daef8e442e39bd5789c45501ce'
FIELDS: Final = (
    'code',
    'name',
    'conceptStatus',
    'active',
    'synonyms',
    'definitions',
    'properties',
    'parents',
    'children',
    'leaf',
    'roles',
    'inverseRoles',
    'associations',
    'inverseAssociations',
)
SOURCE: Final = {
    'repository': 'CBIIT/nci-sip-mcp',
    'commit': COMMIT,
    'licence': 'Apache-2.0',
    'note': 'cut down to the compared fields by scripts/cut_recordings.py',
}


def _recording(path: Path) -> dict[str, object]:
    """The recording in `path`, which must hold a 200 answer; ValueError naming the file otherwise."""
    try:
        recording = cast('dict[str, object]', json.loads(path.read_text(encoding='utf-8')))
    except (OSError, ValueError) as error:
        raise ValueError(f'{path}: not a readable JSON recording: {error}') from error
    response = cast('dict[str, object]', recording.get('response') or {})
    if response.get('status') != _OK:
        raise ValueError(f'{path}: records status {response.get("status")!r}, not a 200 answer')
    return recording


def _body(recording: dict[str, object]) -> dict[str, object]:
    return cast('dict[str, object]', cast('dict[str, object]', recording['response'])['body'])


def cut(evs: Path, codes: Sequence[str], out: Path) -> None:
    """Write the cut of `codes` from the recordings in `evs` to `out`; ValueError naming the file of the first code
    whose recording is missing or refused, and then nothing is written."""
    concepts: dict[str, object] = {}
    for code in codes:
        recording = _recording(evs / 'concepts' / f'{code}.json')
        body = _body(recording)
        if body.get('code') != code:
            raise ValueError(f'{evs / "concepts" / f"{code}.json"}: its body is not the concept {code}')
        concepts[code] = {
            'recorded_on': recording['recorded_on'],
            'path': cast('dict[str, object]', recording['request'])['path'],
            'body': {field: body[field] for field in FIELDS if field in body},
        }
    statuses = _body(_recording(evs / 'concept-statuses.json'))
    document = {'source': SOURCE, 'conceptStatuses': statuses, 'concepts': concepts}
    text = json.dumps(document, sort_keys=True, indent=2, ensure_ascii=False) + '\n'
    _ = out.write_text(text, encoding='utf-8', newline='')


def main(argv: Sequence[str]) -> int:
    """`cut_recordings.py <evs-recordings-dir> <codes.txt> <out.json>`: 0 on success, 1 with the reason on stderr."""
    evs, codes, out = argv
    try:
        cut(Path(evs), Path(codes).read_text(encoding='utf-8').split(), Path(out))
    except ValueError as error:
        _ = sys.stderr.write(f'{error}\n')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
