"""Compare the registry routes' answers with caDSR's export itself (#165).

Usage: uv run python -m scripts.compare_registry_routes <releasedCDEsXML-OD.zip> <report.json> --base-url URL
       [--time] [--drawn N] [--workers W]

The export is read by `scripts/registry_reader.py`, which shares no code with the service or the builder, and which
states how the sample is chosen. For each data element of the sample: B2 (its id's versions, its summary and its full
view); B3 (its value domain, data element concept, object class, property and value meanings, each with every page of
its `used-by` list); B4 (every page of its value domain's values); B14 (its related list and counts, without and with
the retired). Over the whole export, not the sample: B7's four lists, each with how many data elements carry each
entry and how many carry none, in the contract's order. An answer's members are compared as sets, so a member the
export does not give is a difference, and so is one that is missing; lists are compared in their order (the export's,
D37's). What a reference's `check` should say is asked of the terminology routes of the release that is current. Of
B14 only that the total is the sum of the counts, that the pages hold that many elements once each and that their words
are as counted.

With `--time` nothing is compared: the first page or item of each route over the sample is timed, with one client and
with four at once; a 95th percentile over 300 ms for a read, or over 1 s for B14, is a failure.

The exit code is 1 with every failure named (at most 50 shown, all counted).
"""

from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import dataclasses
import functools
import hashlib
import json
from pathlib import Path
import sys
import threading
import time
from typing import TYPE_CHECKING
from typing import Final
from typing import cast
import urllib.parse

from scripts import registry_reader as rd
from scripts.compare_release import Client
from scripts.reports import summary

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Sequence
    from xml.etree.ElementTree import Element

type Json = dict[str, object]
ABSENT: Final = '<absent>'
SHOWN: Final = 50
READ_LIMIT: Final = 300.0
RELATED_LIMIT: Final = 1000.0
REPEATS: Final = 20
"""How often each list of B7 is asked for when timed: it has one address."""

NOT_COMPARED: Final = (
    'The wording the export does not give: `license.lookedAt` and `lookedOn`, the notes of `own` and `checkedAgainst`; '
    + 'only that each is a text.',
    'Which tag a member comes from is taken from the names of the contract: a reading that this script and the service '
    + 'got wrong in the same way shows nowhere.',
    'B14: which elements are related, their words and every other field of an entry (D39: compared elsewhere).',
    'Headers (`ETag`, `Cache-Control`, `Content-Location`), HEAD, problem answers, filters of B14 and `terminology=` '
    + 'naming another release.',
    'Data elements and parts outside the sample, and that the service holds no item the export lacks.',
)


@dataclasses.dataclass(frozen=True, slots=True)
class Text:
    """A text the export does not give: any non-empty one that holds `part`."""

    part: str = ''


def differences(expected: object, served: object, path: str = '') -> list[tuple[str, object, object]]:
    """Where `served` differs from `expected`: each member, at its path."""
    if isinstance(expected, Text):
        held = isinstance(served, str) and served != '' and expected.part in served
        return [] if held else [(path, f'a text with {expected.part!r}', served)]
    kinds = (type(expected), type(served))
    if kinds == (dict, dict):
        return _of_members(cast('Json', expected), cast('Json', served), path)
    if kinds == (list, list):
        return _of_items(cast('list[object]', expected), cast('list[object]', served), path)
    return [] if kinds[0] is kinds[1] and expected == served else [(path, expected, served)]


def _unordered(name: str, value: object) -> object:
    """A member's value as compared: the `limits`, which have no order, sorted."""
    return sorted(cast('list[str]', value)) if name == 'limits' and type(value) is list else value


def _of_members(expected: Json, served: Json, path: str) -> list[tuple[str, object, object]]:
    found: list[tuple[str, object, object]] = []
    for name in sorted(expected.keys() | served.keys()):
        at = f'{path}.{name}'
        if name not in served or name not in expected:
            found.append((at, expected.get(name, ABSENT), served.get(name, ABSENT)))
            continue
        found += differences(_unordered(name, expected[name]), _unordered(name, served[name]), at)
    return found


def _of_items(expected: list[object], served: list[object], path: str) -> list[tuple[str, object, object]]:
    found: list[tuple[str, object, object]] = []
    if len(expected) != len(served):
        found.append((f'{path}#length', len(expected), len(served)))
    for place, (ours, theirs) in enumerate(zip(expected, served, strict=False)):
        found += differences(ours, theirs, f'{path}[{place}]')
    return found


def _short(value: object) -> str:
    written = json.dumps(value, ensure_ascii=False, default=str)
    return written if len(written) <= 200 else f'{written[:200]}...'  # noqa: PLR2004 - enough to tell what differs


@dataclasses.dataclass
class Report:
    """What was compared, per route, and every failure; filled by several threads."""

    compared: Counter[str] = dataclasses.field(default_factory=Counter[str])
    equal: Counter[str] = dataclasses.field(default_factory=Counter[str])
    checks: Counter[str] = dataclasses.field(default_factory=Counter[str])
    failures: list[str] = dataclasses.field(default_factory=list[str])
    lock: threading.Lock = dataclasses.field(default_factory=threading.Lock)

    def add(self, route: str, request: str, found: list[tuple[str, object, object]]) -> None:
        """One request's outcome: the members that differ, none for an equal answer."""
        with self.lock:
            self.compared[route] += 1
            self.equal[route] += not found
            self.failures += [
                f'{route} {request} {path or "."}: expected {_short(ours)}, served {_short(theirs)}'
                for path, ours, theirs in found
            ]


class Service(Client):
    """The service under comparison: GET, and the one POST the replacements need."""

    def post(self, path: str, body: Json) -> tuple[int, object]:
        connection = self._connection()
        headers = {'Content-Type': 'application/json'}
        connection.request('POST', self._prefix + path, json.dumps(body), headers)
        response = connection.getresponse()
        held = response.read()
        return response.status, json.loads(held) if held else None


class Release:
    """The NCIt release that is current, as the terminology routes answer it."""

    def __init__(self, service: Service) -> None:
        self.service: Service = service
        listed = cast('Json', self._ok('/terminology'))
        terminologies = cast('list[Json]', listed['terminologies'])
        current = [each.get('current') for each in terminologies if each['terminology'] == 'ncit']
        if not current or current[0] is None:
            raise SystemExit('the service has no current NCIt release to check references against')
        self.name: str = f'ncit@{current[0]}'
        top = cast('Json', self._ok(f'/terminology/{self.name}/top-concepts'))
        self.state: Json = cast('Json', top['state'])
        self.license: object = top['license']
        self.history_license: object = None
        self.known: dict[str, Json] = {}

    def _ok(self, path: str) -> object:
        status, body = self.service.get(path)
        if status != 200:  # noqa: PLR2004 - HTTP OK
            raise SystemExit(f'{path} answered {status}')
        return body

    def check(self, code: str) -> Json:
        """A reference's `check`: absent, or the concept's stage, a retired one with what replaced it."""
        if code not in self.known:
            self.known[code] = self._asked(code)
        return self.known[code]

    def _asked(self, code: str) -> Json:
        path = f'/terminology/{self.name}/concepts/{urllib.parse.quote(code)}'
        status, body = self.service.get(path)
        answer = cast('Json', body)
        if status == 404 and answer.get('type') == '/problems/unknown-concept':  # noqa: PLR2004 - HTTP not found
            return {'stage': 'absent'}
        if status != 200:  # noqa: PLR2004 - HTTP OK
            raise SystemExit(f'{path} answered {status}')
        concept = cast('Json', answer['concept'])
        known = {name: concept[name] for name in ('name', 'stage') if name in concept}
        return known if concept['stage'] != 'retired' else known | self._replacements(code)

    def _replacements(self, code: str) -> Json:
        status, body = self.service.post(f'/terminology/{self.name}/concepts:replacements', {'codes': [code]})
        answer = cast('Json', body)
        if answer.get('type') == '/problems/history-not-published':
            return {}
        if status != 200:  # noqa: PLR2004 - HTTP OK
            raise SystemExit(f'the replacements of {code} answered {status}')
        self.history_license = answer['license']
        return {'replacements': cast('list[Json]', answer['results'])[0]['replacements']}

    def against(self, held: object) -> Json:
        """`checkedAgainst` of an answer that holds `held`: with the history file's licence where it names a
        replacement."""
        license_ = self.history_license if _replaced(held) else self.license
        return {**self.state, 'license': license_, 'note': Text()}


def _replaced(held: object) -> bool:
    if isinstance(held, dict):
        members = cast('Json', held)
        return 'replacements' in members or any(map(_replaced, members.values()))
    return isinstance(held, list) and any(map(_replaced, cast('list[object]', held)))


@dataclasses.dataclass
class Run:
    """One comparison: the export, the service, the release and the report."""

    export: rd.Export
    service: Service
    release: Release
    report: Report = dataclasses.field(default_factory=Report)

    def check(self, code: str) -> Json:
        found = self.release.check(code)
        with self.report.lock:
            self.report.checks[cast('str', found['stage'])] += 1
        return found

    def head(self) -> Json:
        """What every registry answer begins with."""
        version = self.export.version
        attribution = Text(version)
        license_ = {'stated': False, 'attribution': attribution, 'lookedAt': Text(), 'lookedOn': Text()}
        return {'state': {'registry': 'cadsr', 'version': version}, 'license': license_}

    def get(self, route: str, request: str) -> Json | None:
        """The answer's body; None, with the failure, where there is none."""
        status, body = self.service.get(request)
        if status == 200 and isinstance(body, dict):  # noqa: PLR2004 - HTTP OK
            return cast('Json', body)
        self.report.add(route, request, [('status', 200, status)])
        return None

    def item(self, route: str, request: str, expected: Json) -> None:
        if (body := self.get(route, request)) is not None:
            self.report.add(route, request, differences(expected, body))

    def pages(self, route: str, request: str, total: int) -> list[Json] | None:
        """Every page of a list, following `next`; None, with the failure, where the walk cannot be finished."""
        path = request.partition('?')[0]
        pages: list[Json] = []
        following: str | None = request
        while following is not None and len(pages) <= total // rd.PAGE + 1:
            if (body := self.get(route, following)) is None:
                return None
            pages.append(body)
            following = cast('str | None', body.get('next'))
            self.report.add(f'{route} paging', request, _paging(path, body, len(pages)))
        needed = max(1, -(-total // rd.PAGE))
        self.report.add(f'{route} paging', request, differences(needed, len(pages), '.pages'))
        return pages

    def listed(
        self, route: str, request: str, member: str, entries: list[Json], envelope: Callable[[list[Json]], Json]
    ) -> None:
        """A list of B3 or B4: every page's envelope, its size and, together, the entries in their order."""
        pages = self.pages(route, request, len(entries))
        if pages is None:
            return
        for number, page in enumerate(pages):
            part = entries[number * rd.PAGE : (number + 1) * rd.PAGE]
            expected = {**self.head(), 'total': len(entries), member: part, **envelope(part)}
            served = {name: value for name, value in page.items() if name not in {'next', 'nextCursor'}}
            self.report.add(route, f'{request} page {number + 1}', differences(expected, served))
        held = sum(len(cast('list[object]', page.get(member, []))) for page in pages)
        self.report.add(f'{route} paging', request, differences(len(entries), held, '.entries'))


def _paging(path: str, body: Json, number: int) -> list[tuple[str, object, object]]:
    """`next` and `nextCursor` are both null, or `next` is this list's path with that cursor."""
    following, cursor = body.get('next', ABSENT), body.get('nextCursor', ABSENT)
    if following is None and cursor is None:
        return []
    if isinstance(following, str) and isinstance(cursor, str):
        parts = urllib.parse.urlsplit(following)
        if parts.path == path and urllib.parse.parse_qs(parts.query).get('cursor') == [cursor]:
            return []
    return [(f'.next of page {number}', f'{path} with the cursor, or null', [following, cursor])]


# The routes of one data element and of one part.


def _route(pair: rd.Pair) -> str:
    return f'/registry/data-elements/{rd.label(pair)}'


def check_element(run: Run, pair: rd.Pair) -> None:
    """B2's two views."""
    row = run.export.sample[pair]
    for view, shape in (('summary', rd.SUMMARY), ('full', rd.FULL)):
        expected = {**run.head(), 'dataElement': rd.data_element(row, shape)}
        run.item(f'B2 {view}', f'{_route(pair)}?view={view}', expected)


def check_versions(run: Run, pair: rd.Pair) -> None:
    """B2's versions of the data element's id; a version outside the sample is compared by its own number alone."""
    public_id = pair[0]
    entries = run.export.entries['data elements']
    versions = [
        {name: value for name, value in entries[public_id, version].items() if name != 'id'}
        for version in run.export.versions_of(public_id)
    ]
    expected = {**run.head(), 'id': public_id, 'versions': versions}
    run.item('B2 versions', f'/registry/data-elements/{public_id}/versions', expected)


def check_part(run: Run, kind: str, item: rd.Pair, element: Element) -> None:
    """B3's item and every page of its `used-by` list."""
    described = rd.PARTS[kind]
    view = rd.part(element, kind, run.check)
    expected = {**run.head(), described.key: view}
    if kind != 'data-element-concepts':
        expected['checkedAgainst'] = run.release.against(view)
    request = f'/registry/{kind}/{rd.label(item)}'
    run.item(f'B3 {kind}', request, expected)
    title = run.export.titles[kind].get(item)
    head = {'id': item[0], 'version': item[1]} | ({} if title is None else {described.title: title})
    used = run.export.used(kind, item)
    run.listed(f'B3 {kind} used-by', f'{request}/used-by', 'usedBy', used, lambda _: {described.key: head})


def check_values(run: Run, item: rd.Pair, domain: Element, row: Element) -> None:
    """B4: every page of the value domain's values."""
    values = [rd.permissible_value(value, run.check) for value in rd.values_of(row)]
    title = rd.text(domain, 'LongName')
    head = {'id': item[0], 'version': item[1]} | ({} if title is None else {'longName': title})
    request = f'/registry/value-domains/{rd.label(item)}/permissible-values'

    def envelope(part: list[Json]) -> Json:
        return {'valueDomain': head, 'checkedAgainst': run.release.against(part)}

    run.listed('B4', request, 'values', values, envelope)


def _words(entry: Json) -> tuple[object, ...]:
    held = (cast('Json', entry.get(name, {})) for name in ('objectClass', 'property', 'valueDomain'))
    return tuple(component.get('word') for component in held)


def check_related(run: Run, pair: rd.Pair, query: str) -> None:
    """B14: the total, the sum of the counts and the entries of the pages agree."""
    title = run.export.entries['data elements'][pair].get('longName')
    named = {'id': pair[0], 'version': pair[1]} | ({} if title is None else {'longName': title})
    hierarchy = {**run.release.state, 'license': run.release.license}
    own = {'rule': Text(), 'version': Text(), 'note': Text()}
    head = {**run.head(), 'own': own, 'hierarchyOf': hierarchy, 'dataElement': named}
    request = f'{_route(pair)}/related-counts{query}'
    if (counted := run.get('B14 related-counts', request)) is None:
        return
    counts = cast('list[Json]', counted.get('counts', []))
    total = sum(cast('int', each['count']) for each in counts)
    expected = {**head, 'total': total, 'counts': counted.get('counts')}
    run.report.add('B14 related-counts', request, differences(expected, counted))
    _check_list(run, f'{_route(pair)}/related{query}', head, counts, total)


def _check_list(run: Run, request: str, head: Json, counts: list[Json], total: int) -> None:
    pages = run.pages('B14 related', request, total)
    if pages is None:
        return
    entries: list[Json] = []
    for number, page in enumerate(pages):
        held = cast('list[Json]', page.get('related', []))
        entries += held
        hierarchy = {name: value for name, value in run.release.against(held).items() if name != 'note'}
        expected = {**head, 'hierarchyOf': hierarchy, 'total': total, 'related': held}
        served = {name: value for name, value in page.items() if name not in {'next', 'nextCursor'}}
        found = differences(expected, served) + differences(
            min(rd.PAGE, total - number * rd.PAGE), len(held), '.pageSize'
        )
        run.report.add('B14 related', f'{request} page {number + 1}', found)
    run.report.add('B14 related', request, _tallied(entries, counts, total))


def _tallied(entries: list[Json], counts: list[Json], total: int) -> list[tuple[str, object, object]]:
    once = len({(each.get('id'), each.get('version')) for each in entries})
    ours = Counter(map(_words, entries))
    theirs = Counter({_words_of_count(each): cast('int', each['count']) for each in counts})
    found = differences([total, total], [len(entries), once], '.entries')
    if ours != theirs:
        found.append(('.words', sorted(map(str, (theirs - ours).items())), sorted(map(str, (ours - theirs).items()))))
    return found


def _words_of_count(count: Json) -> tuple[object, ...]:
    return tuple(count.get(name) for name in ('objectClass', 'property', 'valueDomain'))


def check_listed(run: Run, name: str) -> None:
    """B7: one list, whole."""
    entries = run.export.listed(name)
    expected = {**run.head(), 'note': Text(), name: entries, 'without': run.export.without[name]}
    run.item(f'B7 {name}', rd.LISTS[name], expected)


# What the sample holds.


@dataclasses.dataclass(frozen=True)
class Work:
    """The items of the sample: each part once, with the element that writes it and a row that holds it."""

    elements: list[rd.Pair]
    ids: list[rd.Pair]
    parts: dict[tuple[str, rd.Pair], Element]
    domains: dict[rd.Pair, Element]


def _parts_of(row: Element, parts: dict[tuple[str, rd.Pair], Element]) -> None:
    """Add each part the row holds that no earlier row held."""
    for kind in ('value-domains', 'data-element-concepts', 'object-classes', 'properties'):
        if (found := rd.part_of(row, kind)) is not None:
            _ = parts.setdefault((kind, rd.key(found)), found)
    for value in rd.values_of(row):
        _ = parts.setdefault(('value-meanings', rd.meaning_key(value)), value)


def work(export: rd.Export) -> Work:
    elements = sorted(export.sample, key=rd.order)
    parts: dict[tuple[str, rd.Pair], Element] = {}
    domains: dict[rd.Pair, Element] = {}
    for pair in elements:
        row = export.sample[pair]
        _parts_of(row, parts)
        if (domain := rd.part_of(row, 'value-domains')) is not None:
            _ = domains.setdefault(rd.key(domain), row)
    ids = list({pair[0]: pair for pair in elements}.values())
    return Work(elements, ids, parts, domains)


def _call(task: Callable[[], None]) -> None:
    task()


def compare(run: Run, items: Work, workers: int) -> None:
    tasks: list[Callable[[], None]] = [functools.partial(check_element, run, pair) for pair in items.elements]
    tasks += [functools.partial(check_versions, run, pair) for pair in items.ids]
    tasks += [functools.partial(check_part, run, kind, item, held) for (kind, item), held in items.parts.items()]
    for item, row in items.domains.items():
        tasks.append(functools.partial(check_values, run, item, items.parts['value-domains', item], row))
    tasks += [
        functools.partial(check_related, run, pair, query)
        for pair in items.elements
        for query in ('', '?retired=include')
    ]
    tasks += [functools.partial(check_listed, run, name) for name in rd.LISTS]
    with ThreadPoolExecutor(workers) as pool:
        for done, _ in enumerate(pool.map(_call, tasks), 1):
            if done % 1000 == 0:
                _ = sys.stderr.write(f'{done} of {len(tasks)} items, {len(run.report.failures)} differences\n')


# Times.


def requests(items: Work) -> dict[str, list[str]]:
    """For each route, the first request of each item of the sample."""
    found: dict[str, list[str]] = {
        'B2 versions': [f'/registry/data-elements/{pair[0]}/versions' for pair in items.ids],
        'B2 summary': [_route(pair) for pair in items.elements],
        'B2 full': [f'{_route(pair)}?view=full' for pair in items.elements],
        'B4': [f'/registry/value-domains/{rd.label(item)}/permissible-values' for item in items.domains],
        'B14 related': [f'{_route(pair)}/related' for pair in items.elements],
        'B14 related-counts': [f'{_route(pair)}/related-counts' for pair in items.elements],
    }
    found |= {f'B7 {name}': [path] * REPEATS for name, path in rd.LISTS.items()}
    for kind, item in items.parts:
        request = f'/registry/{kind}/{rd.label(item)}'
        found.setdefault(f'B3 {kind}', []).append(request)
        found.setdefault(f'B3 {kind} used-by', []).append(f'{request}/used-by')
    return found


def _timed(service: Service, request: str) -> tuple[float, int]:
    begun = time.perf_counter()
    status, _ = service.get(request)
    return time.perf_counter() - begun, status


def _refused(name: str, paths: list[str], statuses: list[int]) -> list[str]:
    answered = zip(paths, statuses, strict=True)
    return [f'{name}: {path} answered {status}' for path, status in answered if status != 200]  # noqa: PLR2004


def timings(service: Service, asked: dict[str, list[str]]) -> tuple[Json, list[str]]:
    """Each route's times with one client and with four at once, and the failures: an answer that is not 200, or a
    95th percentile over the route's limit."""
    measured: Json = {}
    failures: list[str] = []
    for route, paths in asked.items():
        limit = RELATED_LIMIT if route.startswith('B14') else READ_LIMIT
        for clients in (1, 4):
            with ThreadPoolExecutor(clients) as pool:
                found = list(pool.map(functools.partial(_timed, service), paths))
            stated = summary([seconds for seconds, _ in found])
            name = f'{route}, {clients} at once'
            measured[name] = stated
            failures += _refused(name, paths, [status for _, status in found])
            failures += [f'{name}: p95 {stated["p95"]} ms is over {limit} ms'] * (stated['p95'] > limit)
    return measured, failures


# The command.


@dataclasses.dataclass
class Arguments:
    """What the command line gives."""

    export: Path = Path()
    report: Path = Path()
    base_url: str = ''
    time: bool = False
    drawn: int = 500
    workers: int = 8


def _arguments(argv: Sequence[str] | None) -> Arguments:
    parser = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    _ = parser.add_argument('export', type=Path, help="caDSR's export, releasedCDEsXML-OD.zip")
    _ = parser.add_argument('report', type=Path, help='where the JSON report is written')
    _ = parser.add_argument('--base-url', required=True, help='the service, e.g. http://127.0.0.1:8000')
    _ = parser.add_argument('--time', action='store_true', help='time the routes instead of comparing them')
    _ = parser.add_argument('--drawn', type=int, default=500, help='data elements drawn besides the limit cases')
    _ = parser.add_argument('--workers', type=int, default=8, help='items compared at a time')
    return cast('Arguments', cast('object', parser.parse_args(argv)))


def _header(args: Arguments, export: rd.Export, items: Work) -> Json:
    with args.export.open('rb') as file:
        digest = hashlib.file_digest(file, 'sha256').hexdigest()
    kinds = Counter(kind for kind, _ in items.parts)
    return {
        'export': {'file': str(args.export), 'version': export.version, 'sha256': digest},
        'service': args.base_url,
        'rows': export.rows,
        'repeatedPairs': export.repeated,
        'sample': {
            'rule': f'the {args.drawn} lowest SHA-256 of id@version, and one data element for each limit case',
            'drawn': [rd.label(pair) for pair in export.drawn],
            'limitCases': {case: rd.label(pair) for case, pair in sorted(export.limits.items())},
            'dataElements': len(items.elements),
            'parts': dict(kinds),
        },
        'coverage': rd.coverage(export),
    }


def _compared(args: Arguments, export: rd.Export, service: Service, items: Work) -> tuple[Json, list[str]]:
    run = Run(export, service, Release(service))
    compare(run, items, args.workers)
    routes = {
        route: {'compared': count, 'equal': run.report.equal[route]}
        for route, count in sorted(run.report.compared.items())
    }
    found = {'release': run.release.name, 'routes': routes, 'references': dict(run.report.checks)}
    return {**found, 'notCompared': list(NOT_COMPARED)}, sorted(run.report.failures)


def main(argv: Sequence[str] | None = None) -> int:
    args = _arguments(argv)
    export = rd.read(args.export, args.drawn)
    items = work(export)
    service = Service(args.base_url)
    if args.time:
        measured, failures = timings(service, requests(items))
        found: Json = {'milliseconds': measured}
    else:
        found, failures = _compared(args, export, service, items)
    document = {**_header(args, export, items), **found, 'failureCount': len(failures), 'failures': failures}
    _ = args.report.write_text(json.dumps(document, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    for failure in failures[:SHOWN]:
        _ = sys.stderr.write(f'{failure}\n')
    _ = sys.stdout.write(f'{len(items.elements)} data elements checked, {len(failures)} failures: {args.report}\n')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
