# pyright: reportAny=false, reportExplicitAny=false
"""The synthetic state of A9's check and its reference (`tests/test_check_a9.py`, `tests/test_reference_value_sets.py`)
and a fake of A9's two routes over it.

The state is written from the constants below, stated by hand; the fake answers from the same constants, so neither
reads `scripts.reference_value_sets`, and a difference the check must find is planted in the fake's answers.

- `LARGEST` has 230 members (C300 to C529, three pages) and holds no `P372`;
- `FIXED` (C126659) has 205 (C50 to C254, three pages, across codes of two and three digits), `P372` `Yes`; its
  member `TWICE` has its `A8` row twice, `DEPRECATED` is `owl:deprecated` (and `Retired_Concept`), and `ABSENT` is
  no concept of the state;
- the `SMALL` value sets C20 to C31 have three, two or one member, and `NO_WITH`, marked `P372` `No`, has one;
- `EMPTY` (C3262), marked `Yes`, has none; `NO_EMPTY`, marked `No`, has none and is no value set; `PLAIN` is the
  target of an `A32` row only; `GHOST` is the target of an `A8` row but no concept.
"""

import base64
import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast
from urllib.parse import parse_qs

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from starlette.types import Receive
    from starlette.types import Scope
    from starlette.types import Send

type Body = dict[str, Any]

LARGEST: Final = 'C5'
FIXED: Final = 'C126659'
NO_WITH: Final = 'C40'
NO_EMPTY: Final = 'C41'
EMPTY: Final = 'C3262'
PLAIN: Final = 'C7'
GHOST: Final = 'C9'
TWICE: Final = 'C51'
DEPRECATED: Final = 'C60'
ABSENT: Final = 'C254'
DATE: Final = 'September 28, 2026'
TYPES: Final = {FIXED: ['Zeta Type', 'Alpha Type', 'Zeta Type'], TWICE: ['Single Type']}
"""The semantic types (P106) of the value set `FIXED` and of its member `TWICE`, as the file writes them; no other
concept states one (#159)."""
ROOT: Final = '/terminology/ncit@26.09d/value-sets'
STATE: Final = {'terminology': 'ncit', 'version': '26.09d', 'date': DATE}

_SIZES: Final = {'C20': 3, 'C21': 3, 'C22': 2, 'C23': 2, 'C24': 2, **{f'C{n}': 1 for n in range(25, 32)}, NO_WITH: 1}


def _small() -> dict[str, list[str]]:
    sets: dict[str, list[str]] = {}
    start = 1000
    for code, size in _SIZES.items():
        sets[code] = [f'C{n}' for n in range(start, start + size)]
        start += size
    return sets


SMALL: Final = _small()
"""Each small value set's members, by number: C20's are C1000 to C1002, and so on."""
SETS: Final[dict[str, list[str]]] = {
    LARGEST: [f'C{n}' for n in range(300, 530)],
    FIXED: [f'C{n}' for n in range(50, 255)],
    **SMALL,
    EMPTY: [],
}
"""Every value set of the state and its direct members, by number."""
TEN: Final = [LARGEST, FIXED, 'C20', 'C21', 'C22', 'C23', 'C24', 'C25', 'C26', 'C27']
"""The ten with the most members: of the eight with one, the lowest numbers."""
PUBLISH: Final = {FIXED: 'Yes', NO_WITH: 'No', NO_EMPTY: 'No', EMPTY: 'Yes'}
CONCEPTS: Final = sorted(
    ({*SETS, *(member for members in SETS.values() for member in members), NO_EMPTY, PLAIN} - {ABSENT}),
    key=lambda code: int(code[1:]),
)
LICENSE: Final = {'name': 'the licence'}


def _annotations(code: str) -> list[dict[str, str]]:
    entries = [{'code': 'P108', 'type': 'Preferred_Name', 'value': f'Name of {code}'}]
    if code == DEPRECATED:
        entries += [
            {'code': 'P310', 'type': 'Concept_Status', 'value': 'Retired_Concept'},
            {'code': 'owl:deprecated', 'type': 'deprecated', 'value': 'true'},
        ]
    entries += [{'code': 'P106', 'type': 'Semantic_Type', 'value': value} for value in TYPES.get(code, [])]
    if code in PUBLISH:
        entries.append({'code': 'P372', 'type': 'Publish_Value_Set', 'value': PUBLISH[code]})
    return entries


def summary(code: str) -> Body:
    """A member's or a value set's item as the contract has it, by hand."""
    if code == ABSENT:
        return {'code': code}
    retired = {'status': ['Retired_Concept'], 'deprecated': True} if code == DEPRECATED else {}
    typed = {'semanticTypes': list(TYPES[code])} if code in TYPES else {}
    return {
        'code': code,
        'name': f'Name of {code}',
        **typed,
        **retired,
        'stage': 'retired' if code == DEPRECATED else 'active',
    }


def write_state(directory: Path, *, date: str | None = DATE, fixed: bool = True) -> Path:
    """The synthetic state's files in `directory / 'state'` (without `FIXED`'s rows and concept if not `fixed`)."""
    state = directory / 'state'
    state.mkdir()
    kept = [code for code in CONCEPTS if fixed or code != FIXED]
    rows = [
        {'code': member, 'association': 'A8', 'target': code}
        for code, members in SETS.items()
        if fixed or code != FIXED
        for member in members
    ]
    rows += [
        {'code': 'C1000', 'association': 'A32', 'target': PLAIN},
        {'code': 'C1000', 'association': 'A8', 'target': GHOST},
    ]
    if fixed:
        rows.append({'code': TWICE, 'association': 'A8', 'target': FIXED})
    concepts = [{'code': code, 'annotations': _annotations(code)} for code in kept]
    return _write(state, concepts, list(reversed(rows)), date)


def write_sets(directory: Path, sets: dict[str, list[str]]) -> Path:
    """A state in `directory / 'state'` of the value sets `sets` alone, each code and member a concept; a set without
    members is marked `P372` `Yes`."""
    state = directory / 'state'
    state.mkdir()
    codes = sorted({*sets, *(member for members in sets.values() for member in members)})
    yes = [{'code': 'P372', 'type': 'Publish_Value_Set', 'value': 'Yes'}]
    concepts = [{'code': code, 'annotations': [] if sets.get(code) != [] else yes} for code in codes]
    rows = [
        {'code': member, 'association': 'A8', 'target': code} for code, members in sets.items() for member in members
    ]
    return _write(state, concepts, rows, DATE)


def _write(state: Path, concepts: list[Body], rows: list[Body], date: str | None) -> Path:
    files = {
        'concepts.jsonl': concepts,
        'associations.jsonl': rows,
        'release.json': [{'version': '26.09d', 'date': date}],
        'manifest.json': [{'format': 2, 'terminology': 'ncit', 'version': '26.09d'}],
    }
    for name, lines in files.items():
        _ = (state / name).write_text(''.join(json.dumps(line) + '\n' for line in lines), encoding='utf-8')
    return state


def cursor(parts: list[Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(parts).encode()).rstrip(b'=').decode()


def _after(code: str, text: str) -> str | None:
    """The code a cursor of `code`'s members continues after, or None for one this fake does not issue."""
    try:
        decoded = cast('object', json.loads(base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))))
    except ValueError:
        return None
    parts = cast('list[object]', decoded) if isinstance(decoded, list) else []
    if parts[:4] != ['members', 'ncit', '26.09d', code]:
        return None
    last = parts[-1]
    return last if isinstance(last, str) and last in SETS[code][:-1] else None


def _problem(status: int, kind: str) -> tuple[int, Body]:
    return status, {'type': f'/problems/{kind}', 'title': kind, 'status': status, 'state': STATE}


def _members(code: str, query: dict[str, list[str]]) -> tuple[int, Body]:
    members = SETS[code]
    after = None
    if 'cursor' in query:
        after = _after(code, query['cursor'][0])
        if after is None:
            return _problem(400, 'invalid-request')
    start = 0 if after is None else members.index(after) + 1
    page = members[start : start + 100]
    following = cursor(['members', 'ncit', '26.09d', code, page[-1]]) if start + 100 < len(members) else None
    return 200, {
        'state': STATE,
        'license': LICENSE,
        'id': code,
        'members': [summary(member) for member in page],
        'total': len(members),
        'next': None if following is None else f'{ROOT}/{code}/members?cursor={following}',
        'nextCursor': following,
    }


def answer(path: str, query: dict[str, list[str]]) -> tuple[int, Body]:
    """A9's answer to a GET of `path` with `query`, as the contract has it for the synthetic state."""
    code, _, route = path.partition('/value-sets/')[2].partition('/')  # under any version: a `next` may not pin it
    if code not in SETS:
        return _problem(404, 'unknown-value-set')
    if route:
        return _members(code, query)
    publish = {'publish': PUBLISH[code]} if code in PUBLISH else {}
    body = {'state': STATE, 'license': LICENSE, 'concept': summary(code), 'members': len(SETS[code]), **publish}
    return 200, body


class Fake:
    """A9's routes over the synthetic state, as an ASGI app; `plant` may replace any answer's status and body (the
    URL and the answer given), as `check_support.Front.change` does for a 200 alone."""

    def __init__(self) -> None:
        self.plant: Callable[[str, int, Body], tuple[int, Body]] = lambda _url, status, body: (status, body)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        del receive
        if scope['type'] != 'http':  # no lifespan: uvicorn goes on without it
            return
        query = scope['query_string'].decode()
        url = scope['path'] + (f'?{query}' if query else '')
        status, body = self.plant(url, *answer(scope['path'], parse_qs(query)))
        kind = b'application/json' if status == 200 else b'application/problem+json'
        await send({'type': 'http.response.start', 'status': status, 'headers': [(b'content-type', kind)]})
        await send({'type': 'http.response.body', 'body': json.dumps(body).encode()})
