# pyright: reportAny=false, reportExplicitAny=false
"""A4's check for parents and children (#35; docs/DECISIONS.md, D5 and D6), and the lists after them: the routes
through HTTP on a loaded state, against the reference reading and EVS's recordings, timed.

Usage: python -m scripts.check_a4 <state-dir> <cut.json> <report.json> --base-url URL [--passes N] [--untimed]

Against `oncospec serve` at `--base-url`, serving the state `<state-dir>`'s manifest names (its terminology and
version, read pinned). The set of concepts is fixed by rule, from the files, before anything is timed:

1. the codes of `<cut.json>` (`scripts/cut_recordings.py`) that the state has a concept for;
2. the ten concepts of the state with the most children, and the ten with the most parents (counted in
   `parents.jsonl` as distinct related codes; a tie goes to the lower code number).

For each concept, both lists are walked from the first page by `next` to the end: once to warm up and compare,
untimed, then `--passes` times (default 5), each page timed (`time.perf_counter`) on one kept-alive connection.

A failure is:
- an answer that is not 200;
- a page that is not the reference's page after the same code (`reference_queries.Reference.parents`/`children`, limit
  100): the items' codes and edges, each item's summary and `childCount` (A2's projection of the reference's document
  and the number of its children in `parents.jsonl`, or `code` and `edges` alone where it has none), the total, and
  `nextCursor` agreeing with `next`;
- a walk that repeats a code, does not hold the total, or whose `next` goes on past the pages its total needs;
- for a recorded concept whose recording holds `parents` or `children`: our parents as (code, defining) pairs, one per
  edge, that are not the recorded pairs (a recorded pair without `defining` reads as false), or our children's codes
  that are not the recorded children's;
- unless `--untimed`, a list (parents or children) whose pages' p95 is over `LIMIT_MS` (D5).

The report gives `lists`, per list (`parents`, `children`), the pages timed (`n`) and their p50, p95, p99 and max in
milliseconds (the nearest-rank percentile of `scripts.reports`), and `recorded`, the number of recorded concepts
compared; `most_children` and `most_parents`, rule 2's ten each with their `total` and `pages`; the machine with its
load averages (1, 5 and 15 minutes) at the start, before the timed passes (every list is warmed up first) and after
them; and every `failures`, each naming the concept and the list. Exit 1 if there is one. Nothing here changes the set,
the page size or the limit to pass.

A4's ancestors and descendants (#36): the contract of this part, written before its code (tests/test_check_a4.py).
Everything above still holds for parents and children. The same run also walks these lists, each walk being a concept,
`ancestors` or `descendants`, and a `maxDepth` or none, fixed by rule before anything is timed; a walk the rules give
twice is walked once:

3. the descendants of C3262, whole, and of C4817 with `maxDepth=2`; a state without one of the two is a failure;
4. the descendants, whole, of the concept of the state with the most (distinct descendants in `closure.jsonl`; a tie
   goes to the lower code number), and once more with `maxDepth` at the deepest depth that concept's list reaches, the
   bound that filters nothing and still has to be applied to every row;
5. the ancestors of the ten concepts of the state with the most (counted and tied alike), and of the codes of
   `<cut.json>` that the state has a concept for (no recording holds them, so only the reference is compared).

Each walk is warmed up, compared and timed as above, by `next` from the first page, against
`Reference.ancestors`/`descendants` (with the walk's `max_depth`; limit 100): an item is A2's summary of the
reference's document with `stage` (D45, computed by `release_reader.stage`, apart from the service's own), or its
`code` alone, and its `depth`; `next` is None with `nextCursor`, and else holds that cursor
and the walk's `maxDepth` (`?cursor=...` or `?maxDepth=N&cursor=...`). The other failures of a walk are those
above. Unless `--untimed`, these are failures too, each over `LIMIT_MS` at p95:

- the pages of all ancestors walks, and of all descendants walks (the failure names the list);
- apart, for rule 4's concept: its whole walk's pages that hold an item of the widest depth, the depth with the most
  rows in that concept's list, a tie going to the lower depth (`widest`, the worst pages: a miss there is a miss
  although the list passes), and all pages of its `maxDepth` walk (`bounded`). Each such failure names the concept
  and `descendants`.

The report adds:
- `lists.ancestors` and `lists.descendants`: `n`, `p50`, `p95`, `p99`, `max` over their walks' timed pages;
- `fixed`: rule 3's two, in that order, each `code`, `max_depth` (None for none), `total` and `pages`;
- `most_descendants`: `code`, `total`, `pages`, `depth` (the deepest); `widest_depth` and `widest_rows` (the widest
  depth and its rows); `widest` and `rest`, the timed summary of the whole walk's pages with and without an item of the
  widest depth (`{'n': 0}` where there is none); and `bounded`, the `maxDepth` walk's `max_depth`, `total`, `pages`
  and timed summary;
- `most_ancestors`: rule 5's ten, each `code`, `total`, `pages`;
- `deprecated_without_retired`: the codes, by number, of the state's concepts that are `owl:deprecated` without the
  concept status (P310) `Retired_Concept`. Information, not a failure.

A4's paths (#37). The same run also walks the paths of a set fixed by rule (each concept once):

6. the ten concepts of the state with the most paths to a root, counted over the distinct parent pairs of
   `parents.jsonl` (a tie to the lower code number), the concept with the longest path (in concepts; tied alike), and
   the codes of `<cut.json>` that the state has a concept for (no recording holds paths, so only the reference is
   compared).

Each walk is warmed up, compared and timed as above, against `Reference.paths` at each page's offset (limit 100): a
page agrees when its `paths` (each `{"codes": [...]}`), its `concepts` (every code on the page once, by number, as
A4's item above), its total and `next`/`nextCursor` (`?cursor=...`) are the reference's; a walk fails that serves a
path twice or does not hold its total. Unless `--untimed`, the p95 of all paths pages is held to `LIMIT_MS`, and so,
on a line of its own, is that of the pages of the concept with the most paths (the advisor's pass rule on #37: one
limit, the worst concept reported apart so the whole does not hide it).

The report adds `lists.paths`; `most_paths`, rule 6's ten, each `code`, `total`, `pages`; `longest_path`, its `code`,
`length`, `total` and `pages`; and `worst_paths`, the concept with the most paths, its `code`, `total`, `pages` and
timed summary.
"""

import argparse
from collections import Counter
import http.client
import json
import math
import os
from pathlib import Path
import platform
import sys
import time
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast
from urllib.parse import urlsplit

from oncospec.hierarchy import ReachedPage
from oncospec.service.hierarchy import PAGE
from oncospec.service.terminology import concept_view
from scripts.reference_queries import Reference
from scripts.release_reader import stage
from scripts.reports import finish
from scripts.reports import summary

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Sequence

    from oncospec.hierarchy import PathPage
    from oncospec.hierarchy import RelatedPage

LIMIT_MS: Final = 300.0
"""D5's limit for an A4 page, at the 95th percentile."""

LISTS: Final = ('parents', 'children')
REACHED: Final = ('ancestors', 'descendants')
TIMED: Final = (*LISTS, *REACHED, 'paths')
FIXED: Final = (('C3262', None), ('C4817', 2))
"""Rule 3: the descendants walks every state has, with their `maxDepth`."""
_MOST: Final = 10
_RETIRED: Final = 'Retired_Concept'

type _Walk = tuple[str, str, int | None]
"""A walk: the concept, the list and its `maxDepth` (None for none)."""


def _number(code: str) -> int:
    return int(code[1:])


def _ten(count: Counter[str], concepts: frozenset[str], size: int = _MOST) -> list[str]:
    """The concepts of the state with the highest counts, ties by the lower number."""
    ranked = sorted(
        ((code, total) for code, total in count.items() if code in concepts),
        key=lambda item: (-item[1], _number(item[0])),
    )
    return [code for code, _ in ranked[:size]]


def most_linked(state_dir: Path, concepts: frozenset[str]) -> dict[str, list[str]]:
    """Rule 2, and the counts of rules 4 and 5: per list, the concepts of the state with the most distinct related
    codes (ten each; one for descendants), ties by the lower number."""
    pairs: set[tuple[str, str]] = set()
    with (state_dir / 'parents.jsonl').open(encoding='utf-8') as lines:
        for line in lines:
            row = json.loads(line)
            pairs.add((row['code'], row['parent']))
    above: Counter[str] = Counter()
    below: Counter[str] = Counter()
    with (state_dir / 'closure.jsonl').open(encoding='utf-8') as lines:
        for line in lines:
            row = json.loads(line)
            above[row['descendant']] += 1
            below[row['ancestor']] += 1
    return {
        'parents': _ten(Counter(code for code, _ in pairs), concepts),
        'children': _ten(Counter(parent for _, parent in pairs), concepts),
        'ancestors': _ten(above, concepts),
        'descendants': _ten(below, concepts, 1),
    }


def path_counts(state_dir: Path, concepts: frozenset[str]) -> tuple[list[str], str | None, int]:
    """Rule 6: the ten concepts of the state with the most paths to a root (over the distinct parent pairs of
    `parents.jsonl`), and the concept with the longest path, with that path's length in concepts; ties by the lower
    number. The builder refuses a cycle, so every path ends."""
    above: dict[str, set[str]] = {}
    with (state_dir / 'parents.jsonl').open(encoding='utf-8') as lines:
        for line in lines:
            row = json.loads(line)
            above.setdefault(row['code'], set()).add(row['parent'])
    count: dict[str, int] = {}
    length: dict[str, int] = {}
    for code in concepts:
        _count_up(above, code, count, length)
    longest = min(concepts, key=lambda code: (-length[code], _number(code)), default=None)
    return _ten(Counter({code: count[code] for code in concepts}), concepts), longest, length.get(longest or '', 0)


def _count_up(above: dict[str, set[str]], code: str, count: dict[str, int], length: dict[str, int]) -> None:
    """The paths up from `code` and from each code above it, counted and measured once each, its parents first; by a
    stack, since a path can be longer than Python's recursion."""
    pending = [code]
    while pending:
        last = pending[-1]
        waiting = [parent for parent in above.get(last, ()) if parent not in count]
        if waiting:
            pending.extend(waiting)
            continue
        _ = pending.pop()
        parents = above.get(last, set())
        count[last] = sum(count[parent] for parent in parents) or 1
        length[last] = 1 + max((length[parent] for parent in parents), default=0)


def deprecated_without_retired(state_dir: Path) -> list[str]:
    """The concepts marked `owl:deprecated` without the status `Retired_Concept`, by number."""
    found: list[str] = []
    with (state_dir / 'concepts.jsonl').open(encoding='utf-8') as lines:
        for line in lines:
            concept = json.loads(line)
            codes = {(entry['code'], entry['value']) for entry in concept['annotations']}
            if any(code == 'owl:deprecated' for code, _ in codes) and ('P310', _RETIRED) not in codes:
                found.append(concept['code'])
    return sorted(found, key=_number)


_PROBLEM: Final = 'application/problem+json'


class Client:
    """GETs on one kept-alive connection, each timed, each with its body read as JSON where it is 200 or a problem
    (RFC 9457), else None. The server closes it after a few idle seconds (uvicorn: 5), and comparing a list with the
    reference can take longer: a GET that finds it closed connects again and asks once more, timed from the second
    asking."""

    def __init__(self, base_url: str) -> None:
        parts = urlsplit(base_url)
        self.prefix: Final = parts.path.rstrip('/')
        self.connection: Final = http.client.HTTPConnection(parts.hostname or '127.0.0.1', parts.port or 80, timeout=10)
        self.dropped: int = 0
        """How often it connected again."""

    def get(self, path: str) -> tuple[int, Any, float]:
        try:
            return self._get(path)
        except http.client.RemoteDisconnected, ConnectionResetError, BrokenPipeError:
            self.connection.close()  # the next request opens it again
            self.dropped += 1
            return self._get(path)

    def _get(self, path: str) -> tuple[int, Any, float]:
        started = time.perf_counter()
        self.connection.request('GET', f'{self.prefix}{path}')
        response = self.connection.getresponse()
        body = response.read()
        seconds = time.perf_counter() - started
        parsed = response.status == http.HTTPStatus.OK or response.getheader('Content-Type') == _PROBLEM
        return response.status, json.loads(body) if parsed else None, seconds


def reference_item(code: str, document: dict[str, Any] | None) -> dict[str, Any]:
    """An A4 or A5 item's concept, read apart from the service's own: A2's summary of the reference's document, its
    semantic types (P106) read here, with `stage` (D45) from its `owl:deprecated` true and its concept statuses (P310);
    its `code` alone where the state has none."""
    if document is None:
        return {'code': code}
    deprecated = any(
        annotation['code'] == 'owl:deprecated' and annotation['value'] == 'true'
        for annotation in document['annotations']
    )
    statuses = [annotation['value'] for annotation in document['annotations'] if annotation['code'] == 'P310']
    summary = concept_view(document, 'summary')
    _ = summary.pop('semanticTypes', None)
    types = [annotation['value'] for annotation in document['annotations'] if annotation['code'] == 'P106']
    return {**summary, **({'semanticTypes': types} if types else {}), 'stage': stage(statuses, deprecated=deprecated)}


def _expected(page: RelatedPage | ReachedPage) -> list[dict[str, Any]]:
    if isinstance(page, ReachedPage):
        return [{**reference_item(item.code, item.document), 'depth': item.depth} for item in page.reached]
    return [
        {
            **reference_item(item.code, item.document),
            **({} if item.children is None else {'childCount': item.children}),
            'edges': list(item.edges),
        }
        for item in page.related
    ]


def _path(root: str, walk: _Walk) -> str:
    code, name, depth = walk
    return f'{root}/{code}/{name}' + ('' if depth is None else f'?maxDepth={depth}')


def walk_list(client: Client, first: str, name: str) -> tuple[list[Any] | None, list[tuple[float, Any]], str | None]:
    """Every page of one list from `first` by `next`: the answers, each with its time, or the failure that stopped it.
    A walk ends after the pages its first answer's total needs, and one more: a `next` that goes on past them fails
    the walk rather than running for ever."""
    answers: list[Any] = []
    timed: list[tuple[float, Any]] = []
    path: str | None = first
    pages: int | None = None
    while path is not None:
        if pages is not None and len(answers) > pages:
            return None, timed, f'{name}: next goes on past the {pages} pages of its total'
        status, body, seconds = client.get(path)
        if status != http.HTTPStatus.OK:
            return None, timed, f'{name}: HTTP {status} for {path}'
        answers.append(body)
        timed.append((seconds, body))
        pages = pages or max(1, math.ceil(body['total'] / PAGE))
        path = body['next']
    return answers, timed, None


def _page_failures(answer: dict[str, Any], page: RelatedPage | ReachedPage, walk: _Walk, where: str) -> list[str]:
    """Failures of one page against the reference's page after the same key."""
    _, name, depth = walk
    failures: list[str] = []
    if answer[name] != _expected(page):
        failures.append(f'{where}: the items differ from the reference')
    if answer['total'] != page.total:
        failures.append(f'{where}: total {answer["total"]}, the reference {page.total}')
    cursor, following = answer['nextCursor'], answer['next']
    query = '?' if depth is None else f'?maxDepth={depth}&'
    if (cursor is None) != (following is None) or (
        cursor is not None and not following.endswith(f'{query}cursor={cursor}')
    ):
        failures.append(f'{where}: nextCursor does not agree with next')
    return failures


def _compared(answers: list[Any], walk: _Walk, read: Callable[..., RelatedPage | ReachedPage]) -> list[str]:
    """Failures of one walked list against the reference's pages, and of the walk itself."""
    code, name, depth = walk
    failures: list[str] = []
    after: str | tuple[int, str] | None = None
    extra = {} if name in LISTS or name == 'ancestors' else {'max_depth': depth}
    for number, answer in enumerate(answers):
        page = read(code, after=after, limit=PAGE, **extra)
        failures.extend(_page_failures(answer, page, walk, f'{name} of {code}, page {number + 1}'))
        after = page.after
    served = [item['code'] for answer in answers for item in answer[name]]
    if len(served) != len(set(served)):
        failures.append(f'{name} of {code}: a code is served twice')
    if len(served) != answers[0]['total']:
        failures.append(f'{name} of {code}: {len(served)} served, total {answers[0]["total"]}')
    return failures


def _compared_paths(answers: list[Any], code: str, reference: Reference) -> list[str]:
    """Failures of one walked paths list against the reference's pages by offset, and of the walk itself."""
    failures: list[str] = []
    offset = 0
    for number, answer in enumerate(answers):
        page = reference.paths(code, offset=offset, limit=PAGE)
        failures.extend(_paths_page_failures(answer, page, f'paths of {code}, page {number + 1}'))
        offset = page.after or 0  # past the last page, the reference starts again, so a page more differs
    served = [tuple(entry['codes']) for answer in answers for entry in answer['paths']]
    if len(served) != len(set(served)):
        failures.append(f'paths of {code}: a path is served twice')
    if len(served) != answers[0]['total']:
        failures.append(f'paths of {code}: {len(served)} served, total {answers[0]["total"]}')
    return failures


def _paths_page_failures(answer: dict[str, Any], page: PathPage, where: str) -> list[str]:
    """Failures of one page of paths against the reference's page at the same offset."""
    failures: list[str] = []
    if answer['paths'] != [{'codes': list(codes)} for codes in page.paths]:
        failures.append(f'{where}: the paths differ from the reference')
    if answer['concepts'] != [
        {
            **reference_item(near, page.documents[near]),
            **({'childCount': page.below[near]} if near in page.below else {}),
        }
        for near in sorted(page.documents, key=_number)
    ]:
        failures.append(f'{where}: the concepts differ from the reference')
    if answer['total'] != page.total:
        failures.append(f'{where}: total {answer["total"]}, the reference {page.total}')
    cursor, following = answer['nextCursor'], answer['next']
    if (cursor is None) != (following is None) or (cursor is not None and not following.endswith(f'?cursor={cursor}')):
        failures.append(f'{where}: nextCursor does not agree with next')
    return failures


def _recorded(answers: list[Any], name: str, code: str, body: dict[str, Any]) -> list[str]:
    """Failures of one list against EVS's recording of the concept, where it records that list."""
    items = [item for answer in answers for item in answer[name]]
    if name == 'parents':
        ours = sorted((item['code'], edge == 'defining') for item in items for edge in item['edges'])
        theirs = sorted((entry['code'], entry.get('defining', False)) for entry in body['parents'])
    else:
        ours = sorted(item['code'] for item in items)
        theirs = sorted(entry['code'] for entry in body['children'])
    return [] if ours == theirs else [f'{name} of {code}: differs from the recording']


def timed_summary(times: list[float]) -> dict[str, Any]:
    return summary(times) if times else {'n': 0}


class _Check:
    """The walks of one run: their failures, the recorded concepts compared, the timed pages and each walk's size."""

    def __init__(self, client: Client, root: str, reference: Reference, recordings: dict[str, Any]) -> None:
        self.client: Final = client
        self.root: Final = root
        self.reference: Final = reference
        self.recordings: Final = recordings
        self.failures: Final[list[str]] = []
        self.compared: Final[dict[str, int]] = dict.fromkeys(LISTS, 0)
        self.times: Final[dict[str, list[float]]] = {name: [] for name in TIMED}
        self.pages: Final[dict[_Walk, list[tuple[float, Any]]]] = {}
        self.walked: Final[dict[_Walk, tuple[int, int]]] = {}

    def warm(self, walk: _Walk) -> None:
        """The untimed walk: compared with the reference and, where recorded, with the recording."""
        code, name, _ = walk
        answers, _, failure = walk_list(self.client, _path(self.root, walk), name)
        if answers is None:
            self.failures.append(f'{code} {failure}')
            return
        self.walked[walk] = (answers[0]['total'], len(answers))
        if name == 'paths':
            self.failures.extend(_compared_paths(answers, code, self.reference))
            return
        self.failures.extend(_compared(answers, walk, getattr(self.reference, name)))
        body = self.recordings.get(code, {}).get('body', {})
        if name in LISTS and name in body:
            self.compared[name] += 1
            self.failures.extend(_recorded(answers, name, code, body))

    def timed(self, walk: _Walk) -> None:
        code, name, _ = walk
        _, timed, failure = walk_list(self.client, _path(self.root, walk), name)
        self.times[name].extend(seconds for seconds, _ in timed)
        self.pages.setdefault(walk, []).extend(timed)
        if failure is not None:
            self.failures.append(f'{code} {failure}')

    def judged(self, label: str, part: dict[str, Any], *, untimed: bool) -> dict[str, Any]:
        """`part`, a timed summary; a p95 over the limit is a failure named by `label`."""
        if not untimed and part['n'] and part['p95'] > LIMIT_MS:
            self.failures.append(f'{label}: p95 {part["p95"]} ms a page, over the limit of {LIMIT_MS} ms')
        return part

    def lists(self, *, untimed: bool) -> dict[str, dict[str, Any]]:
        """Per list, the timed pages' summary (with the recorded concepts compared for parents and children); a missed
        limit is a failure."""
        parts = {name: self.judged(name, timed_summary(self.times[name]), untimed=untimed) for name in TIMED}
        for name in LISTS:
            parts[name]['recorded'] = self.compared[name]
        return parts

    def entry(self, walk: _Walk) -> dict[str, Any]:
        total, pages = self.walked.get(walk, (None, None))
        return {'code': walk[0], 'total': total, 'pages': pages}

    def most_descendants(self, code: str, depths: Counter[int], *, untimed: bool) -> dict[str, Any]:
        """Rule 4's report: the whole walk, its pages with and without an item of the widest depth (the one with the
        most rows, a tie to the lower), and the walk within the deepest depth, each part judged."""
        deepest = max(depths, default=1)
        widest, rows = min(depths.items(), key=lambda item: (-item[1], item[0]), default=(1, 0))
        whole: _Walk = (code, 'descendants', None)
        bounded: _Walk = (code, 'descendants', deepest)
        pages = self.pages.get(whole, [])
        holds = [seconds for seconds, body in pages if any(item['depth'] == widest for item in body['descendants'])]
        rest = [seconds for seconds, body in pages if all(item['depth'] != widest for item in body['descendants'])]
        label = f'descendants of {code}'
        within = [seconds for seconds, _ in self.pages.get(bounded, [])]
        return {
            **self.entry(whole),
            'depth': deepest,
            'widest_depth': widest,
            'widest_rows': rows,
            'widest': self.judged(f'{label}, pages of depth {widest}', timed_summary(holds), untimed=untimed),
            'rest': timed_summary(rest),
            'bounded': {
                'max_depth': deepest,
                **{key: value for key, value in self.entry(bounded).items() if key != 'code'},
                **self.judged(f'{label} within depth {deepest}', timed_summary(within), untimed=untimed),
            },
        }

    def worst_paths(self, code: str, *, untimed: bool) -> dict[str, Any]:
        """Rule 6's concept with the most paths: its walk, its pages' timed summary judged on a line of its own."""
        walk: _Walk = (code, 'paths', None)
        times = [seconds for seconds, _ in self.pages.get(walk, [])]
        return {**self.entry(walk), **self.judged(f'paths of {code}', timed_summary(times), untimed=untimed)}


def _walks(reference: Reference, recorded: list[str], most: dict[str, list[str]]) -> tuple[list[_Walk], list[str]]:
    """Every walk the rules give, each once, and the failures of rule 3's codes the state lacks."""
    near = list(dict.fromkeys([*recorded, *most['parents'], *most['children']]))
    walks: list[_Walk] = [(code, name, None) for code in near for name in LISTS]
    missing = [f'{code} descendants: no concept of the state' for code, _ in FIXED if code not in reference.concepts]
    walks += [(code, 'descendants', depth) for code, depth in FIXED if code in reference.concepts]
    for code in most['descendants']:
        walks += [(code, 'descendants', None), (code, 'descendants', _deepest(reference, code))]
    walks += [(code, 'ancestors', None) for code in dict.fromkeys([*most['ancestors'], *recorded])]
    walks += [(code, 'paths', None) for code in dict.fromkeys([*most['paths'], *recorded])]
    return list(dict.fromkeys(walks)), missing


def _deepest(reference: Reference, code: str) -> int:
    return max((depth for depth, _ in reference.below(code)), default=1)


def run(options: argparse.Namespace) -> dict[str, Any]:
    start = os.getloadavg()  # before this script's own work: reading the files, the warm-up walks
    state_dir = cast('Path', options.state_dir)
    manifest = json.loads((state_dir / 'manifest.json').read_text(encoding='utf-8'))
    reference = Reference(state_dir)
    recordings = json.loads(cast('Path', options.cut).read_text(encoding='utf-8'))['concepts']
    recorded = sorted((code for code in recordings if code in reference.concepts), key=_number)
    most = most_linked(state_dir, reference.concepts)
    most_paths, longest, length = path_counts(state_dir, reference.concepts)
    most['paths'] = [*most_paths, *([] if longest is None else [longest])]
    walks, missing = _walks(reference, recorded, most)
    root = f'/terminology/{manifest["terminology"]}@{manifest["version"]}/concepts'
    check = _Check(Client(cast('str', options.base_url)), root, reference, recordings)
    check.failures.extend(missing)
    loads = walk_all(check.client, walks, (check.warm, check.timed), options.passes)
    lists = check.lists(untimed=options.untimed)
    top = most['descendants'][0] if most['descendants'] else None
    return {
        **report_head(manifest, options, (start, *loads), LIMIT_MS),
        'concepts': len({walk[0] for walk in walks}),
        **{f'most_{name}': [check.entry((code, name, None)) for code in most[name]] for name in LISTS},
        'fixed': [
            {**check.entry((code, 'descendants', depth)), 'max_depth': depth}
            for code, depth in FIXED
            if code in reference.concepts
        ],
        'most_descendants': None
        if top is None
        else check.most_descendants(top, Counter(depth for depth, _ in reference.below(top)), untimed=options.untimed),
        'most_ancestors': [check.entry((code, 'ancestors', None)) for code in most['ancestors']],
        'most_paths': [check.entry((code, 'paths', None)) for code in most_paths],
        'longest_path': None if longest is None else {**check.entry((longest, 'paths', None)), 'length': length},
        'worst_paths': None if not most_paths else check.worst_paths(most_paths[0], untimed=options.untimed),
        'deprecated_without_retired': deprecated_without_retired(state_dir),
        'lists': lists,
        'failures': check.failures,
    }


def walk_all[W](
    client: Client, walks: list[W], steps: tuple[Callable[[W], None], Callable[[W], None]], passes: int
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Every walk warmed up once, then `passes` timed passes over them all; the load averages before the passes and
    after them. The client's connection is closed at the end, also on a failure."""
    warm, timed = steps
    try:
        for walk in walks:
            warm(walk)
        before = os.getloadavg()
        for _ in range(passes):
            for walk in walks:
                timed(walk)
        after = os.getloadavg()
    finally:
        client.connection.close()
    return before, after


def report_head(
    manifest: dict[str, Any], options: argparse.Namespace, loads: tuple[tuple[float, ...], ...], limit_ms: float
) -> dict[str, Any]:
    """What a check's report begins with: the machine and its load averages at the start, before the timed passes and
    after them; the state; the passes; whether it was timed; and the limit."""
    start, before, after = loads
    return {
        'machine': {
            'platform': platform.platform(),
            'cpus': os.cpu_count(),
            'load': {'start': list(start), 'before': list(before), 'after': list(after)},
        },
        'state': {'terminology': manifest['terminology'], 'version': manifest['version']},
        'passes': options.passes,
        'timed': not options.untimed,
        'limit_ms': limit_ms,
    }


def _positive(text: str) -> int:
    count = int(text)
    if count < 1:
        raise argparse.ArgumentTypeError(f'{count}: at least 1')
    return count


def command(
    description: str,
    argv: Sequence[str],
    run_with: Callable[[argparse.Namespace], dict[str, Any]],
    *,
    source: str = 'state_dir',
    second: str | None = 'cut',
) -> int:
    """A check's command line: `<state-dir> <cut.json> <report.json> --base-url URL [--passes N] [--untimed]`, with
    `source` and `second` naming the first two arguments where they are not a state's directory and a cut of the
    recordings, and without the second where it is None. Its report is written by `reports.finish`."""
    parser = argparse.ArgumentParser(description=description)
    _ = parser.add_argument('state_dir', type=Path, metavar=source)
    if second is not None:
        _ = parser.add_argument('cut', type=Path, metavar=second)
    _ = parser.add_argument('report', type=Path)
    _ = parser.add_argument('--base-url', required=True)
    _ = parser.add_argument('--passes', type=_positive, default=5)
    _ = parser.add_argument('--untimed', action='store_true')
    options = parser.parse_args(argv)
    return finish(cast('Path', options.report), run_with(options))


def main(argv: Sequence[str]) -> int:
    return command("A4's check of its lists through HTTP (D5).", argv, run)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
