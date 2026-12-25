# pyright: reportAny=false, reportExplicitAny=false
"""A3's check (#46; docs/DECISIONS.md, D5, D6 and D26): the batch read through HTTP on a loaded state, each result
against A2's answer for the same concept and view, timed.

Usage: python -m scripts.check_a3 <state-dir> <report.json> --base-url URL [--passes N] [--untimed]

Against `oncospec serve` at `--base-url`, serving the state `<state-dir>`'s manifest names, read pinned. The batches
are fixed by rule from the state's `concepts.jsonl` before anything is sent:

1. `largest N`, for N of 50, 100, 200 and 400: the N concepts with the longest stored line (the document every
   annotation of the full view comes from), longest first, a tie going to the lower code number;
2. `first 100`: the 100 lowest code numbers, by number;
3. `mixed`: the first code, the code one past the highest number (of the code form, held by no concept), keys of
   printable text that are not of the code form (`MALFORMED`, the empty key among them), the next nine codes by
   number, the ten retired concepts (status `Retired_Concept`) of lowest number, and the first code again.

Each batch is posted with `view=summary` and `view=full`; `mixed` also without `view`. The contract
(`spec/openapi.yaml`) gives the bound, `BatchRequest`'s `maxItems`, and the code form, the `code` parameter's
pattern. A batch of more keys than the bound must be refused; one within it must be answered.

Each batch is sent once to warm up and compare, then `--passes` times (default 5), each answer timed
(`time.perf_counter`) on one kept-alive connection. A batch within the bound is compared with A2: each of its keys of
the code form is read once a view by A2's GET (no `view` where the batch sends none), whose 200 gives the result
`{key, outcome: found, concept}` with A2's `concept`, and whose 404 gives `{key, outcome: not-found}`; a key not of the
code form gives `{key, outcome: malformed}`, from the contract alone.

A failure is:
- A2 answering a key neither 200 nor 404 (that key is then not judged);
- an answer whose status is not the contract's: 200 within the bound, 400 past it, in the warm-up or any pass;
- an answer without `Cache-Control: no-store`, with an `ETag` or a `Content-Location`, whose media type is not
  `application/json` (an answer) or `application/problem+json` (a refusal), or whose body is not a JSON object;
- an answer whose members are not `state` (the manifest's), `license` (A2's), `view` (the asked one, `summary` by
  default) and `results`, one per key, in the order sent, each the result A2 gives (a key sent twice, twice);
- a refusal whose type is not `/problems/invalid-request`, whose `status` is not 400, or whose `detail` does not name
  the bound;
- unless `--untimed`, a batch whose timed answers' p95 is over `LIMIT_MS` (D5), or that has an answer, as sent, of
  more than `MAX_BYTES` (the advisor's second bound on #46).

The report gives `bound` (`maxItems`, `maxBytes`); `batches`, each with its `name`, `view` (None for none), `keys`,
the `status` the contract gives it, `bytes`, its largest answer, and the timed summary (`n`, p50, p95, p99, max in
milliseconds); `all`, the timed summary over every batch; `bytes`, the largest answer of all; the machine with its
load averages at the start, before the timed passes and after them; and every `failures`, each naming the batch, or
A2 and the key. Exit 1 if there is a failure. Nothing here changes the batches, the bound or the limits to pass.
"""

from dataclasses import dataclass
import http
import http.client
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast

import yaml

from scripts.check_a4 import Client
from scripts.check_a4 import command
from scripts.check_a4 import report_head
from scripts.check_a4 import timed_summary
from scripts.check_a4 import walk_all

if TYPE_CHECKING:
    import argparse
    from collections.abc import Sequence

LIMIT_MS: Final = 300.0
"""D5's limit for an item read, at the 95th percentile."""
MAX_BYTES: Final = 2_000_000
"""The largest answer the advisor's bound allows (#46)."""
SIZES: Final = (50, 100, 200, 400)
FIRST: Final = 100
HELD: Final = 10
RETIRED: Final = 10
MALFORMED: Final = ('', 'C', 'C0', 'C01', 'c1', 'C1a', 'NCIT:C1', ' C1')
"""Printable keys within the contract's length that are not of its code form."""
VIEWS: Final = ('summary', 'full')
CONTRACT: Final = Path(__file__).resolve().parents[1] / 'spec' / 'openapi.yaml'
_RETIRED: Final = ('P310', 'Retired_Concept')
_MEMBERS: Final = frozenset({'state', 'license', 'view', 'results'})
_OK: Final = http.HTTPStatus.OK
_REFUSED: Final = http.HTTPStatus.BAD_REQUEST

type _Batch = tuple[str, tuple[str, ...], str | None]
"""A batch: its name, its keys and its `view` (None for none)."""
type _Body = dict[str, Any]


@dataclass(frozen=True)
class _Answer:
    status: int
    headers: dict[str, str]
    content: bytes
    seconds: float

    def body(self) -> _Body | None:
        """The body, where it is a JSON object."""
        try:
            body = json.loads(self.content)
        except ValueError:
            return None
        return cast('_Body', body) if isinstance(body, dict) else None


class _Client(Client):
    """`check_a4.Client`'s kept-alive connection, for a GET or the POST of a batch, each answer with its headers."""

    def send(self, path: str, codes: Sequence[str] | None = None) -> _Answer:
        try:
            return self._send(path, codes)
        except http.client.RemoteDisconnected, ConnectionResetError, BrokenPipeError:
            self.connection.close()  # the next request opens it again
            return self._send(path, codes)

    def _send(self, path: str, codes: Sequence[str] | None) -> _Answer:
        content = None if codes is None else json.dumps({'codes': list(codes)}).encode()
        headers = {} if codes is None else {'Content-Type': 'application/json'}
        started = time.perf_counter()
        self.connection.request('GET' if codes is None else 'POST', f'{self.prefix}{path}', content, headers)
        response = self.connection.getresponse()
        received = response.read()
        seconds = time.perf_counter() - started
        headers = {name.lower(): value for name, value in response.getheaders()}
        return _Answer(response.status, headers, received, seconds)


def contract(path: Path = CONTRACT) -> tuple[int, re.Pattern[str]]:
    """The contract's bound on a batch's keys and its code form."""
    components = yaml.safe_load(path.read_text(encoding='utf-8'))['components']
    bound = components['schemas']['BatchRequest']['properties']['codes']['maxItems']
    return bound, re.compile(components['parameters']['code']['schema']['pattern'])


def _number(code: str) -> int:
    return int(code[1:])


def batches(state_dir: Path) -> list[_Batch]:
    """The batches by rule, each in each view it is sent in."""
    lengths: list[tuple[int, str]] = []
    retired: list[str] = []
    with (state_dir / 'concepts.jsonl').open('rb') as lines:
        for line in lines:
            concept = json.loads(line)
            lengths.append((len(line), concept['code']))
            if any((entry['code'], entry['value']) == _RETIRED for entry in concept['annotations']):
                retired.append(concept['code'])
    largest = [code for _, code in sorted(lengths, key=lambda item: (-item[0], _number(item[1])))]
    numbered = sorted((code for _, code in lengths), key=_number)
    absent = f'C{_number(numbered[-1]) + 1}'
    oldest = sorted(retired, key=_number)[:RETIRED]
    mixed = (numbered[0], absent, *MALFORMED, *numbered[1:HELD], *oldest, numbered[0])
    named = [
        *((f'largest {size}', tuple(largest[:size])) for size in SIZES),
        (f'first {FIRST}', tuple(numbered[:FIRST])),
    ]
    return [
        *((name, codes, view) for name, codes in named for view in VIEWS),
        *(('mixed', mixed, view) for view in (None, *VIEWS)),
    ]


def _where(batch: _Batch) -> str:
    return f'batch {batch[0]} ({batch[2] or "no view"})'


def _query(view: str | None) -> str:
    return '' if view is None else f'?view={view}'


def _header_failures(headers: dict[str, str], *, refused: bool) -> list[str]:
    media = 'application/problem+json' if refused else 'application/json'
    stored = headers.get('cache-control')
    failures = [] if stored == 'no-store' else [f'Cache-Control {stored!r}, the contract says no-store']
    failures += [f'a header {name}' for name in ('etag', 'content-location') if name in headers]
    said = headers.get('content-type')
    if (said or '').split(';')[0].strip() != media:
        failures.append(f'media type {said!r}, the contract says {media}')
    return failures


def _refusal_failures(body: _Body, bound: int) -> list[str]:
    failures = [] if body.get('type') == '/problems/invalid-request' else [f'problem type {body.get("type")!r}']
    failures += [] if body.get('status') == _REFUSED else [f'problem status {body.get("status")!r}']
    return failures + ([] if str(bound) in str(body.get('detail')) else ['the detail does not name the bound'])


class _Check:
    """The batches of one run: A2's answers read, the failures, each batch's times and largest answer."""

    def __init__(self, client: _Client, root: str, state: dict[str, str]) -> None:
        self.client: Final = client
        self.root: Final = root
        self.state: Final = state
        bound, code = contract()
        self.bound: Final = bound
        self.code: Final = code
        self.read: Final[dict[tuple[str, str | None], _Body | None]] = {}
        self.failures: Final[list[str]] = []
        self.times: Final[dict[_Batch, list[float]]] = {}
        self.sizes: Final[dict[_Batch, int]] = {}

    def a2(self, code: str, view: str | None) -> _Body | None:
        """A2's answer for the key in the view, read once: its body, `{}` for a 404, None for another status."""
        if (code, view) not in self.read:
            answer = self.client.send(f'{self.root}/{code}{_query(view)}')
            read = answer.body() if answer.status == _OK else {} if answer.status == http.HTTPStatus.NOT_FOUND else None
            if read is None:
                self.failures.append(f'A2 answers HTTP {answer.status} for {code!r} ({view or "no view"})')
            self.read[code, view] = read
        return self.read[code, view]

    def expected(self, key: str, view: str | None) -> _Body | None:
        """The result A2 gives for the key; None where A2 failed."""
        if not self.code.fullmatch(key):
            return {'key': key, 'outcome': 'malformed'}
        read = self.a2(key, view)
        if read is None:
            return None
        return (
            {'key': key, 'outcome': 'found', 'concept': read['concept']}
            if read
            else {'key': key, 'outcome': 'not-found'}
        )

    def status(self, batch: _Batch) -> int:
        return _REFUSED if len(batch[1]) > self.bound else _OK

    def sent(self, batch: _Batch) -> _Answer:
        """The batch's answer, its size kept and its status judged."""
        answer = self.client.send(f'{self.root}:batchGet{_query(batch[2])}', batch[1])
        self.sizes[batch] = max(self.sizes.get(batch, 0), len(answer.content))
        if answer.status != self.status(batch):
            self.failures.append(f'{_where(batch)}: HTTP {answer.status}, the contract says {self.status(batch)}')
        return answer

    def warm(self, batch: _Batch) -> None:
        """The untimed answer: its headers and body as the contract and A2 give them."""
        answer = self.sent(batch)
        if answer.status != self.status(batch):
            return
        refused = answer.status == _REFUSED
        failures = _header_failures(answer.headers, refused=refused)
        body = answer.body()
        if body is None:
            failures.append('the body is not a JSON object')
        elif refused:
            failures += _refusal_failures(body, self.bound)
        else:
            failures += self.result_failures(body, batch)
        self.failures.extend(f'{_where(batch)}: {failure}' for failure in failures)

    def licence(self, codes: tuple[str, ...], view: str | None) -> object:
        """A2's licence, from its answer for a key of the batch it found."""
        return next((read['license'] for key in codes if (read := self.read.get((key, view)))), None)

    def result_failures(self, body: _Body, batch: _Batch) -> list[str]:
        """The answer's members against the manifest, A2 and the request; its results against A2's, key for key."""
        _, codes, view = batch
        expected = [self.expected(key, view) for key in codes]
        head = {'state': self.state, 'license': self.licence(codes, view), 'view': view or 'summary'}
        failures = [
            f'{name} {body.get(name)!r}, expected {value!r}' for name, value in head.items() if body.get(name) != value
        ]
        failures += [f'members more: {sorted(set(body) - _MEMBERS)}'] if set(body) - _MEMBERS else []
        results = body.get('results')
        if not isinstance(results, list) or len(cast('list[Any]', results)) != len(codes):
            return [*failures, f'not one result for each of the {len(codes)} keys']
        wrong = [at for at, result in enumerate(cast('list[Any]', results)) if expected[at] not in (None, result)]
        if wrong:
            failures.append(f'{len(wrong)} results differ from A2, first at position {wrong[0]} ({codes[wrong[0]]!r})')
        return failures

    def timed(self, batch: _Batch) -> None:
        self.times.setdefault(batch, []).append(self.sent(batch).seconds)

    def entry(self, batch: _Batch, *, untimed: bool) -> dict[str, Any]:
        """The batch's report, its p95 and largest answer judged."""
        name, codes, view = batch
        part = timed_summary(self.times.get(batch, []))
        size = self.sizes.get(batch, 0)
        if not untimed and part['n'] and part['p95'] > LIMIT_MS:
            self.failures.append(f'{_where(batch)}: p95 {part["p95"]} ms, over the limit of {LIMIT_MS} ms')
        if not untimed and size > MAX_BYTES:
            self.failures.append(f'{_where(batch)}: an answer of {size} bytes, over the bound of {MAX_BYTES} bytes')
        return {'name': name, 'view': view, 'keys': len(codes), 'status': self.status(batch), 'bytes': size, **part}


def run(options: argparse.Namespace) -> dict[str, Any]:
    start = os.getloadavg()  # before this script's own work: reading the files, the warm-up
    state_dir = cast('Path', options.state_dir)
    manifest = json.loads((state_dir / 'manifest.json').read_text(encoding='utf-8'))
    state = {'terminology': manifest['terminology'], 'version': manifest['version']}
    sent = batches(state_dir)
    root = f'/terminology/{state["terminology"]}@{state["version"]}/concepts'
    check = _Check(_Client(cast('str', options.base_url)), root, state)
    loads = walk_all(check.client, sent, (check.warm, check.timed), options.passes)
    entries = [check.entry(batch, untimed=options.untimed) for batch in sent]
    return {
        **report_head(manifest, options, (start, *loads), LIMIT_MS),
        'bound': {'maxItems': check.bound, 'maxBytes': MAX_BYTES},
        'batches': entries,
        'all': timed_summary([seconds for times in check.times.values() for seconds in times]),
        'bytes': max(entry['bytes'] for entry in entries),
        'failures': check.failures,
    }


def main(argv: Sequence[str]) -> int:
    return command("A3's check of the batch read through HTTP (D5).", argv, run, cut=False)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
