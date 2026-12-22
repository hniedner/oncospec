# pyright: reportAny=false, reportExplicitAny=false
"""D5's check (docs/DECISIONS.md, D5 and D13): the read store's queries on a loaded state, timed and checked.

Usage: python -m scripts.check_d5 <state-dir> <recordings-dir> <cut.json> <report.json>
       [--base-url URL] [--passes N] [--untimed]

Against the state of `<state-dir>`'s terminology and version, loaded in the database the libpq variables name. The
timed query set is fixed by the constants below (the M0.3 plan, PR F, and the advisor's changes 8 and 12): completion
(A15), search (A8, each of nci-sip-mcp's recorded NCIt searches translated), descendants (A4), and with `--base-url`
A2 through HTTP on the codes of `<cut.json>` the state has and its ten largest concepts. Each query runs once to warm
up, then `--passes` timed passes, sequentially on one connection; the report gives p50, p95, p99 and max per part and
per query. Store functions are timed, not routes: HTTP and JSON are measured with the routes (A2 is the exception).

A failure is: a store function's answer that differs from `reference_queries` (hits, order, total, next key; both
refusing counts as agreeing); descendants whose pages do not add up to the total or repeat a code; a closure row that
a recursive query over `parents` does not give; a concept an NCIt search recording of `<recordings-dir>` returned that
our whole result set lacks without a reason from the closed list `REASONS`; an A2 answer that is not 200; and, unless
`--untimed`, a missed limit (`LIMITS`, `A2_LIMIT`). The report lists every failure; exit 1 if there is one.

`<recordings-dir>` is `acceptance/fixtures/recorded/evs/` of CBIIT/nci-sip-mcp at 84b2dce, read as files: each
`search-*.json` on an NCIt path is translated from its own parameters (`term`; `type` `contains` as `words`,
`startsWith` as `prefix`; `conceptStatus`; `property` by its label in the release, with `value`; `subset`).
"""

import argparse
import asyncio
from dataclasses import dataclass
from dataclasses import field
from functools import partial
import http.client
import json
import math
import os
from pathlib import Path
import platform
import statistics
import sys
import time
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast
from urllib.parse import urlsplit

import asyncpg

from oncospec import queries
from oncospec import store
from oncospec.queries import QueryError
from oncospec.words import words
from scripts.reference_queries import Reference

if TYPE_CHECKING:
    from collections.abc import Awaitable
    from collections.abc import Callable
    from collections.abc import Sequence

    from oncospec.queries import Match


def _prefixes(text: str) -> list[str]:
    return [text[:end] for end in range(1, len(text) + 1)]


A15_TEXTS: Final = tuple(
    dict.fromkeys(
        [
            *(
                text
                for term in ('ewing sarcoma', 'transgender identity', 'acetylation', 'aspirin')
                for text in _prefixes(term)
            ),
            'sarcoma ewing',
            'sar ewi',
            'identity transgender',
            'ide tra',
            'asp',
            'transgender',
            'acet',
            'ewing',
        ]
    )
)
"""Every prefix, from one character, of the recorded terms, their word-order variants and the recorded typeahead
texts, each once."""
A15_LIMIT: Final = 10
UNII: Final = 'FDA_UNII_Code'
"""The property label the recorded searches name; its P-code is read from the release, not assumed."""


@dataclass(frozen=True)
class A8Request:
    """One recorded NCIt search as timed: its text, filters, page size and page (1, or 2 by the first page's key)."""

    recording: str
    text: str | None
    status: str | None = None
    unii: str | None = None
    value_set: str | None = None
    size: int = 10
    page: int = 1


A8_REQUESTS: Final = (
    A8Request('search-contains', 'ewing sarcoma'),
    A8Request('search-contains-page-2', 'ewing sarcoma', page=2),
    A8Request('search-starts-with', 'ewing'),
    A8Request('search-no-match', 'qqxyzzyqq'),
    A8Request('search-property-value', None, unii='R16CO5Y76E', size=1),
    A8Request('search-property-no-match', None, unii='R16CO5Y76E-294-NO-MATCH', size=1),
    A8Request('search-property-subset-empty', None, unii='R16CO5Y76E', value_set='C157225', size=1),
    A8Request('search-property-typeahead', 'asp', unii='R16CO5Y76E', size=1),
    A8Request('search-retired-default', 'transgender identity'),
    A8Request('search-retired-only', 'transgender identity', status='Retired_Concept'),
    A8Request('search-retired-only-page-2', 'transgender identity', status='Retired_Concept', page=2),
    A8Request('search-retired-typeahead', 'transgender', status='Retired_Concept'),
    A8Request('search-subset-any', 'acetylation', value_set='*', size=1),
    A8Request('search-subset-page-1', 'a', value_set='C157225', size=1),
    A8Request('search-subset-page-2', 'a', value_set='C157225', size=1, page=2),
    A8Request('search-subset-typeahead', 'acet', value_set='C157225', size=1),
)
"""The advisor's table (change 8): a request with a text runs once per match type, one without runs once."""
A4_REQUESTS: Final = (('C3262', None), ('C4817', 2))
"""(code, maxDepth): C3262 paged to the end, and C4817 within depth 2."""
A4_PAGE: Final = 100
LIMITS: Final = {'A15': 0.200, 'A8': 1.0, 'A4': 0.300, 'A2': 0.300}
"""Seconds: the p95 of A15, A8 and A2, and every page of A4 (D6)."""
A2_LIMIT: Final = 2.0
"""The service's deadline for A2 (D17): its max and p99 are reported against it."""
LARGEST: Final = 10

REASONS: Final = ('computed-subset', 'part-of-word', 'any-one-word', 'definition-or-other-property', 'similar-word')
"""Why a concept EVS recorded may be absent from our result set, the first that applies: EVS's subset membership is
computed (the concept matches without the subset); EVS matched inside a word (the term's words, joined, are part of a
name's words, joined); EVS matched any one of the words (some, not all, of the term's words are words of one name);
EVS matched another property (every word of the term is a word of an annotation value that is not a name); a name
word is similar to a term word (the two, not equal, share their first five characters; the advisor's fifth reason,
D13). Five reasons, in this order: `reason` decides the first, `word_reason` the other four from this tuple."""
_NAMES: Final = frozenset({'P108', 'P90'})
_NAME_COPIES: Final = frozenset({'rdfs:label', 'P107'})
"""The preferred name again: `rdfs:label`, and P107 Display_Name."""
_REFUSED: Final = 'refused'
_EVS_MATCH: Final[dict[str, Match]] = {'contains': 'words', 'startsWith': 'prefix'}


@dataclass
class _Timer:
    """The seconds of each timed pass, per query, in one part."""

    queries: dict[str, list[float]] = field(default_factory=dict)
    refused: list[str] = field(default_factory=list)
    """The queries refused alike by both sides (so not compared) or not run, each with why."""

    def add(self, query: str, seconds: float) -> None:
        self.queries.setdefault(query, []).append(seconds)

    def all(self) -> list[float]:
        return [seconds for times in self.queries.values() for seconds in times]

    def report(self) -> dict[str, Any]:
        times = self.all()
        summaries = {query: _summary(seconds) for query, seconds in self.queries.items()}
        return {**(_summary(times) if times else {}), 'queries': summaries, 'refused': self.refused}


def _percentile(times: list[float], share: float) -> float:
    """The nearest-rank percentile."""
    ordered = sorted(times)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


def _summary(times: list[float]) -> dict[str, float]:
    """Milliseconds."""
    return {
        'n': len(times),
        'p50': round(statistics.median(times) * 1000, 2),
        'p95': round(_percentile(times, 0.95) * 1000, 2),
        'p99': round(_percentile(times, 0.99) * 1000, 2),
        'max': round(max(times) * 1000, 2),
    }


async def _store[T](call: Callable[[], Awaitable[T]]) -> T | str:
    try:
        return await call()
    except QueryError:
        return _REFUSED


def _reference[T](call: Callable[[], T]) -> T | str:
    try:
        return call()
    except QueryError:
        return _REFUSED


@dataclass(frozen=True)
class _Recorded:
    """One NCIt search recording, translated: our search's parameters, EVS's match type and the codes it returned."""

    name: str
    filters: dict[str, Any]
    match: Match
    codes: list[str]


def _recordings(directory: Path, labels: dict[str, str]) -> list[_Recorded]:
    """The NCIt search recordings of `directory`, by name."""
    found: list[_Recorded] = []
    for path in sorted(directory.glob('search-*.json')):
        recording = json.loads(path.read_text(encoding='utf-8'))
        request = recording['request']
        if '/ncit_' not in request['path']:
            continue
        params = {name: values[0] for name, values in request['params'].items()}
        prop = params.get('property')
        filters = {
            'text': params.get('term'),
            'status': params.get('conceptStatus'),
            'prop': None if prop is None else labels.get(prop, prop),
            'value': params.get('value'),
            'value_set': params.get('subset'),
        }
        codes = [concept['code'] for concept in recording['response']['body'].get('concepts', [])]
        found.append(_Recorded(path.stem, filters, _EVS_MATCH[params.get('type', 'contains')], codes))
    return found


class _Check:
    """One run of the check: the connection, the state, the reference, the annotations of the recorded concepts, and
    the failures found."""

    def __init__(
        self,
        connection: asyncpg.Connection,
        state: store.State,
        reference: Reference,
        annotations: dict[str, list[dict[str, Any]]],
        passes: int,
    ) -> None:
        self.connection: Final = connection
        self.state: Final = state
        self.reference: Final = reference
        self.annotations: Final = annotations
        self.passes: Final = passes
        self.failures: list[str] = []

    async def timed[T](self, timer: _Timer, query: str, call: Callable[[], Awaitable[T]]) -> T | str:
        """`call` once to warm up, then `passes` times timed; its first answer, or `_REFUSED`."""
        answer = await _store(call)
        if answer == _REFUSED:
            timer.refused.append(f'{query}: refused')
        for _ in range(self.passes):
            started = time.perf_counter()
            _ = await _store(call)
            timer.add(query, time.perf_counter() - started)
        return answer

    def expect(self, query: str, ours: object, reference: object) -> None:
        if ours != reference:
            self.failures.append(f'{query}: the store answered {ours!r}; the reference {reference!r}')

    async def a15(self) -> _Timer:
        timer = _Timer()
        for text in A15_TEXTS:
            hits = await self.timed(
                timer, text, partial(queries.complete, self.connection, self.state, text, A15_LIMIT)
            )
            self.expect(f'A15 {text!r}', hits, _reference(partial(self.reference.complete, text, A15_LIMIT)))
        return timer

    async def a8(self, unii: str | None) -> _Timer:
        timer = _Timer()
        for request in A8_REQUESTS:
            asked: dict[str, Any] = {
                'text': request.text,
                'status': request.status,
                'prop': None if request.unii is None else unii,
                'value': request.unii,
                'value_set': request.value_set,
                'limit': request.size,
            }
            for match in queries.MATCHES if request.text is not None else ('words',):
                after = await self.after_first_page(asked, match) if request.page > 1 else None
                if request.page > 1 and after is None:
                    timer.refused.append(f'A8 {request.recording} {match}: no second page')
                    continue
                store_call = partial(queries.search, self.connection, self.state, **asked, match=match, after=after)
                page = await self.timed(timer, f'A8 {request.recording} {match}', store_call)
                reference_call = partial(self.reference.search, **asked, match=match, after=after)
                self.expect(f'A8 {request.recording} {match}', page, _reference(reference_call))
        return timer

    async def after_first_page(self, asked: dict[str, Any], match: Match) -> queries.SearchKey | None:
        first = await _store(partial(queries.search, self.connection, self.state, **asked, match=match))
        return None if isinstance(first, str) else first.after

    async def everything(self, filters: dict[str, Any], match: Match) -> set[str] | None:
        """The codes of a search's whole result set from the store; None if it is refused."""
        page = await _store(partial(queries.search, self.connection, self.state, **filters, match=match, limit=10**7))
        return None if isinstance(page, str) else {hit.code for hit in page.hits}

    async def explained(self, recordings: list[_Recorded]) -> list[dict[str, Any]]:
        """Each recorded concept our whole result set lacks, with its reason; one without a reason is a failure."""
        return [absence for recorded in recordings for absence in await self.absences(recorded)]

    async def absences(self, recorded: _Recorded) -> list[dict[str, Any]]:
        ours = await self.everything(recorded.filters, recorded.match)
        if ours is None:
            self.failures.append(f'A8 {recorded.name}: the store refused its translated request; not compared')
            return []
        absent = [
            {'recording': recorded.name, 'code': code, **(await self.reason(code, recorded) or {'reason': None})}
            for code in recorded.codes
            if code not in ours
        ]
        self.failures.extend(
            f'A8 {recorded.name}: EVS returned {entry["code"]}, absent here with no reason'
            for entry in absent
            if entry['reason'] is None
        )
        return absent

    async def reason(self, code: str, recorded: _Recorded) -> dict[str, Any] | None:
        """The first reason of `REASONS` that applies to `code`'s absence, as `word_reason` gives it, or None. A word
        reason applies only to a concept the recording's status and property filters keep: an absence they cause is not
        a matter of words."""
        filters = recorded.filters
        if filters['value_set'] is not None:
            unfiltered = {**filters, 'value_set': None}
            if code in (await self.everything(unfiltered, recorded.match) or ()):
                return {'reason': 'computed-subset'}
        if any(filters[name] is not None for name in ('status', 'prop', 'value')):
            population = {**filters, 'text': None, 'value_set': None}
            if code not in (await self.everything(population, recorded.match) or ()):
                return None
        return word_reason(words(filters['text'] or ''), self.annotations.get(code, []))

    async def a4(self) -> _Timer:
        timer = _Timer()
        for code, depth in A4_REQUESTS:
            await self.walk(timer, code, depth)
        return timer

    async def walk(self, timer: _Timer, code: str, depth: int | None) -> None:
        """The descendants of `code` page by page to the end, each against the reference; then whether the pages add
        up to the total with no code twice."""
        seen: list[str] = []
        after: tuple[int, str] | None = None
        for number in range(1, 10**6):
            arguments = {'max_depth': depth, 'after': after, 'limit': A4_PAGE}
            store_call = partial(queries.descendants, self.connection, self.state, code, **arguments)
            page = await self.timed(timer, f'A4 {code} depth {depth} page {number}', store_call)
            reference = _reference(partial(self.reference.descendants, code, **arguments))
            self.expect(f'A4 {code} page {number}', page, reference)
            if isinstance(page, str):
                return
            seen.extend(row.code for row in page.descendants)
            if page.after is None:
                if len(seen) != page.total or len(set(seen)) != len(seen):
                    self.failures.append(
                        f'A4 {code}: {len(seen)} codes on the pages, {len(set(seen))} distinct, total {page.total}'
                    )
                return
            after = page.after

    async def closure(self, codes: list[str]) -> dict[str, int]:
        """The closure rows of C3262's descendants and of `codes`' ancestors against a recursive query over `parents`;
        the number of rows checked."""
        schema = f'"{self.state.schema}"'
        checked: dict[str, int] = {}
        for name, recursive, stored, argument in (
            ('descendants of C3262', _DOWN, _STORED_DOWN, 'C3262'),
            ('ancestors of the recorded concepts', _UP, _STORED_UP, codes),
        ):
            derived = {tuple(row) for row in await self.connection.fetch(recursive.format(schema=schema), argument)}
            kept = {tuple(row) for row in await self.connection.fetch(stored.format(schema=schema), argument)}
            checked[name] = len(kept)
            if derived != kept:
                self.failures.append(
                    f'closure, {name}: {len(kept - derived)} stored rows not derived, '
                    + f'{len(derived - kept)} derived rows not stored'
                )
        return checked


_DOWN = """
with recursive down (descendant, depth) as (
    select code, 1 from {schema}.parents where parent = $1
    union
    select p.code, d.depth + 1 from down d join {schema}.parents p on p.parent = d.descendant
)
select $1::text, descendant, min(depth)::integer from down group by descendant
"""
_STORED_DOWN = 'select ancestor, descendant, depth from {schema}.closure where ancestor = $1'
_UP = """
with recursive up (descendant, ancestor, depth) as (
    select code, parent, 1 from {schema}.parents where code = any($1::text[])
    union
    select u.descendant, p.parent, u.depth + 1 from up u join {schema}.parents p on p.code = u.ancestor
)
select ancestor, descendant, min(depth)::integer from up group by ancestor, descendant
"""
_STORED_UP = 'select ancestor, descendant, depth from {schema}.closure where descendant = any($1::text[])'


def _a2(base_url: str, state: store.State, codes: list[str], passes: int) -> tuple[_Timer, list[str]]:
    """A2's full view of each code through HTTP on one kept-alive connection; a failure for each answer not 200."""
    parts = urlsplit(base_url)
    connection = http.client.HTTPConnection(parts.hostname or '127.0.0.1', parts.port or 80, timeout=10)
    timer, refused = _Timer(), list[str]()
    try:
        for code in codes:
            path = f'{parts.path.rstrip("/")}/terminology/{state.source}@{state.version}/concepts/{code}?view=full'
            for number in range(passes + 1):
                started = time.perf_counter()
                connection.request('GET', path)
                response = connection.getresponse()
                _ = response.read()
                seconds = time.perf_counter() - started
                if response.status != http.HTTPStatus.OK:
                    refused.append(f'A2 {code}: HTTP {response.status}')
                    break
                if number:
                    timer.add(code, seconds)
    finally:
        connection.close()
    return timer, refused


def word_reason(term: list[str], annotations: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The first of the word reasons in `REASONS` order that `annotations` show for a search of `term`, as
    `{'reason': ...}`, or None; `REASONS` is the one closed list and order of the reasons. A name that holds every
    word of the term whole is a match our search returns, so it explains nothing; the copies of the preferred name
    (`_NAME_COPIES`) count as names. `similar-word` also names its two words (term word, name word): two words, not
    equal, with the same first five characters (so each has at least five). It
    says what EVS's answer shares with the name, not how EVS matched it."""
    names = [words(entry['value']) for entry in annotations if entry['code'] in _NAMES | _NAME_COPIES]
    others = [words(entry['value']) for entry in annotations if entry['code'] not in _NAMES | _NAME_COPIES]
    if any(term and set(term) <= set(name) for name in names):
        return None
    joined = ' '.join(term)
    similar = [
        [mine, theirs]
        for mine in term
        for name in names
        for theirs in name
        if mine != theirs and mine[:5] == theirs[:5]
    ]
    shown = {
        'part-of-word': bool(term) and any(joined in ' '.join(name) for name in names),
        'any-one-word': any(0 < len(set(term) & set(name)) < len(set(term)) for name in names),
        'definition-or-other-property': bool(term) and any(set(term) <= set(other) for other in others),
        'similar-word': bool(similar),
    }
    reason = next((reason for reason in REASONS if shown.get(reason)), None)
    if reason is None:
        return None
    return {'reason': reason, 'words': similar[0]} if reason == 'similar-word' else {'reason': reason}


def _concepts(state_dir: Path, wanted: set[str]) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    """The annotations of the `wanted` codes, and the `LARGEST` concepts by the length of their line (A2's full view
    is their annotations), from one pass over `concepts.jsonl`."""
    annotations: dict[str, list[dict[str, Any]]] = {}
    sizes: list[tuple[int, str]] = []
    with (state_dir / 'concepts.jsonl').open('rb') as lines:
        for line in lines:
            concept = cast('dict[str, Any]', json.loads(line))
            sizes.append((len(line), concept['code']))
            if concept['code'] in wanted:
                annotations[concept['code']] = concept['annotations']
    return annotations, [code for _, code in sorted(sizes, reverse=True)[:LARGEST]]


def _limits(parts: dict[str, _Timer]) -> list[str]:
    """The limits the timed passes missed: a p95, an A4 page, A2's deadline."""
    timed = {part: parts[part].all() for part in ('A15', 'A8', 'A2') if part in parts}
    p95s = {part: _percentile(times, 0.95) for part, times in timed.items() if times}
    missed = [
        f'{part}: p95 {p95 * 1000:.1f} ms over {LIMITS[part] * 1000:.0f} ms'
        for part, p95 in p95s.items()
        if p95 > LIMITS[part]
    ]
    missed += [
        f'{query}: {max(times) * 1000:.1f} ms over {LIMITS["A4"] * 1000:.0f} ms'
        for query, times in parts['A4'].queries.items()
        if max(times) > LIMITS['A4']
    ]
    slowest = max(parts['A2'].all(), default=0.0) if 'A2' in parts else 0.0
    return [*missed, *([f'A2: max {slowest:.2f} s over A2_LIMIT {A2_LIMIT} s'] if slowest > A2_LIMIT else [])]


def _readable(state: store.State | None, manifest: dict[str, Any]) -> store.State:
    """The state the manifest names, if it is loaded in a layout the check reads; else the run stops, saying why."""
    if state is None:
        raise SystemExit(f'{manifest["terminology"]}@{manifest["version"]} is not loaded in this database')
    if state.layout != store.TERMINOLOGY_LAYOUT:
        layout = store.TERMINOLOGY_LAYOUT
        message = f'{state.source}@{state.version} has table layout {state.layout}; the check reads {layout}'
        raise SystemExit(message)
    return state


def _a2_part(
    options: argparse.Namespace, state: store.State, codes: list[str], timers: dict[str, _Timer], failures: list[str]
) -> dict[str, Any]:
    """A2 through HTTP on each of `codes` once: its timer goes to `timers`, its failures to `failures`."""
    unique = list(dict.fromkeys(codes))
    timers['A2'], refused = _a2(options.base_url, state, unique, options.passes)
    failures.extend(refused)
    return {**timers['A2'].report(), 'codes': len(unique), 'limit': A2_LIMIT}


async def run(options: argparse.Namespace) -> dict[str, Any]:
    state_dir = cast('Path', options.state_dir)
    manifest = json.loads((state_dir / 'manifest.json').read_text(encoding='utf-8'))
    release = json.loads((state_dir / 'release.json').read_text(encoding='utf-8'))
    labels = {label: code for code, label in release['annotationProperties'].items()}
    reference = Reference(state_dir)
    cut = json.loads(cast('Path', options.cut).read_text(encoding='utf-8'))['concepts']
    known = sorted((code for code in cut if code in reference.concepts), key=lambda code: int(code[1:]))
    recordings = _recordings(options.recordings, labels)
    annotations, largest = _concepts(state_dir, {code for recorded in recordings for code in recorded.codes})
    connection = await asyncpg.connect()
    try:
        state = await store.resolve(connection, manifest['terminology'], manifest['version'], kind='terminology')
        state = _readable(state, manifest)
        check = _Check(connection, state, reference, annotations, options.passes)
        timers = {'A15': await check.a15(), 'A8': await check.a8(labels.get(UNII)), 'A4': await check.a4()}
        absent = await check.explained(recordings)
        closure = await check.closure(known)
        server = await connection.fetchval('select version()')
    finally:
        await connection.close()
    if UNII not in labels:
        check.failures.insert(0, f'the release labels no property {UNII}; the recorded property searches are untested')
    a2: dict[str, Any] = {'skipped': 'no --base-url'}
    if options.base_url:
        a2 = _a2_part(options, state, [*known, *largest], timers, check.failures)
    if not options.untimed:
        check.failures.extend(_limits(timers))
    parts = {name: timers[name].report() for name in ('A15', 'A8', 'A4')}
    parts['A8']['explained'] = absent
    return {
        'machine': {'platform': platform.platform(), 'cpus': os.cpu_count(), 'postgresql': server},
        'state': {'terminology': state.source, 'version': state.version, 'layout': state.layout},
        'passes': options.passes,
        'timed': not options.untimed,
        'parts': {**parts, 'A2': a2, 'closure': closure},
        'failures': check.failures,
    }


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description="D5's check of the read store on a loaded state.")
    _ = parser.add_argument('state_dir', type=Path)
    _ = parser.add_argument('recordings', type=Path)
    _ = parser.add_argument('cut', type=Path)
    _ = parser.add_argument('report', type=Path)
    _ = parser.add_argument('--base-url')
    _ = parser.add_argument('--passes', type=int, default=20)
    _ = parser.add_argument('--untimed', action='store_true')
    options = parser.parse_args(argv)
    report = asyncio.run(run(options))
    _ = cast('Path', options.report).write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    for failure in report['failures']:
        _ = sys.stderr.write(f'{failure}\n')
    return 1 if report['failures'] else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
