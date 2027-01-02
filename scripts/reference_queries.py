# pyright: reportAny=false, reportExplicitAny=false
"""A reference evaluation of the read store's queries, in plain Python over a built state directory's files.

It is written from the definitions in `oncospec.queries` (the docstrings), not from the SQL, so that the store's answer
and this one are two independent readings: `tests/test_queries.py` compares them on the fixture, and
`scripts/check_d5.py` on the full release. It returns the dataclasses of `oncospec.queries` and raises its `QueryError`.

`Reference(state_dir)` reads `names.jsonl`, `closure.jsonl`, `roles.jsonl`, `associations.jsonl`, `parents.jsonl` and
`release.json` once, and the concepts' codes and statuses from `concepts.jsonl` in the same pass; the annotations of one
property are read from `concepts.jsonl` the first time a filter names that property (one streaming pass, then kept),
and the documents of a page of parents, children, ancestors, descendants or relationships in one streaming pass of
their own, so the full release's concepts file is never held whole. A search or a completion is one pass over the name
rows.

The paths of a concept (A4) are walked over `parents.jsonl`'s parents, each code's in number order, so they come in the
order of their codes' numbers as tuples; the number of paths up from each code is counted once and kept, and a page's
walk skips whole branches by it.

The relationships of a concept (A5) are the rows of `roles.jsonl` and `associations.jsonl` with it as subject
(outgoing) or as target (incoming), one item per row. Their order is a total order: direction (`DIRECTIONS`), type
(role, then association), the kind's number, the other concept's number, and for a role its `in`, its `expression`,
and its `nesting` as the text `json.dumps(nesting, separators=(',', ':'))`, each step's keys `operator`, `member` in
that order. The keyset, and so the cursor key the store must use alike, is the last item's (direction, type, kind,
other, place text), the place text being `json.dumps({'in': ..., 'expression': ..., 'nesting': ...}, sort_keys=True,
separators=(',', ':'))` for a role and `''` for an association; it is compared in the order above, not as text.
"""

from collections import defaultdict
from dataclasses import astuple
from dataclasses import replace
from decimal import Decimal
from itertools import chain
from itertools import islice
import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import NamedTuple
from typing import final

from oncospec.hierarchy import EDGES
from oncospec.hierarchy import PathPage
from oncospec.hierarchy import Reached
from oncospec.hierarchy import ReachedPage
from oncospec.hierarchy import Related
from oncospec.hierarchy import RelatedPage
from oncospec.queries import ANY_VALUE_SET
from oncospec.queries import DIRECTIONS
from oncospec.queries import MATCHES
from oncospec.queries import Hit
from oncospec.queries import Match
from oncospec.queries import Name
from oncospec.queries import QueryError
from oncospec.queries import Relationship
from oncospec.queries import RelationshipPage
from oncospec.queries import SearchKey
from oncospec.queries import SearchPage
from oncospec.queries import UnlistedKeyError
from oncospec.store import ROLES
from oncospec.usage import ALL_ROLES
from oncospec.usage import UsageEntry
from oncospec.usage import UsagePage
from oncospec.usage import Use
from oncospec.words import words

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from oncospec.hierarchy import Edge
    from oncospec.queries import Direction
    from oncospec.queries import KindType
    from oncospec.usage import Asked

_STATUS: Final = 'P310'
_PREFERRED: Final = 'P108'


class _Row(NamedTuple):
    code: str
    kind: str
    position: int
    text: str
    words: tuple[str, ...]


def number(code: str) -> int:
    """The number of a code: `C123` is 123."""
    return int(code[1:])


def _lines(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(encoding='utf-8') as lines:
        for line in lines:
            yield json.loads(line)


def _contains(row: tuple[str, ...], query: tuple[str, ...]) -> bool:
    """`query` stands in `row` consecutively and in order."""
    size = len(query)
    return any(row[start : start + size] == query for start in range(len(row) - size + 1))


def _prefixes(row: tuple[str, ...], query: tuple[str, ...]) -> bool:
    return all(any(word.startswith(part) for word in row) for part in query)


def strength(row: tuple[str, ...], query: tuple[str, ...]) -> int | None:
    """The index in `MATCHES` of the first match type `row` satisfies for `query`, or None."""
    checks = (
        row == query,
        _contains(row, query),
        set(query) <= set(row),
        _prefixes(row, query),
    )
    return next((index for index, holds in enumerate(checks) if holds), None)


def _ordered(row: tuple[str, ...], query: tuple[str, ...]) -> bool:
    return len(row) >= len(query) and all(word.startswith(part) for word, part in zip(row, query, strict=False))


def _kind(row: _Row) -> int:
    return 0 if row.kind == _PREFERRED else 1


_TYPES: Final[tuple[KindType, ...]] = ('role', 'association')

type _Place = tuple[str, int, str]
type _LinkKey = tuple[int, int, int, int, _Place]


class _Link(NamedTuple):
    """One row of `roles.jsonl` or `associations.jsonl`: its subject, type, kind, target and place text."""

    code: str
    type: KindType
    kind: str
    target: str
    place: str


def _place_text(row: dict[str, Any]) -> str:
    """A role row's place as the cursor holds it: `in`, `expression` and `nesting`, keys sorted, compact."""
    place = {'in': row['in'], 'expression': row['expression'], 'nesting': row['nesting']}
    return json.dumps(place, sort_keys=True, separators=(',', ':'))


def _place_order(place: str) -> _Place:
    """A place text's part of the order: `in`, `expression`, then the nesting's compact text; empty for an
    association."""
    if not place:
        return '', 0, ''
    parsed = json.loads(place)
    steps = [{'operator': step['operator'], 'member': step['member']} for step in parsed['nesting']]
    return parsed['in'], parsed['expression'], json.dumps(steps, separators=(',', ':'))


def _link_order(key: tuple[str, str, str, str, str]) -> _LinkKey:
    """A (direction, type, kind, other, place text) key's place in a relationships list."""
    direction, kind_type, kind, other, place = key
    return DIRECTIONS.index(direction), _TYPES.index(kind_type), number(kind), number(other), _place_order(place)


@final
class Reference:
    """The files of one built state, read once."""

    def __init__(self, state_dir: Path) -> None:
        self._dir: Path = state_dir
        release = json.loads((state_dir / 'release.json').read_text(encoding='utf-8'))
        self._statuses: frozenset[str] = frozenset(release['conceptStatuses'])
        self._properties: frozenset[str] = frozenset(
            code for code in release['annotationProperties'] if code.startswith('P')
        )
        self._rows: list[_Row] = [
            _Row(r['code'], r['kind'], r['position'], r['text'], tuple(r['words']))
            for r in _lines(state_dir / 'names.jsonl')
        ]
        self._concepts: set[str]
        self._status_of: dict[str, set[str]]
        self._concepts, self._status_of = self._read_concepts()
        self._outgoing: dict[str, list[_Link]]
        self._incoming: dict[str, list[_Link]]
        self._subsets: dict[str, set[str]]
        self._outgoing, self._incoming, self._subsets = self._read_links()
        self._down: dict[str, list[tuple[int, str]]]
        self._up: dict[str, list[tuple[int, str]]]
        self._down, self._up = self._read_closure()
        self._by_property: dict[str, dict[str, set[str]]] = {}
        self._parents: dict[str, dict[str, set[Edge]]]
        self._children: dict[str, dict[str, set[Edge]]]
        self._parents, self._children = self._read_edges()
        self._path_counts: dict[str, int] = {}

    @property
    def concepts(self) -> frozenset[str]:
        """The codes of the state's concepts."""
        return frozenset(self._concepts)

    @property
    def roots(self) -> frozenset[str]:
        """The concepts that are no concept's descendant: those without a parent."""
        return frozenset(self._concepts - self._up.keys())

    def _read_concepts(self) -> tuple[set[str], dict[str, set[str]]]:
        concepts: set[str] = set()
        status: dict[str, set[str]] = defaultdict(set)
        for concept in _lines(self._dir / 'concepts.jsonl'):
            concepts.add(concept['code'])
            for annotation in concept['annotations']:
                if annotation['code'] == _STATUS:
                    status[annotation['value']].add(concept['code'])
        return concepts, status

    def _read_links(self) -> tuple[dict[str, list[_Link]], dict[str, list[_Link]], dict[str, set[str]]]:
        """Subject to its rows of roles and associations, target to the same rows, and each A8 target (a subset) to
        its members."""
        outgoing: dict[str, list[_Link]] = defaultdict(list)
        incoming: dict[str, list[_Link]] = defaultdict(list)
        subsets: dict[str, set[str]] = defaultdict(set)
        links = [
            _Link(row['code'], 'role', row['role'], row['target'], _place_text(row))
            for row in _lines(self._dir / 'roles.jsonl')
        ]
        for row in _lines(self._dir / 'associations.jsonl'):
            links.append(_Link(row['code'], 'association', row['association'], row['target'], ''))
            if row['association'] == 'A8':
                subsets[row['target']].add(row['code'])
        for link in links:
            outgoing[link.code].append(link)
            incoming[link.target].append(link)
        return outgoing, incoming, subsets

    def _read_closure(self) -> tuple[dict[str, list[tuple[int, str]]], dict[str, list[tuple[int, str]]]]:
        """Ancestor to its (depth, descendant) rows, and descendant to its (depth, ancestor) rows, each list by depth,
        then code number."""
        down: dict[str, list[tuple[int, str]]] = defaultdict(list)
        up: dict[str, list[tuple[int, str]]] = defaultdict(list)
        for row in _lines(self._dir / 'closure.jsonl'):
            down[row['ancestor']].append((row['depth'], row['descendant']))
            up[row['descendant']].append((row['depth'], row['ancestor']))
        for rows in (*down.values(), *up.values()):
            rows.sort(key=_reach_order)
        return down, up

    def _read_edges(self) -> tuple[dict[str, dict[str, set[Edge]]], dict[str, dict[str, set[Edge]]]]:
        """Code to parent to the kinds of edge between them, and parent to code to the same."""
        parents: dict[str, dict[str, set[Edge]]] = {}
        children: dict[str, dict[str, set[Edge]]] = {}
        for row in _lines(self._dir / 'parents.jsonl'):
            kind: Edge = 'defining' if row['defining'] else 'stated'
            parents.setdefault(row['code'], {}).setdefault(row['parent'], set()).add(kind)
            children.setdefault(row['parent'], {}).setdefault(row['code'], set()).add(kind)
        return parents, children

    def _documents(self, codes: set[str]) -> dict[str, dict[str, Any]]:
        """The parsed lines of `concepts.jsonl` of those of `codes` the state has: one streaming pass, ended once the
        last is read."""
        wanted = codes & self._concepts
        found: dict[str, dict[str, Any]] = {}
        if not wanted:
            return found
        for concept in _lines(self._dir / 'concepts.jsonl'):
            if concept['code'] in wanted:
                found[concept['code']] = concept
                if len(found) == len(wanted):
                    break
        return found

    def _values_of(self, prop: str) -> dict[str, set[str]]:
        """Value to the concepts that have an annotation of property `prop` with it; one pass the first time."""
        if prop not in self._by_property:
            found: dict[str, set[str]] = defaultdict(set)
            for concept in _lines(self._dir / 'concepts.jsonl'):
                for annotation in concept['annotations']:
                    if annotation['code'] == prop:
                        found[annotation['value']].add(concept['code'])
            self._by_property[prop] = found
        return self._by_property[prop]

    def _population(
        self, status: str | None, prop: str | None, value: str | None, value_set: str | None
    ) -> set[str] | None:
        """The concepts the filters keep, or None when no filter is given (every concept)."""
        if (prop is None) != (value is None):
            given, missing = ('prop', 'value') if value is None else ('value', 'prop')
            message = f'{given} {(prop if value is None else value)!r} needs {missing} as well'
            raise QueryError(message)
        kept: set[str] | None = None
        for part in (self._by_status(status), self._by_value(prop, value), self._by_subset(value_set)):
            if part is not None:
                kept = part if kept is None else kept & part
        return kept

    def _by_status(self, status: str | None) -> set[str] | None:
        if status is None:
            return None
        if status not in self._statuses:
            message = f'status {status!r} is not a concept status of the release'
            raise QueryError(message)
        return self._status_of.get(status, set())

    def _by_value(self, prop: str | None, value: str | None) -> set[str] | None:
        if prop is None or value is None:
            return None
        if prop not in self._properties:
            message = f'prop {prop!r} is not a property (P-code) of the release'
            raise QueryError(message)
        return self._values_of(prop).get(value, set())

    def _by_subset(self, value_set: str | None) -> set[str] | None:
        if value_set is None:
            return None
        if value_set == ANY_VALUE_SET:
            sources: set[str] = set()
            for subset in self._subsets.values():
                sources |= subset
            return sources
        if value_set not in self._concepts:
            message = f'value_set {value_set!r} is not a concept of the state'
            raise QueryError(message)
        return self._subsets.get(value_set, set())

    def search(  # noqa: PLR0913 - the filters of `search`
        self,
        *,
        text: str | None,
        match: Match,
        status: str | None = None,
        prop: str | None = None,
        value: str | None = None,
        value_set: str | None = None,
        after: SearchKey | None = None,
        limit: int,
    ) -> SearchPage:
        """`oncospec.queries.search`, evaluated over the files."""
        population = self._population(status, prop, value, value_set)
        keyed = self._unsearched(population) if text is None else self._searched(words(text), match, population)
        ordered = sorted(keyed, key=lambda item: astuple(item[0]))
        later = [item for item in ordered if after is None or astuple(item[0]) > astuple(after)]
        page = later[:limit]
        more = len(later) > limit
        return SearchPage(len(ordered), [hit for _, hit in page], page[-1][0] if more and page else None)

    def _unsearched(self, population: set[str] | None) -> list[tuple[SearchKey, Hit]]:
        codes = self._concepts if population is None else population
        return [(SearchKey(0, 0, 0, number(code)), Hit(code, None)) for code in codes]

    def _searched(self, query: list[str], match: Match, population: set[str] | None) -> list[tuple[SearchKey, Hit]]:
        if not query:
            return []
        limit = MATCHES.index(match)
        best: dict[str, tuple[tuple[int, int, int, int], _Row]] = {}
        for row in self._rows:
            found = strength(row.words, tuple(query)) if population is None or row.code in population else None
            if found is None or found > limit:
                continue
            rank = (found, _kind(row), len(row.words), row.position)
            if row.code not in best or rank < best[row.code][0]:
                best[row.code] = (rank, row)
        return [
            (SearchKey(rank[0], rank[1], rank[2], number(code)), Hit(code, Name(row.kind, row.position, row.text)))
            for code, (rank, row) in best.items()
        ]

    def complete(self, text: str, limit: int) -> list[Hit]:
        """`oncospec.queries.complete`, evaluated over the files."""
        query = tuple(words(text))
        if not query:
            return []
        best: dict[str, tuple[tuple[bool, bool, int, int, int], _Row]] = {}
        for row in self._rows:
            if strength(row.words, query) is None:
                continue
            rank = (
                not _ordered(row.words, query),
                not set(query) <= set(row.words),
                _kind(row),
                len(row.words),
                row.position,
            )
            if row.code not in best or rank < best[row.code][0]:
                best[row.code] = (rank, row)
        order = sorted(best.items(), key=lambda item: (*item[1][0][:4], number(item[0])))
        return [Hit(code, Name(row.kind, row.position, row.text)) for code, (_, row) in order[:limit]]

    def descendants(
        self, code: str, *, max_depth: int | None = None, after: tuple[int, str] | None = None, limit: int
    ) -> ReachedPage:
        """`oncospec.hierarchy.descendants`, evaluated over the files: the rows of `closure.jsonl` with `code` as
        ancestor, within `max_depth` if given."""
        self._check(code, limit)
        return self._reached(self.below(code, max_depth), after, limit)

    def ancestors(self, code: str, *, after: tuple[int, str] | None = None, limit: int) -> ReachedPage:
        """`oncospec.hierarchy.ancestors`, evaluated over the files: the rows of `closure.jsonl` with `code` as
        descendant."""
        self._check(code, limit)
        return self._reached(self._up.get(code, []), after, limit)

    def below(self, code: str, max_depth: int | None = None) -> list[tuple[int, str]]:
        """The (depth, descendant) rows of `code`, within `max_depth` if given, by depth, then code number; no
        documents are read. A code the state has no concept for is refused."""
        self._known(code)
        return [row for row in self._down.get(code, []) if max_depth is None or row[0] <= max_depth]

    def _reached(self, rows: list[tuple[int, str]], after: tuple[int, str] | None, limit: int) -> ReachedPage:
        """A page of `rows` (in `_reach_order`) after the (depth, code) `after`, each with its document."""
        later = [row for row in rows if after is None or _reach_order(row) > _reach_order(after)]
        page = later[:limit]
        documents = self._documents({other for _, other in page})
        reached = [Reached(other, depth, documents.get(other)) for depth, other in page]
        return ReachedPage(len(rows), reached, page[-1] if len(later) > limit else None)

    def parents(self, code: str, *, after: str | None = None, limit: int) -> RelatedPage:
        """`oncospec.hierarchy.parents`, evaluated over the files: the concepts a row of `parents.jsonl` names as a
        parent of `code`."""
        return self._related(code, self._parents, after, limit)

    def children(self, code: str, *, after: str | None = None, limit: int) -> RelatedPage:
        """`oncospec.hierarchy.children`, evaluated over the files: the concepts a row of `parents.jsonl` gives `code`
        as a parent."""
        return self._related(code, self._children, after, limit)

    def _related(self, code: str, links: dict[str, dict[str, set[Edge]]], after: str | None, limit: int) -> RelatedPage:
        """A page of the concepts `links` relates to `code`, each once with its kinds of edge, by code number."""
        self._check(code, limit)
        linked = links.get(code, {})
        ordered = sorted(linked, key=number)
        later = [other for other in ordered if after is None or number(other) > number(after)]
        page = later[:limit]
        documents = self._documents(set(page))
        related = [
            Related(
                other,
                tuple(kind for kind in EDGES if kind in linked[other]),
                documents.get(other),
                len(self._children.get(other, {})) if other in documents else None,
            )
            for other in page
        ]
        return RelatedPage(len(ordered), related, page[-1] if len(later) > limit else None)

    def paths(self, code: str, *, offset: int = 0, limit: int) -> PathPage:
        """`oncospec.hierarchy.paths`, evaluated over the files: the paths from `code` up `parents.jsonl`'s parents (a
        pair held by both kinds of edge is one step) to a concept without parents or a parent the state holds no
        concept of: the first through each parent, then the others, both in the order of their codes' numbers; the
        `limit` paths after `offset`, each code's document, and each concept's number of children."""
        self._check(code, limit)
        total = self._path_count(code)
        first = [(code, *next(self._walk(parent))) for parent in self._steps(code)]
        others = (path for path in self._walk(code) if path not in first)
        page = list(islice(chain(first, others), offset, offset + limit))
        codes = dict.fromkeys(step for path in page for step in path)
        documents = self._documents(set(codes))
        after = offset + limit if offset + limit < total else None
        below = {step: len(self._children.get(step, {})) for step in codes if documents.get(step) is not None}
        return PathPage(total, page, {step: documents.get(step) for step in codes}, after, below)

    def _steps(self, code: str) -> list[str]:
        """The parents a path goes on to from `code`, by number. `parents.jsonl` has rows only of the state's concepts,
        so a parent the state holds no concept of has none and ends its path."""
        return sorted(self._parents.get(code, {}), key=number)

    def _path_count(self, code: str) -> int:
        """The number of paths from `code` up; counted once."""
        if code not in self._path_counts:
            steps = self._steps(code)
            self._path_counts[code] = sum(self._path_count(parent) for parent in steps) if steps else 1
        return self._path_counts[code]

    def _walk(self, code: str) -> Iterator[tuple[str, ...]]:
        """The paths from `code` up, step by step by number."""
        steps = self._steps(code)
        if not steps:
            yield (code,)
        for parent in steps:
            for rest in self._walk(parent):
                yield (code, *rest)

    def relationships(
        self,
        code: str,
        *,
        kind: str | None = None,
        direction: Direction | None = None,
        after: tuple[str, str, str, str, str] | None = None,
        limit: int,
    ) -> RelationshipPage:
        """`oncospec.queries.relationships`, evaluated over the files: the rows of `roles.jsonl` and
        `associations.jsonl` with `code` as subject (outgoing) or target (incoming), of `kind` and in `direction` if
        given, in the order and by the keyset of the module's docstring."""
        self._check(code, limit)
        ways: tuple[tuple[Direction, dict[str, list[_Link]]], ...] = (
            ('outgoing', self._outgoing),
            ('incoming', self._incoming),
        )
        keyed: list[tuple[tuple[Direction, KindType, str, str, str], _Link]] = [
            ((way, link.type, link.kind, link.target if way == 'outgoing' else link.code, link.place), link)
            for way, links in ways
            if direction in {None, way}
            for link in links.get(code, [])
            if kind in {None, link.kind}
        ]
        keyed.sort(key=lambda item: _link_order(item[0]))
        later = [item for item in keyed if after is None or _link_order(item[0]) > _link_order(after)]
        page = later[:limit]
        documents = self._documents({key[3] for key, _ in page})
        items = [
            Relationship(
                key[0],
                link.kind,
                link.type,
                key[3],
                documents.get(key[3]),
                json.loads(link.place) if link.place else None,
            )
            for key, link in page
        ]
        return RelationshipPage(len(keyed), items, page[-1][0] if len(later) > limit else None)

    def own_roles(self, code: str) -> frozenset[tuple[str, str]]:
        """The (role, target) pairs of the rows of `roles.jsonl` with `code` as subject."""
        self._known(code)
        return frozenset((link.kind, link.target) for link in self._outgoing.get(code, []) if link.type == 'role')

    def inherited_roles(self, code: str) -> frozenset[tuple[str, str]]:
        """The (role, target) pairs of the own roles of `code` and of each of its ancestors in `closure.jsonl`: what
        EVS lists as a concept's roles, own and inherited."""
        found = set(self.own_roles(code))
        for _, ancestor in self._up.get(code, []):
            found.update((link.kind, link.target) for link in self._outgoing.get(ancestor, []) if link.type == 'role')
        return frozenset(found)

    def _known(self, code: str) -> None:
        """Refuse a code the state has no concept for."""
        if code not in self._concepts:
            message = f'code {code!r} is not a concept of the state'
            raise QueryError(message)

    def _check(self, code: str, limit: int) -> None:
        """Refuse a code the state has no concept for, and a page of fewer than one result."""
        self._known(code)
        if limit < 1:
            raise QueryError(f'limit {limit}: a page holds at least one result')


def _reach_order(row: tuple[int, str]) -> tuple[int, int]:
    """A (depth, code) row's place in an ancestors or descendants list: by depth, then code number."""
    return row[0], number(row[1])


def _numbers(key: tuple[str, str]) -> tuple[int, Decimal, str]:
    """The place of a (public id, version): the id as a number, the version as a decimal number, then as text (D37)."""
    return int(key[0]), Decimal(key[1]), key[1]


type _Key = tuple[str, str]
_STATED: Final = {
    'longName': 'LONGNAME',
    'workflowStatus': 'WORKFLOWSTATUS',
    'registrationStatus': 'REGISTRATIONSTATUS',
}


@final
class UsageReference:
    """`oncospec.usage`, evaluated over a registry state's files (read once, here) and a terminology state's
    `Reference`. The uses come from `concept_usage.jsonl`, what the export states of a data element from
    `data_elements.jsonl`, and a value meaning's values from `permissible_values.jsonl`."""

    def __init__(self, terminology: Reference, registry_dir: Path) -> None:
        self._terminology: Reference = terminology
        self._uses: dict[str, list[tuple[_Key, str, _Key]]] = defaultdict(list)
        for line in _lines(registry_dir / 'concept_usage.jsonl'):
            if line['ncit']:
                self._uses[line['code']].append((_pair(line['data_element']), line['role'], _pair(line['item'])))
        self._elements: dict[_Key, tuple[dict[str, str], _Key | None]] = {}
        for line in _lines(registry_dir / 'data_elements.jsonl'):
            stated = {name: line[tag] for name, tag in _STATED.items() if line.get(tag)}
            domain = line.get('VALUEDOMAIN')
            held = None if domain is None else (domain['PublicId'], domain['Version'])
            self._elements[line['PUBLICID'], line['VERSION']] = stated, held
        self._values: dict[tuple[_Key, _Key], set[str]] = defaultdict(set)
        for line in _lines(registry_dir / 'permissible_values.jsonl'):
            domain = line['value_domain']['PublicId'], line['value_domain']['Version']
            self._values[domain, (line['VMPUBLICID'], line['VMVERSION'])].add(line['VALIDVALUE'])

    @property
    def lines(self) -> dict[str, int]:
        """The number of NCIt-reference usage lines of each code that has any."""
        return {code: len(uses) for code, uses in self._uses.items()}

    def count(self, asked: Asked) -> int:
        """How many data elements have a use that `asked` names, whatever their statuses."""
        below = self._terminology.below(asked.code) if asked.descendants else []
        codes = [asked.code, *(code for _, code in below)]
        return len({use[0] for code in codes for use in self._uses.get(code, []) if use[1] in asked.roles})

    def whole(self, asked: Asked) -> list[UsageEntry]:
        """Every data element with a use that `asked` names, in order, each with all of them."""
        found: dict[_Key, set[Use]] = defaultdict(set)
        below = self._terminology.below(asked.code)  # refuses a code with no concept
        for code in [asked.code, *(other for _, other in below if asked.descendants)]:
            for element, role, item in self._uses.get(code, []):
                if role in asked.roles:
                    found[element] |= {Use(code, role, item, value) for value in self._stored(element, role, item)}
        return [
            self._entry(element, sorted(found[element], key=lambda use: _use_order(asked.code, use)))
            for element in sorted(found, key=_numbers)
            if self._kept(element, asked)
        ]

    def usage(self, asked: Asked, *, after: _Key | None = None, limit: int, most: int) -> UsagePage:
        """`oncospec.usage.usage`, evaluated over the files."""
        _check_usage(asked.roles, limit)
        whole = self.whole(asked)
        places = {entry.data_element: place for place, entry in enumerate(whole, 1)}
        if after is not None and after not in places:
            raise UnlistedKeyError(f'after {after}: no data element of the list')
        start = 0 if after is None else places[after]
        page = [replace(entry, uses=entry.uses[:most]) for entry in whole[start : start + limit]]
        return UsagePage(len(whole), page, page[-1].data_element if start + limit < len(whole) else None)

    def element_uses(self, asked: Asked, data_element: _Key, *, after: int = 0, limit: int) -> UsageEntry | None:
        """`oncospec.usage.element_uses`, evaluated over the files."""
        _check_usage(asked.roles, limit)
        whole = {entry.data_element: entry for entry in self.whole(replace(asked, workflow=(), registration=()))}
        if data_element not in self._elements:
            return None
        entry = whole.get(data_element) or self._entry(data_element, [])
        uses = entry.uses[after : after + limit]
        if after and not uses:
            raise UnlistedKeyError(f'after {after}: the data element has {entry.total} uses')
        return replace(entry, uses=uses)

    def _stored(self, element: _Key, role: str, item: _Key) -> set[str] | set[None]:
        """The values that a use gives a row each: those of a value meaning in the data element's domain."""
        _, domain = self._elements[element]
        if role != 'value meaning' or domain is None:
            return {None}
        return self._values.get((domain, item)) or {None}

    def _kept(self, element: _Key, asked: Asked) -> bool:
        stated, _ = self._elements[element]
        given = (('workflowStatus', asked.workflow), ('registrationStatus', asked.registration))
        return all(stated.get(name) in kept for name, kept in given if kept)

    def _entry(self, element: _Key, uses: list[Use]) -> UsageEntry:
        stated, domain = self._elements[element]
        return UsageEntry(element, uses, len(uses), stated, domain)


def _pair(written: list[str]) -> _Key:
    return written[0], written[1]


def _check_usage(roles: frozenset[str], limit: int) -> None:
    if not roles or roles - ALL_ROLES:
        message = f'roles {sorted(roles)}: a usage query names one or more roles of {", ".join(ROLES)}'
        raise QueryError(message)
    if limit < 1:
        raise QueryError(f'limit {limit}: a page holds at least one result')


def _use_order(asked: str, use: Use) -> tuple[bool, int, int, tuple[int, Decimal, str], str]:
    return use.code != asked, number(use.code), ROLES.index(use.role), _numbers(use.item), use.value or ''
