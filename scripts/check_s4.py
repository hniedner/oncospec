# pyright: reportAny=false, reportExplicitAny=false
"""S4's check (docs/DECISIONS.md, D5; #34): the usage join on the loaded states, against the reference, timed.

Usage: python -m scripts.check_s4 <ncit-state-dir> <cadsr-state-dir> <report.json> [--passes N] [--page N]

Against the states the two directories' manifests name, loaded (NCIt in table layout 2, caDSR in 3) in the database the
libpq variables name; the run stops if one is not. The query set is fixed by rule, picked by the reference from the
files before anything is timed:

1. the worst case: of the release's root concepts (no parent), the one whose code and descendants the most data
   elements use (NCIt references only; a tie goes to the lower code number), with descendants, all roles;
2. C3262 (Neoplasm) with descendants, all roles and each role;
3. the ten codes the release has a concept for that the most data elements use directly (ties by code number), each
   with and without descendants (the report lists them);
4. the lowest-numbered concept no data element uses, directly or through a descendant, and the lowest-numbered concept
   used directly that has no descendants, each with descendants.

Each query is walked to its end, page by page (`--page`, default 100), once to warm up and compare, untimed, then
`--passes` times (default 5), each page timed on one connection. A failure is: a page that is not the reference's
page after the same key (entries, total, next key); a walk whose pages repeat a data element or do not hold the
total; a query whose p95 a page is over `LIMIT_MS` (D5). Nothing here changes the set, the page size or the limit to
pass.

The report gives, per query, the pages, the total, the timed pages' count and p50, p95, p99 and max in milliseconds,
and its largest entry (the most uses, and the most bytes as compact JSON, of one entry); the same percentiles over
all pages; the ten; the codes marked as NCIt references that the release has no concept for, with their usage lines
(`usage` refuses such a code, so their uses cannot be read); and the machine, with its load averages (1, 5 and 15
minutes) at the start, before the passes and after them, since other work on it changes the times. Exit 1 if there
is a failure.
"""

import argparse
import asyncio
from dataclasses import asdict
from dataclasses import dataclass
import json
import os
from pathlib import Path
import platform
import sys
import time
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast

import asyncpg

from oncospec import queries
from oncospec import store
from oncospec.queries import ALL_ROLES
from oncospec.queries import ROLES
from scripts.reference_queries import Reference
from scripts.reference_queries import UsageReference
from scripts.reference_queries import number
from scripts.reports import finish
from scripts.reports import summary

if TYPE_CHECKING:
    from collections.abc import Sequence

    from oncospec.queries import UsagePage

LIMIT_MS: Final = 300.0
"""D5: S4's join for a broad concept, under 300 ms a page (p95)."""
NEOPLASM: Final = 'C3262'
MOST_USED: Final = 10


@dataclass(frozen=True)
class Query:
    code: str
    descendants: bool
    roles: frozenset[str] = ALL_ROLES

    @property
    def name(self) -> str:
        below = 'with' if self.descendants else 'without'
        roles = 'all roles' if self.roles == ALL_ROLES else ', '.join(sorted(self.roles))
        return f'{self.code} {below} descendants, {roles}'


def query_set(reference: Reference, usage: UsageReference) -> tuple[list[Query], list[str]]:
    """The queries the rules of the module docstring fix, and the ten codes of rule 3."""
    worst = max(
        sorted(reference.roots, key=number), key=lambda code: usage.usage(code, descendants=True, limit=1).total
    )
    concepts = reference.concepts
    known = [code for code in usage.lines if code in concepts]
    used = {code: usage.usage(code, descendants=False, limit=1).total for code in known}
    ten = sorted(known, key=lambda code: (-used[code], number(code)))[:MOST_USED]
    lines = usage.lines
    unused = next(
        code
        for code in sorted((code for code in concepts if code not in lines), key=number)
        if usage.usage(code, descendants=True, limit=1).total == 0
    )
    leaf = min((code for code in known if reference.descendants(code, limit=1).total == 0), key=number)
    found = [Query(worst, True), Query(NEOPLASM, True), *(Query(NEOPLASM, True, frozenset({role})) for role in ROLES)]
    found += [Query(code, below) for code in ten for below in (True, False)]
    return list(dict.fromkeys([*found, Query(unused, True), Query(leaf, True)])), ten


@dataclass(frozen=True)
class _States:
    connection: asyncpg.Connection
    terminology: store.State
    registry: store.State
    page: int

    async def walk(self, query: Query) -> tuple[list[UsagePage], list[float]]:
        """The query's pages to the end, and the seconds of each."""
        pages: list[UsagePage] = []
        seconds: list[float] = []
        after = None
        while True:
            started = time.perf_counter()
            found = await queries.usage(
                self.connection,
                self.terminology,
                self.registry,
                query.code,
                descendants=query.descendants,
                roles=query.roles,
                after=after,
                limit=self.page,
            )
            seconds.append(time.perf_counter() - started)
            pages.append(found)
            after = found.after
            if after is None or len(pages) > found.total + 1:  # a walk that does not end is a failure below
                return pages, seconds


def _faults(query: Query, pages: list[UsagePage], reference: UsageReference, size: int) -> list[str]:
    failures: list[str] = []
    after = None
    for place, found in enumerate(pages, start=1):
        expected = reference.usage(
            query.code, descendants=query.descendants, roles=query.roles, after=after, limit=size
        )
        if found != expected:
            failures.append(f'{query.name}: page {place} is not the reference page after {after}')
            break
        after = found.after
    elements = [entry.data_element for found in pages for entry in found.entries]
    if len(set(elements)) != len(elements):
        failures.append(f'{query.name}: a data element is on more than one page')
    totals = sorted({found.total for found in pages})
    if totals != [len(elements)]:
        failures.append(f'{query.name}: the pages hold {len(elements)} data elements, their totals say {totals}')
    return failures


def _largest(pages: list[UsagePage]) -> dict[str, int]:
    entries = [entry for found in pages for entry in found.entries]
    sizes = [len(json.dumps(asdict(entry), separators=(',', ':')).encode()) for entry in entries]
    return {'uses': max((len(entry.uses) for entry in entries), default=0), 'bytes': max(sizes, default=0)}


async def _checked(
    states: _States, query: Query, reference: UsageReference, passes: int
) -> tuple[dict[str, Any], list[float], list[str]]:
    """The query's report entry, its timed pages' seconds, and its failures."""
    pages, _ = await states.walk(query)
    times = [seconds for _ in range(passes) for seconds in (await states.walk(query))[1]]
    failures = _faults(query, pages, reference, states.page)
    timed = summary(times)
    if timed['p95'] > LIMIT_MS:
        failures.append(f'{query.name}: p95 {timed["p95"]} ms a page, over the limit of {LIMIT_MS} ms')
    entry = {'code': query.code, 'descendants': query.descendants, 'roles': sorted(query.roles)}
    entry |= {**timed, 'pages': len(pages), 'total': pages[0].total, 'largest': _largest(pages)}
    return entry, times, failures


async def _state(connection: asyncpg.Connection, state_dir: Path, kind: str, layout: int) -> store.State:
    """The state the directory's manifest names, loaded in `layout`; else the run stops, saying why."""
    manifest = json.loads((state_dir / 'manifest.json').read_text(encoding='utf-8'))
    source, version = manifest[kind], manifest['version']
    state = await store.resolve(connection, source, version, kind=kind)
    if state is None:
        raise SystemExit(f'{source}@{version} is not loaded in this database')
    if state.layout != layout:
        raise SystemExit(f'{source}@{version} has table layout {state.layout}; the check reads {layout}')
    return state


async def run(options: argparse.Namespace) -> dict[str, Any]:
    start = os.getloadavg()  # before this script's own work: reading the files, the warm-up walks
    ncit, cadsr = cast('Path', options.ncit), cast('Path', options.cadsr)
    reference = Reference(ncit)
    usage = UsageReference(reference, cadsr)
    asked, ten = query_set(reference, usage)
    connection = await asyncpg.connect()
    try:
        terminology = await _state(connection, ncit, 'terminology', store.TERMINOLOGY_LAYOUT)
        registry = await _state(connection, cadsr, 'registry', store.REGISTRY_LAYOUT)
        states = _States(connection, terminology, registry, options.page)
        before = os.getloadavg()
        checked = [await _checked(states, query, usage, options.passes) for query in asked]
        after = os.getloadavg()
        server = await connection.fetchval('select version()')
    finally:
        await connection.close()
    concepts = reference.concepts
    unknown = {code: lines for code, lines in usage.lines.items() if code not in concepts}
    return {
        'machine': {
            'platform': platform.platform(),
            'cpus': os.cpu_count(),
            'postgresql': server,
            'load': {'start': list(start), 'before': list(before), 'after': list(after)},
        },
        'states': {state.source: state.version for state in (terminology, registry)},
        'passes': options.passes,
        'page': options.page,
        'limit_ms': LIMIT_MS,
        'most_used': ten,
        'unknown': {'codes': len(unknown), 'lines': sum(unknown.values())},
        'all': summary([seconds for _, times, _ in checked for seconds in times]),
        'queries': [entry for entry, _, _ in checked],
        'failures': [failure for _, _, failures in checked for failure in failures],
    }


def _positive(text: str) -> int:
    count = int(text)
    if count < 1:
        raise argparse.ArgumentTypeError(f'{count}: at least 1')
    return count


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description="S4's check of the usage join on the loaded states (D5).")
    _ = parser.add_argument('ncit', type=Path)
    _ = parser.add_argument('cadsr', type=Path)
    _ = parser.add_argument('report', type=Path)
    _ = parser.add_argument('--passes', type=_positive, default=5)
    _ = parser.add_argument('--page', type=_positive, default=100)
    options = parser.parse_args(argv)
    return finish(cast('Path', options.report), asyncio.run(run(options)))


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
