"""Compare the service's M1.1 answers with the NCIt release file itself (#85, row 6, correctness).

Usage: uv run python -m scripts.compare_release <Thesaurus.owl> <base-url>... <report.json> [--sample N --seed S]
       [--workers W]

The release is read by `scripts/release_reader.py`, which shares no code with the service or the builder. Each
concept's A2 full view, its A4 lists (parents, children, ancestors, descendants, paths) and its A5 relationships, and
the release's top concepts (A17), are read through HTTP from `<base-url>/terminology/ncit@<version>/...`, every page,
and compared field by field; `members` compares which members each object has, so that one the file does not give is a
difference. Without a sample, every code number up to the file's highest that no class has is asked for too, and must
be unknown. With several base URLs the concepts are dealt out, one process for each URL, `--workers` at a time in
each. The report counts, per route and field, what was compared and what was equal, and lists every difference with
its code and request. The exit code is 1 on any difference.
"""

from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures import ThreadPoolExecutor
import dataclasses
import functools
import hashlib
import http.client
import json
from pathlib import Path
import random
import sys
import threading
from typing import TYPE_CHECKING
from typing import cast
import urllib.parse

from scripts import release_reader as rr

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Sequence

type Item = rr.Item
ABSENT = '<absent>'
SCALARS = ('code', 'name', 'status', 'semanticTypes', 'deprecated', 'stage')
ENTRY_LISTS = ('synonyms', 'definitions', 'properties')
PAGE_MEMBERS = ('state', 'license', 'code', 'total', 'next', 'nextCursor')
NOT_COMPARED = (
    "A2's summary view: only the full view is read; the summary fields are compared inside it and in A4's items.",
    "`license`'s content: the release file states none (D16). That each answer has the member is compared.",
    "A concept above the file's highest code number: only the numbers up to it are asked for.",
    'The filters `maxDepth` (descendants), `kind` and `direction` (relationships): only the unfiltered walks.',
    'The order of the entries of `synonyms`, `definitions` and `properties`, and of the axioms on one: the contract '
    + 'states none, so they are compared as multisets; the qualifiers of an axiom are compared in file order.',
    'The `current` alias, `Content-Location`, HEAD, `ETag`, `Cache-Control`, CORS and `traceparent`: not content.',
    '`owl:disjointWith`: no M1.1 route serves it.',
    'Roles a concept inherits from its ancestors: A5 serves own roles only (the owner, 2026-12-24).',
)

ASSUMPTIONS = (
    'A concept is an `owl:Class` with `rdf:about` under `rdf:RDF`; what an `rdf:Description` annotates is the '
    + "class's where one is declared, else no concept's, and A2 answers `unknown-concept` for its code.",
    "An entry's `code` is the property's local name in NCIt's namespace, else `prefix:local` by the file's "
    + 'prefixes; its `type` is the label the file declares for the property (`xRef` for `oboInOwl:hasDbXref`), '
    + 'else its local name (`owl:deprecated`).',
    "Every annotation of a class appears exactly once: one whose value is text in A2's full view, among "
    + '`synonyms`, `definitions` and `properties` (the NHC0 entry too); one whose value is a concept (an '
    + 'association) only as an A5 relationship, so an association served among `properties` is a difference '
    + '(`associations-in-properties`).',
    'An empty `synonyms`, `definitions` or `properties` may be absent or `[]`.',
    '`name` is the first P108, `status` every P310 and `semanticTypes` every P106 in file order, `deprecated` an '
    + '`owl:deprecated` of `true`.',
    '`stage` is `retired` for an `owl:deprecated` of `true` or the status `Retired_Concept`, else `obsolete` for '
    + '`Obsolete_Concept`, else `deprecated` for `Deprecated_Concept`, else `active` (D45).',
    'A `defining` parent is a named class directly in the intersection of an `owl:equivalentClass`; one inside a '
    + 'union is no parent.',
    "A role's `expression` numbers the class's `rdfs:subClassOf` and `owl:equivalentClass` elements together, in "
    + 'file order, from 0; `nesting` names each intersection and union on the way, with the member number from 0. An '
    + 'incoming role carries the place in its subject.',
)


@dataclasses.dataclass(frozen=True, slots=True)
class ListRoute:
    """An A4 or A5 list: its path's last part (also the key of its items), the fields compared, the items."""

    name: str
    fields: tuple[str, ...]
    expected: Callable[[rr.Release, str], list[Item]]


SUMMARY_FIELDS = ('name', 'status', 'semanticTypes', 'deprecated', 'stage')
LIST_ROUTES = (
    ListRoute(
        'parents', ('code', 'edges', 'childCount', *SUMMARY_FIELDS), lambda r, c: rr.related(r, rr.parents(r, c))
    ),
    ListRoute(
        'children', ('code', 'edges', 'childCount', *SUMMARY_FIELDS), lambda r, c: rr.related(r, r.children.get(c, {}))
    ),
    ListRoute('ancestors', ('code', 'depth', *SUMMARY_FIELDS), lambda r, c: rr.reached(r, c, None)),
    ListRoute('descendants', ('code', 'depth', *SUMMARY_FIELDS), lambda r, c: rr.reached(r, c, r.children)),
    ListRoute('paths', ('codes',), lambda r, c: [{'codes': path} for path in rr.paths(r, c)]),
    ListRoute(
        'relationships',
        ('direction', 'kind', 'concept', 'in', 'expression', 'nesting'),
        rr.relationships,
    ),
)
TOP_CONCEPTS = ListRoute('topConcepts', ('code', 'childCount', *SUMMARY_FIELDS), lambda r, _: rr.top_concepts(r))
"""A17's list, of the release and of no concept: its answers name none."""


@dataclasses.dataclass(frozen=True, slots=True)
class At:
    """Where an observation is made: the route, the concept ('' for the release's own list) and the request."""

    route: str
    code: str
    request: str


@dataclasses.dataclass(frozen=True, slots=True)
class Observation:
    """One field of one route of one concept: equal (no difference), or the difference."""

    at: At
    field: str
    difference: object = None


def _same(expected: object, served: object) -> bool:
    """Equal as JSON: `true` is not `1`, and the order of an object's keys does not count."""
    return json.dumps(expected, sort_keys=True) == json.dumps(served, sort_keys=True)


def _scalar(at: At, field: str, expected: object, served: object) -> Observation:
    return Observation(at, field, None if _same(expected, served) else {'expected': expected, 'served': served})


def _listed(at: At, field: str, expected: list[object], served: list[object]) -> Observation:
    return Observation(at, field, None if _same(expected, served) else _first_difference(expected, served))


def _multiset(at: At, field: str, expected: list[object], served: object) -> Observation:
    if not isinstance(served, list):
        return Observation(at, field, {'expected': 'a list', 'served': served})
    return Observation(at, field, _multiset_difference(expected, cast('list[object]', served)))


class Client:
    """GET through HTTP/1.1 with one kept-alive connection per thread."""

    def __init__(self, base_url: str, timeout: float = 120.0) -> None:
        parts = urllib.parse.urlsplit(base_url)
        self._netloc: str = parts.netloc
        self._prefix: str = parts.path.rstrip('/')
        self._timeout: float = timeout
        self._local: threading.local = threading.local()

    def _connection(self) -> http.client.HTTPConnection:
        connection = cast('http.client.HTTPConnection | None', getattr(self._local, 'connection', None))
        if connection is None:
            connection = http.client.HTTPConnection(self._netloc, timeout=self._timeout)
            self._local.connection = connection
        return connection

    def get(self, path: str) -> tuple[int, object]:
        """The status and the decoded JSON body; one retry on a dropped connection."""
        for attempt in (1, 2):
            try:
                return self._get(path)
            except http.client.HTTPException, OSError:
                self._connection().close()
                self._local.connection = None
                if attempt == 2:  # noqa: PLR2004 - the second try
                    raise
        raise AssertionError  # pragma: no cover - the loop returns or raises

    def _get(self, path: str) -> tuple[int, object]:
        connection = self._connection()
        connection.request('GET', self._prefix + path)
        response = connection.getresponse()
        body = response.read()
        return response.status, json.loads(body) if body else None


def _field(items: Sequence[Item], field: str) -> list[object]:
    return [item.get(field, ABSENT) for item in items]


def _first_difference(expected: list[object], served: list[object]) -> dict[str, object]:
    index = next((i for i, (a, b) in enumerate(zip(expected, served, strict=False)) if not _same(a, b)), None)
    index = min(len(expected), len(served)) if index is None else index
    return {
        'index': index,
        'expected': expected[index] if index < len(expected) else ABSENT,
        'served': served[index] if index < len(served) else ABSENT,
        'expectedLength': len(expected),
        'servedLength': len(served),
    }


def _canonical(values: Sequence[object]) -> Counter[str]:
    """Entries as a multiset of canonical JSON; an entry's axioms are a multiset too."""
    texts: list[str] = []
    for value in values:
        entry = dict(cast('Item', value)) if isinstance(value, dict) else {'notAnObject': value}
        axioms = entry.get('axioms')
        if isinstance(axioms, list):
            entry['axioms'] = sorted(json.dumps(axiom, sort_keys=True) for axiom in cast('list[object]', axioms))
        texts.append(json.dumps(entry, sort_keys=True))
    return Counter(texts)


def _multiset_difference(expected: Sequence[object], served: Sequence[object]) -> dict[str, object] | None:
    wanted, got = _canonical(expected), _canonical(served)
    if wanted == got:
        return None
    return {'missing': sorted((wanted - got).elements()), 'extra': sorted((got - wanted).elements())}


def _list_of(value: object) -> list[object]:
    return cast('list[object]', value) if isinstance(value, list) else []


def _state(release: rr.Release) -> Item:
    state: Item = {'terminology': 'ncit', 'version': release.version}
    if release.date is not None:
        state['date'] = release.date
    return state


def _kind(body: object) -> str:
    return 'a JSON object' if isinstance(body, dict) else type(body).__name__


def check_concept_view(release: rr.Release, client: Client, base: str, code: str) -> list[Observation]:
    """A2's full view of one concept against the file."""
    at = At('concept', code, f'{base}/concepts/{code}?view=full')
    status, body = client.get(at.request)
    response = _scalar(at, 'response', [200, 'a JSON object'], [status, _kind(body)])
    if response.difference is not None:
        return [response]
    answer = cast('Item', body)
    served = cast('Item', answer.get('concept', {}))
    expected = rr.concept_view(release, code)
    out = [response, _scalar(at, 'state', _state(release), answer.get('state', ABSENT))]
    out += [_scalar(at, name, expected.get(name, ABSENT), served.get(name, ABSENT)) for name in SCALARS]
    members = [['concept', 'license', 'state'], _members(expected)]
    out.append(_scalar(at, 'members', members, [sorted(answer), _members(served)]))
    lists = {name: served.get(name, []) for name in ENTRY_LISTS}
    entries = [cast('Item', entry) for entry in _list_of(lists['properties'])]
    associations: list[object] = [entry for entry in entries if entry.get('code') in release.association_codes]
    if associations:
        lists['properties'] = [entry for entry in entries if entry.get('code') not in release.association_codes]
    out += [_multiset(at, name, _list_of(expected[name]), values) for name, values in lists.items()]
    out.append(_multiset(at, 'associations-in-properties', [], associations))
    return out


def _members(concept: Item) -> list[str]:
    """The members of A2's concept, without its lists of entries that hold none: those may be absent."""
    return sorted(name for name, value in concept.items() if name not in ENTRY_LISTS or _list_of(value))


@dataclasses.dataclass(slots=True)
class Walk:
    """Every page of one list, or the status that stopped the walk."""

    request: str
    pages: list[Item] = dataclasses.field(default_factory=list)
    status: int = 200
    stopped: str | None = None


def walk(client: Client, request: str, limit: int) -> Walk:
    """Follow `nextCursor` to the last page, at most `limit` pages."""
    result = Walk(request)
    url = request
    while True:
        status, body = client.get(url)
        if status != 200 or not isinstance(body, dict):  # noqa: PLR2004 - HTTP OK
            result.status, result.stopped = status, url
            return result
        result.pages.append(cast('Item', body))
        cursor = cast('Item', body).get('nextCursor')
        if not isinstance(cursor, str) or len(result.pages) >= limit:
            return result
        url = _next_page(request, cursor)


def _next_page(request: str, cursor: str) -> str:
    return f'{request}?cursor={urllib.parse.quote(cursor)}'


def _page_items(page: Item, key: str) -> list[object]:
    return _list_of(page.get(key))


def _paging_problems(at: At, pages: list[Item], keys: list[str]) -> list[str]:
    """What the pages break of X4: the lists, their size, `next` and `nextCursor`, one `total`, the concept, the end."""
    key = keys[0]
    problems = [
        f'page {i}: no list of `{k}`' for i, p in enumerate(pages) for k in keys if not isinstance(p.get(k), list)
    ]
    problems += [
        f'page {i}: {len(_page_items(p, key))} items'
        for i, p in enumerate(pages[:-1])
        if len(_page_items(p, key)) != rr.PAGE
    ]
    problems += [
        f'page {i}: `next` is not the path of the next page'
        for i, p in enumerate(pages[:-1])
        if p.get('next') != _next_page(at.request, cast('str', p['nextCursor']))
    ]
    last = pages[-1]
    if len(_page_items(last, key)) > rr.PAGE or last.get('next') is not None or last.get('nextCursor') is not None:
        problems.append('the last page read holds more than a page, or names a next one')
    if len({json.dumps(p.get('total')) for p in pages}) != 1 or any(p.get('code', '') != at.code for p in pages):
        problems.append('the pages differ in `total` or `code`')
    return problems


def check_top_concepts(release: rr.Release, client: Client) -> list[Observation]:
    return check_list(release, client, f'/terminology/ncit@{release.version}/top-concepts', '', TOP_CONCEPTS)


def check_list(release: rr.Release, client: Client, request: str, code: str, route: ListRoute) -> list[Observation]:
    """One list of one concept, or the release's own (`code` ''), every page, against the file."""
    expected = route.expected(release, code)
    result = walk(client, request, len(expected) // rr.PAGE + 2)
    at = At(route.name, code, result.request)
    response = _scalar(at, 'response', [200, None], [result.status, result.stopped])
    if response.difference is not None:
        return [response]
    pages = result.pages
    served = [cast('Item', i) for page in pages for i in _page_items(page, route.name)]
    keys = [route.name, 'concepts'] if route.name == 'paths' else [route.name]
    page_members = [member for member in PAGE_MEMBERS if code or member != 'code']
    members = [sorted([*page_members, *keys])] * len(pages) + [sorted(item) for item in expected]
    out = [
        response,
        _scalar(at, 'paging', [], _paging_problems(at, pages, keys)),
        _scalar(at, 'total', len(expected), pages[0].get('total')),
        _scalar(at, 'state', [_state(release)] * len(pages), [p.get('state') for p in pages]),
        _listed(at, 'members', list(members), [sorted(held) for held in [*pages, *served]]),
    ]
    out += [_listed(at, field, _field(expected, field), _field(served, field)) for field in route.fields]
    if route.name == 'paths':
        out.append(_path_concepts(release, at, expected, pages))
    return out


def _path_concepts(release: rr.Release, at: At, expected: list[Item], pages: list[Item]) -> Observation:
    """Each paths page's `concepts`, page by page, against the concepts its expected paths hold."""
    codes = [cast('list[str]', path['codes']) for path in expected]
    wanted: list[object] = []
    for start in range(0, len(codes), rr.PAGE):
        wanted.extend(rr.path_concepts(release, codes[start : start + rr.PAGE]))
    served = [concept for page in pages for concept in _page_items(page, 'concepts')]
    return _listed(at, 'concepts', wanted, served)


def check_concept(release: rr.Release, client: Client, code: str) -> list[Observation]:
    """Every route of M1.1 for one concept."""
    base = f'/terminology/ncit@{release.version}'
    out = check_concept_view(release, client, base, code)
    for route in LIST_ROUTES:
        out += check_list(release, client, f'{base}/concepts/{code}/{route.name}', code, route)
    return out


def check_unknown(release: rr.Release, client: Client, code: str) -> Observation:
    """A code no class of the file has: A2 answers `unknown-concept`."""
    at = At('concept', code, f'/terminology/ncit@{release.version}/concepts/{code}')
    status, body = client.get(at.request)
    kind = cast('Item', body).get('type') if isinstance(body, dict) else None
    return _scalar(at, 'unknown', [404, '/problems/unknown-concept'], [status, kind])


@dataclasses.dataclass(slots=True)
class Report:
    """The counts per route and field, and every difference."""

    counts: dict[str, dict[str, list[int]]] = dataclasses.field(default_factory=dict)
    differences: list[Item] = dataclasses.field(default_factory=list)

    def add(self, observations: list[Observation]) -> None:
        for seen in observations:
            count = self.counts.setdefault(seen.at.route, {}).setdefault(seen.field, [0, 0])
            count[0] += 1
            if seen.difference is None:
                count[1] += 1
                continue
            at = dataclasses.asdict(seen.at)
            self.differences.append({**at, 'field': seen.field, 'difference': seen.difference})

    def merge(self, other: Report) -> None:
        for route, fields in other.counts.items():
            for field, (compared, equal) in fields.items():
                count = self.counts.setdefault(route, {}).setdefault(field, [0, 0])
                count[0] += compared
                count[1] += equal
        self.differences += other.differences

    def document(self, header: Item) -> Item:
        routes = {
            route: {field: {'compared': c[0], 'equal': c[1]} for field, c in sorted(fields.items())}
            for route, fields in sorted(self.counts.items())
        }
        lists = {'assumptions': list(ASSUMPTIONS), 'notCompared': list(NOT_COMPARED)}
        return {**header, 'routes': routes, 'differences': self.differences, **lists}


def draw(release: rr.Release, size: int | None, seed: int) -> list[str]:
    """Every concept by code number, or a seeded random draw of `size` of them."""
    codes = sorted(release.concepts, key=rr.order)
    if size is None:
        return codes
    chosen = random.Random(seed).sample(codes, min(size, len(codes)))  # noqa: S311 - a reproducible draw, not a secret
    return sorted(chosen, key=rr.order)


@dataclasses.dataclass
class Arguments:
    """The command line."""

    owl: Path = Path()
    base_urls: list[str] = dataclasses.field(default_factory=list)
    report: Path = Path()
    sample: int | None = None
    seed: int = 0
    workers: int = 8


def _arguments(argv: Sequence[str] | None) -> Arguments:
    parser = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    _ = parser.add_argument('owl', type=Path, help='the release file, Thesaurus.owl')
    _ = parser.add_argument(
        'base_urls', nargs='+', help='the service, e.g. http://127.0.0.1:8085; one process for each'
    )
    _ = parser.add_argument('report', type=Path, help='where the JSON report is written')
    _ = parser.add_argument('--sample', type=int, help='check a seeded random draw of this many concepts')
    _ = parser.add_argument('--seed', type=int, help='the seed of the draw (0 by default)')
    _ = parser.add_argument('--workers', type=int, help='concepts checked at a time by each process (8 by default)')
    return parser.parse_args(argv, namespace=Arguments())


def run(  # noqa: PLR0913 - the file, the service, what this part checks and how many at a time
    release: rr.Release, client: Client, codes: list[str], absent: list[str], workers: int, *, top: bool
) -> Report:
    """Check every code, `workers` at a time, the codes no class has and, for `top`, the release's top concepts."""
    report = Report()
    with ThreadPoolExecutor(workers) as pool:
        for done, observations in enumerate(pool.map(functools.partial(check_concept, release, client), codes), 1):
            report.add(observations)
            if done % 1000 == 0:
                _ = sys.stderr.write(f'{done} of {len(codes)} concepts, {len(report.differences)} differences\n')
        report.add(list(pool.map(functools.partial(check_unknown, release, client), absent)))
        if top:
            report.add(pool.submit(check_top_concepts, release, client).result())
    return report


def run_part(args: Arguments, part: int) -> tuple[Item, Report]:
    """The report's header, and the report of the concepts dealt to the base URL number `part`."""
    release = rr.read_release(args.owl)
    codes = draw(release, args.sample, args.seed)
    absent = rr.absent_codes(release) if args.sample is None else rr.unknown_codes(release)
    deal = slice(part, None, len(args.base_urls))
    report = run(release, Client(args.base_urls[part]), codes[deal], absent[deal], args.workers, top=part == 0)
    header: Item = {
        'release': {'file': str(args.owl), 'version': release.version, 'date': release.date},
        'service': args.base_urls,
        'concepts': len(release.concepts),
        'checked': len(codes),
        'sample': None if args.sample is None else {'size': len(codes), 'seed': args.seed, 'draw': codes},
        'skipped': release.skipped,
    }
    return header, report


def main(argv: Sequence[str] | None = None) -> int:
    args = _arguments(argv)
    parts = range(len(args.base_urls))
    if len(parts) == 1:
        results = [run_part(args, 0)]
    else:
        with ProcessPoolExecutor(len(parts)) as pool:
            results = list(pool.map(functools.partial(run_part, args), parts))
    header, report = results[0]
    for _, other in results[1:]:
        report.merge(other)
    with args.owl.open('rb') as file:
        cast('Item', header['release'])['sha256'] = hashlib.file_digest(file, 'sha256').hexdigest()
    text = json.dumps(report.document(header), indent=2, ensure_ascii=False)
    _ = args.report.write_text(text + '\n', encoding='utf-8')
    _ = sys.stdout.write(
        f'{header["checked"]} concepts checked, {len(report.differences)} differences: {args.report}\n'
    )
    return 1 if report.differences else 0


if __name__ == '__main__':
    sys.exit(main())
