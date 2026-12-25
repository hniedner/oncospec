# pyright: reportAny=false, reportExplicitAny=false
"""A9's check (#45; docs/DECISIONS.md, D5, D6 and D26): the value set routes through HTTP on a loaded state, against
the reference reading, timed.

Usage: python -m scripts.check_a9 <state-dir> <cut.json> <report.json> --base-url URL [--passes N] [--untimed]

Against `oncospec serve` at `--base-url`, serving the state `<state-dir>`'s manifest names, read pinned. The value
sets walked are fixed by rule from the files (`reference_value_sets.ValueSets`) before anything is timed, each once:

1. the value set with the most direct members (a tie to the lower code number);
2. C126659; a state that holds no such value set is a failure;
3. the codes of `<cut.json>` (`scripts/cut_recordings.py`) that are value sets of the state, by number;
4. the ten value sets with the most direct members (tied alike);
5. the value sets without a member (marked `P372` `Yes`, targeted by no `A8` row), by number.

A walk is the value set's answer (`/value-sets/{id}`), then its members from the first page by `next` to the end
(`check_a4.walk_list`, which stops a `next` that goes on past its total's pages): once to warm up and compare,
untimed, then `--passes` times (default 5), each request timed (`time.perf_counter`) on one kept-alive connection
(`check_a4.Client`).

A failure is:
- an answer of a walk that is not 200;
- a value set answer whose `state`, `concept`, `members` or `publish` (absent where the reference has none) is not the
  reference's (`ValueSets.answer`);
- a members page that is not the reference's page after the same code (`ValueSets.members`, limit 100): its `state`,
  `id`, items (A4's, `check_a4.reference_item`), `total`; a `nextCursor` given exactly when the reference has more,
  and `next` the path of the members pinned to the state's version with `?cursor=` and that cursor;
- a walk that serves a member twice or does not hold its total;
- a refusal the contract states answered otherwise, each asked once before the walks:
  - the lowest-numbered concept of the state that is no value set, and the code one past the state's highest number,
    on both routes: 404 `/problems/unknown-value-set`;
  - on the members of rule 1's value set: each of `FORGED`, and, made from its first page's `nextCursor` (base64url of
    a JSON list whose last part is the key, #35's form): that cursor on the members of another walked value set, the
    cursor with its key replaced by a text of no code's form, and with its key replaced by the last member's code, the
    cursor of an empty page, which the service never issues: each 400 `/problems/invalid-request`. A `nextCursor`
    that is no such list is a failure, since those cannot be made;
- unless `--untimed`, a walk whose timed requests' p95 is over `LIMIT_MS` (D5), and so the p95 of all walks' requests.

The report gives the machine with its load averages (1, 5 and 15 minutes) at the start, before the timed passes and
after them; the state, the passes, whether timed and the limit; `value_sets`, the state's number of them; `most` (rule
4's codes), `recorded` (rule 3's) and `without_members` (rule 5's); `walks`, per walk its `code`, `members` (the
total), `pages` and timed summary (`n`, p50, p95, p99, max in milliseconds); `all`, the summary over every walk;
`refusals`, what was asked to be refused; and every `failures`, each naming the value set or the refusal. Exit 1 if
there is a failure. Nothing here changes the set, the page size or the limit to pass.
"""

import base64
import http
import json
import os
import sys
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast

from scripts.check_a4 import Client
from scripts.check_a4 import command
from scripts.check_a4 import report_head
from scripts.check_a4 import timed_summary
from scripts.check_a4 import walk_all
from scripts.check_a4 import walk_list
from scripts.reference_value_sets import ValueSets
from scripts.reference_value_sets import number

if TYPE_CHECKING:
    import argparse
    from collections.abc import Sequence
    from pathlib import Path

    from scripts.reference_value_sets import MemberPage

LIMIT_MS: Final = 300.0
"""D5's limit for a read, at the 95th percentile."""

FIXED: Final = 'C126659'
"""Rule 2: the value set the plan names beside the largest."""
NAME: Final = 'members'
_MOST: Final = 10
_ANSWERED: Final = ('state', 'concept', 'members', 'publish')
_ABSENT: Final = '(absent)'
_UNKNOWN: Final = (http.HTTPStatus.NOT_FOUND, '/problems/unknown-value-set')
_INVALID: Final = (http.HTTPStatus.BAD_REQUEST, '/problems/invalid-request')
FORGED: Final = {
    'a length no base64 has': 'A',
    'no JSON': 'AAAA',
    'a JSON text': 'aGVsbG8',
    'an empty JSON list': 'W10',
    'a JSON object': 'e30',
    'a JSON number': 'NQ',
    'bytes that are no UTF-8': '_____w',
}
"""Cursors of the contract's form that no service issues."""

type _Probe = tuple[str, str, tuple[int, str]]
"""A refusal asked: what it is, its path, and the status and problem type the contract gives it."""


def walks_of(sets: ValueSets, recorded: list[str]) -> list[str]:
    """Rules 1 to 5's value sets, each once, in that order."""
    most = sets.most(_MOST)
    fixed = [FIXED] if FIXED in sets.codes else []
    return list(dict.fromkeys([*most[:1], *fixed, *recorded, *most, *sets.without_members()]))


def _cursor(parts: list[Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(parts, separators=(',', ':')).encode()).rstrip(b'=').decode()


def _parts(cursor: str) -> list[Any] | None:
    """The JSON list a cursor encodes, if it encodes one with a part."""
    try:
        decoded = json.loads(base64.urlsafe_b64decode(cursor + '=' * (-len(cursor) % 4)))
    except ValueError:
        return None
    return cast('list[Any]', decoded) if isinstance(decoded, list) and decoded else None


def _answer_failures(body: dict[str, Any], expected: dict[str, Any], code: str) -> list[str]:
    return [
        f'value set {code}: {key} {body.get(key, _ABSENT)!r}, the reference {expected.get(key, _ABSENT)!r}'
        for key in _ANSWERED
        if body.get(key, _ABSENT) != expected.get(key, _ABSENT)
    ]


class _Check:
    """The walks of one run: their failures, the timed requests and each walk's size."""

    def __init__(self, client: Client, root: str, sets: ValueSets) -> None:
        self.client: Final = client
        self.root: Final = root
        self.sets: Final = sets
        self.failures: Final[list[str]] = []
        self.times: Final[dict[str, list[float]]] = {}
        self.walked: Final[dict[str, tuple[int, int]]] = {}

    def warm(self, code: str) -> None:
        """The untimed walk: the value set's answer and every page of its members, compared with the reference."""
        status, body, _ = self.client.get(f'{self.root}/{code}')
        if status != http.HTTPStatus.OK:
            self.failures.append(f'{code} value set: HTTP {status} for {self.root}/{code}')
        else:
            self.failures.extend(_answer_failures(body, cast('dict[str, Any]', self.sets.answer(code)), code))
        answers, _, failure = walk_list(self.client, f'{self.root}/{code}/{NAME}', NAME)
        if answers is None:
            self.failures.append(f'{code} {failure}')
            return
        self.walked[code] = (answers[0]['total'], len(answers))
        self.failures.extend(self.compared(answers, code))

    def compared(self, answers: list[Any], code: str) -> list[str]:
        """Failures of one walked members list against the reference's pages, and of the walk itself."""
        failures: list[str] = []
        after: str | None = None
        for count, answer in enumerate(answers):
            page = self.sets.members(code, after=after)
            failures.extend(self.page_failures(answer, page, code, f'{NAME} of {code}, page {count + 1}'))
            after = page.after
        served = [item['code'] for answer in answers for item in answer[NAME]]
        if len(served) != len(set(served)):
            failures.append(f'{NAME} of {code}: a member is served twice')
        if len(served) != answers[0]['total']:
            failures.append(f'{NAME} of {code}: {len(served)} served, total {answers[0]["total"]}')
        return failures

    def page_failures(self, answer: dict[str, Any], page: MemberPage, code: str, where: str) -> list[str]:
        """Failures of one page against the reference's page after the same code."""
        failures = [
            f'{where}: {key} differs from the reference'
            for key, expected in (('state', self.sets.state), ('id', code), (NAME, page.members))
            if answer[key] != expected
        ]
        if answer['total'] != page.total:
            failures.append(f'{where}: total {answer["total"]}, the reference {page.total}')
        cursor = answer['nextCursor']
        if (cursor is None) != (page.after is None):
            failures.append(f'{where}: nextCursor {cursor!r}, the reference has {"more" if page.after else "no more"}')
        if answer['next'] != (None if cursor is None else f'{self.root}/{code}/{NAME}?cursor={cursor}'):
            failures.append(f'{where}: next {answer["next"]!r} does not agree with nextCursor')
        return failures

    def timed(self, code: str) -> None:
        status, _, seconds = self.client.get(f'{self.root}/{code}')
        times = self.times.setdefault(code, [])
        times.append(seconds)
        if status != http.HTTPStatus.OK:
            self.failures.append(f'{code} value set: HTTP {status} for {self.root}/{code}')
        _, timed, failure = walk_list(self.client, f'{self.root}/{code}/{NAME}', NAME)
        times.extend(seconds for seconds, _ in timed)
        if failure is not None:
            self.failures.append(f'{code} {failure}')

    def judged(self, label: str, times: list[float], *, untimed: bool) -> dict[str, Any]:
        part = timed_summary(times)
        if not untimed and part['n'] and part['p95'] > LIMIT_MS:
            self.failures.append(f'{label}: p95 {part["p95"]} ms a request, over the limit of {LIMIT_MS} ms')
        return part

    def entry(self, code: str, *, untimed: bool) -> dict[str, Any]:
        members, pages = self.walked.get(code, (None, None))
        part = self.judged(f'value set {code}', self.times.get(code, []), untimed=untimed)
        return {'code': code, 'members': members, 'pages': pages, **part}

    def refusals(self, walks: list[str]) -> list[str]:
        """Each refusal of the contract asked once (the module's docstring); what was asked."""
        probes = [*self.unknown(), *self.forged(walks)]
        for what, path, (status, kind) in probes:
            got, body, _ = self.client.get(path)
            found = body.get('type') if body else None
            if (got, found) != (status, kind):
                self.failures.append(f'{what}: HTTP {got} {found}, not {status} {kind}, for {path}')
        return [what for what, _, _ in probes]

    def unknown(self) -> list[_Probe]:
        """The codes that are no value set, each on both routes."""
        highest = max(map(number, self.sets.concepts), default=0)
        lowest = min(self.sets.concepts - self.sets.codes, key=number, default=None)
        codes = [*([] if lowest is None else [lowest]), f'C{highest + 1}']
        return [
            (f'{code}, no value set ({route or "the value set"})', f'{self.root}/{code}{route}', _UNKNOWN)
            for code in codes
            for route in ('', f'/{NAME}')
        ]

    def forged(self, walks: list[str]) -> list[_Probe]:
        """The cursors no service issues, on the members of the first walk; and those made from its first page's
        `nextCursor` where it has one."""
        top = walks[0]
        path = f'{self.root}/{top}/{NAME}'
        probes: list[_Probe] = [
            (f'a cursor of {what}', f'{path}?cursor={text}', _INVALID) for what, text in FORGED.items()
        ]
        status, body, _ = self.client.get(path)
        cursor = body['nextCursor'] if status == http.HTTPStatus.OK else None
        if cursor is None:
            return probes
        parts = _parts(cursor)
        if parts is None:
            self.failures.append(f'{NAME} of {top}: the cursor {cursor!r} is no base64url JSON list')
            return probes
        last = self.sets.member_codes(top)[-1]
        made = {
            'a cursor with a key of no code form': _cursor([*parts[:-1], 'x']),
            'a cursor past the last member': _cursor([*parts[:-1], last]),
        }
        probes += [(what, f'{path}?cursor={text}', _INVALID) for what, text in made.items()]
        probes += [
            (f'the cursor of {top} on {other}', f'{self.root}/{other}/{NAME}?cursor={cursor}', _INVALID)
            for other in walks[1:2]
        ]
        return probes


def run(options: argparse.Namespace) -> dict[str, Any]:
    start = os.getloadavg()  # before this script's own work: reading the files, the warm-up walks
    state_dir = cast('Path', options.state_dir)
    manifest = json.loads((state_dir / 'manifest.json').read_text(encoding='utf-8'))
    sets = ValueSets(state_dir)
    recordings = json.loads(cast('Path', options.cut).read_text(encoding='utf-8'))['concepts']
    recorded = sorted((code for code in recordings if code in sets.codes), key=number)
    walks = walks_of(sets, recorded)
    root = f'/terminology/{manifest["terminology"]}@{manifest["version"]}/value-sets'
    check = _Check(Client(cast('str', options.base_url)), root, sets)
    if FIXED not in sets.codes:
        check.failures.append(f'{FIXED}: no value set of the state')
    refusals = check.refusals(walks) if walks else []
    loads = walk_all(check.client, walks, (check.warm, check.timed), options.passes)
    every = [seconds for times in check.times.values() for seconds in times]
    return {
        **report_head(manifest, options, (start, *loads), LIMIT_MS),
        'value_sets': len(sets.codes),
        'most': sets.most(_MOST),
        'recorded': recorded,
        'without_members': sets.without_members(),
        'walks': [check.entry(code, untimed=options.untimed) for code in walks],
        'all': check.judged('every value set', every, untimed=options.untimed),
        'refusals': refusals,
        'failures': check.failures,
    }


def main(argv: Sequence[str]) -> int:
    return command("A9's check of the value set routes through HTTP (D5).", argv, run)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
