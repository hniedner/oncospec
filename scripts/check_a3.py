# pyright: reportAny=false, reportExplicitAny=false
"""A3's check (#46; docs/DECISIONS.md, D5, D6 and D26): the batch read through HTTP on a loaded state, each result
against A2's answer for the same concept and view, timed.

Usage: python -m scripts.check_a3 <state-dir> <report.json> --base-url URL [--passes N] [--untimed]

Against `oncospec serve` at `--base-url`, serving the state `<state-dir>`'s manifest names, read pinned. The contract
(`spec/openapi.yaml`) gives the bound B, `BatchRequest`'s `maxItems`, and the code form, the `code` parameter's
pattern. The batches are fixed by rule from the state's `concepts.jsonl` before anything is sent:

1. `largest N`, for N of B/2 and B: the N concepts with the largest full view in bytes, largest first, a tie going to
   the lower code number. The size is that of the concept as the service renders it in A2's full view
   (`concept_view`, then FastAPI's `JSONResponse`). A2's full answer is that concept with the state and licence,
   which are the same for every concept of a state, so this orders as A2's answers in bytes do; reading those over
   HTTP would take a request for each concept of the release. The stored line does not order the same: the full view
   repeats the name, status and semantic types, so on 26.09d it is 65 to 335 bytes longer than the line, and the 100
   and the 200 largest come in another order. `largest B` in the full view is the largest answer a batch within
   the bound can have; its size is the report's `largest`, the evidence for the 2 MB bound (`MAX_BYTES`);
2. `first 100`: the 100 lowest code numbers, by number;
3. `mixed`: the first code, the code one past the highest number (of the code form, held by no concept), keys of
   printable text that are not of the code form (`MALFORMED`, the empty key among them), the next nine codes by
   number, and the ten retired concepts (status `Retired_Concept`) of lowest number, each key once (a retired
   concept among the first ten codes is sent once);
4. the refusal checks, named `refusal: ...`, which the contract refuses with `/problems/invalid-request`: `largest N`
   for N of 2B and 4B, past the bound; and `the largest B times`, the largest concept sent B times, a key sent again.
   Their times are those of a refusal, not of a read.

Each batch is posted with `view=summary` and `view=full`; `mixed` also without `view`.

Each batch is sent once to warm up and compare, then `--passes` times (default 5), each answer timed
(`time.perf_counter`) on one kept-alive connection. A batch within the bound is compared with A2: each of its keys of
the code form is read once a view by A2's GET (no `view` where the batch sends none), whose 200 gives the result
`{key, outcome: found, concept}` with A2's `concept`, and whose 404 gives `{key, outcome: not-found}`; a key not of the
code form gives `{key, outcome: malformed}`, from the contract alone.

A failure is:
- A2 answering a key neither 200 nor 404 (that key is then not judged);
- an answer whose status is not the contract's: 200 for a batch read, 400 for a refusal check, in the warm-up or any
  pass;
- an answer without `Cache-Control: no-store`, with an `ETag` or a `Content-Location`, whose media type is not
  `application/json` (an answer) or `application/problem+json` (a refusal), or whose body is not a JSON object;
- an answer whose members are not `state` and `license` (A2's, in its answer for a key of the batch it found), `view`
  (the asked one, `summary` by default) and `results`, one per key, in the order sent, each the result A2 gives;
- a refusal whose type is not `/problems/invalid-request`, whose `status` is not 400, or whose `detail` does not name
  the bound (past it) or, for a key sent again, the positions (from 0) of the first key that repeats an earlier one
  and of the key it repeats;
- unless `--untimed`, a batch whose timed answers' p95 is over `LIMIT_MS` (D5), or that has an answer, as sent, of
  more than `MAX_BYTES` (the advisor's second bound on #46).

The report gives `bound` (`maxItems`, `maxBytes`); `batches`, each with its `name`, `view` (None for none), `keys`,
the `status` the contract gives it, `bytes`, its largest answer, and the timed summary (`n`, p50, p95, p99, max in
milliseconds); `all`, the timed summary over the batches read (not the refusal checks); `bytes`, the largest answer of
all; `largest`, the entry of `largest B` in the full view (`name`, `view`, `keys`, `bytes`); the machine with its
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

from fastapi.responses import JSONResponse
import yaml

from oncospec.service.terminology import concept_view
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
FIRST: Final = 100
HELD: Final = 10
RETIRED: Final = 10
MALFORMED: Final = ('', 'C', 'C0', 'C01', 'c1', 'C1a', 'NCIT:C1', ' C1', 'C1111111111')
"""Printable keys within the contract's length that are not of its code form."""
VIEWS: Final = ('summary', 'full')
REFUSAL: Final = 'refusal: '
"""The label of a refusal check: a batch the contract refuses, whose times are not those of a read."""
CONTRACT: Final = Path(__file__).resolve().parents[1] / 'spec' / 'openapi.yaml'
_RETIRED: Final = ('P310', 'Retired_Concept')
_MEMBERS: Final = frozenset({'state', 'license', 'view', 'results'})
_OK: Final = http.HTTPStatus.OK
_REFUSED: Final = http.HTTPStatus.BAD_REQUEST

type _Batch = tuple[str, tuple[str, ...], str | None]
"""A batch: its name, its keys and its `view` (None for none)."""
type _Body = dict[str, Any]


@dataclass(frozen=True)
class Answer:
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


class PostingClient(Client):
    """`check_a4.Client`'s kept-alive connection, for a GET or a POST, each answer with its headers."""

    def send(self, path: str, codes: Sequence[str] | None = None) -> Answer:
        """A GET, or the POST of a batch of `codes`."""
        return self.ask(path, None if codes is None else {'codes': list(codes)})

    def ask(self, path: str, body: _Body | None) -> Answer:
        """A GET, or the POST of `body`."""
        try:
            return self._ask(path, body)
        except http.client.RemoteDisconnected, ConnectionResetError, BrokenPipeError:
            self.connection.close()  # the next request opens it again
            return self._ask(path, body)

    def _ask(self, path: str, body: _Body | None) -> Answer:
        content = None if body is None else json.dumps(body).encode()
        headers = {} if body is None else {'Content-Type': 'application/json'}
        started = time.perf_counter()
        self.connection.request('GET' if body is None else 'POST', f'{self.prefix}{path}', content, headers)
        response = self.connection.getresponse()
        received = response.read()
        seconds = time.perf_counter() - started
        headers = {name.lower(): value for name, value in response.getheaders()}
        return Answer(response.status, headers, received, seconds)


def contract(path: Path = CONTRACT) -> tuple[int, re.Pattern[str]]:
    """The contract's bound on a batch's keys and its code form: the code's pattern within its length."""
    components = yaml.safe_load(path.read_text(encoding='utf-8'))['components']
    bound = components['schemas']['BatchRequest']['properties']['codes']['maxItems']
    code = components['parameters']['code']['schema']
    return bound, re.compile(f'(?=.{{0,{code["maxLength"]}}}\\Z){code["pattern"]}')


def _number(code: str) -> int:
    return int(code[1:])


def _largest(bound: int) -> str:
    return f'largest {bound}'


def batches(state_dir: Path, bound: int) -> list[_Batch]:
    """The batches by rule, each in each view it is sent in."""
    sizes: list[tuple[int, str]] = []
    retired: list[str] = []
    with (state_dir / 'concepts.jsonl').open('rb') as lines:
        for line in lines:
            concept = json.loads(line)
            sizes.append((len(JSONResponse(concept_view(concept, 'full')).body), concept['code']))
            if any((entry['code'], entry['value']) == _RETIRED for entry in concept['annotations']):
                retired.append(concept['code'])
    largest = [code for _, code in sorted(sizes, key=lambda item: (-item[0], _number(item[1])))]
    numbered = sorted((code for _, code in sizes), key=_number)
    absent = f'C{_number(numbered[-1]) + 1}'
    oldest = sorted(retired, key=_number)[:RETIRED]
    mixed = tuple(dict.fromkeys((numbered[0], absent, *MALFORMED, *numbered[1:HELD], *oldest)))  # each key once
    named = [
        *((_largest(size), tuple(largest[:size])) for size in (bound // 2, bound)),
        *((f'{REFUSAL}{_largest(size)}', tuple(largest[:size])) for size in (bound * 2, bound * 4)),
        (f'{REFUSAL}the largest {bound} times', (largest[0],) * bound),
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


def header_failures(headers: dict[str, str], *, refused: bool) -> list[str]:
    media = 'application/problem+json' if refused else 'application/json'
    stored = headers.get('cache-control')
    failures = [] if stored == 'no-store' else [f'Cache-Control {stored!r}, the contract says no-store']
    failures += [f'a header {name}' for name in ('etag', 'content-location') if name in headers]
    said = headers.get('content-type')
    if (said or '').split(';')[0].strip() != media:
        failures.append(f'media type {said!r}, the contract says {media}')
    return failures


def _refusal_failures(body: _Body, named: tuple[str, tuple[int, ...]]) -> list[str]:
    """The refusal's failures; `named` is what its detail must name, and the numbers that say it."""
    failures = [] if body.get('type') == '/problems/invalid-request' else [f'problem type {body.get("type")!r}']
    failures += [] if body.get('status') == _REFUSED else [f'problem status {body.get("status")!r}']
    said = {int(number) for number in re.findall(r'\d+', str(body.get('detail')))}
    what, numbers = named
    return failures + ([] if set(numbers) <= said else [f'the detail does not name {what}'])


class _Check:
    """The batches of one run: A2's answers read, the failures, each batch's times and largest answer."""

    def __init__(self, client: PostingClient, root: str) -> None:
        self.client: Final = client
        self.root: Final = root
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

    def refusal(self, batch: _Batch) -> tuple[str, tuple[int, ...]] | None:
        """What the refusal of the batch must name, and its numbers; None for a batch the contract answers."""
        codes = batch[1]
        if len(codes) > self.bound:
            return 'the bound', (self.bound,)
        first: dict[str, int] = {}
        for position, key in enumerate(codes):
            if key in first:
                return 'the positions of the key sent again', (first[key], position)
            first[key] = position
        return None

    def status(self, batch: _Batch) -> int:
        return _OK if self.refusal(batch) is None else _REFUSED

    def sent(self, batch: _Batch) -> Answer:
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
        failures = header_failures(answer.headers, refused=refused)
        body = answer.body()
        if body is None:
            failures.append('the body is not a JSON object')
        elif refused:
            failures += _refusal_failures(body, cast('tuple[str, tuple[int, ...]]', self.refusal(batch)))
        else:
            failures += self.result_failures(body, batch)
        self.failures.extend(f'{_where(batch)}: {failure}' for failure in failures)

    def found(self, codes: tuple[str, ...], view: str | None) -> _Body:
        """A2's answer for a key of the batch it found, `{}` where it found none."""
        none: _Body = {}
        return next((read for key in codes if (read := self.read.get((key, view)))), none)

    def result_failures(self, body: _Body, batch: _Batch) -> list[str]:
        """The answer's members against the manifest, A2 and the request; its results against A2's, key for key."""
        _, codes, view = batch
        expected = [self.expected(key, view) for key in codes]
        found = self.found(codes, view)
        head = {'state': found.get('state'), 'license': found.get('license'), 'view': view or 'summary'}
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
    root = f'/terminology/{manifest["terminology"]}@{manifest["version"]}/concepts'
    check = _Check(PostingClient(cast('str', options.base_url)), root)
    sent = batches(state_dir, check.bound)
    loads = walk_all(check.client, sent, (check.warm, check.timed), options.passes)
    entries = [check.entry(batch, untimed=options.untimed) for batch in sent]
    read = [seconds for batch, times in check.times.items() if check.status(batch) == _OK for seconds in times]
    largest = next(entry for entry in entries if (entry['name'], entry['view']) == (_largest(check.bound), 'full'))
    return {
        **report_head(manifest, options, (start, *loads), LIMIT_MS),
        'bound': {'maxItems': check.bound, 'maxBytes': MAX_BYTES},
        'batches': entries,
        'all': timed_summary(read),
        'bytes': max(entry['bytes'] for entry in entries),
        'largest': {name: largest[name] for name in ('name', 'view', 'keys', 'bytes')},
        'failures': check.failures,
    }


def main(argv: Sequence[str]) -> int:
    return command("A3's check of the batch read through HTTP (D5).", argv, run, second=None)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
