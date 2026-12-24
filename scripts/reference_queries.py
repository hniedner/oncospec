# pyright: reportAny=false, reportExplicitAny=false
"""A reference evaluation of the read store's queries, in plain Python over a built state directory's files.

It is written from the definitions in `oncospec.queries` (the docstrings), not from the SQL, so that the store's answer
and this one are two independent readings: `tests/test_queries.py` compares them on the fixture, and
`scripts/check_d5.py` on the full release. It returns the dataclasses of `oncospec.queries` and raises its `QueryError`.

`Reference(state_dir)` reads `names.jsonl`, `closure.jsonl`, `associations.jsonl`, `parents.jsonl` and `release.json`
once, and the concepts' codes and statuses from `concepts.jsonl` in the same pass; the annotations of one property are
read from `concepts.jsonl` the first time a filter names that property (one streaming pass, then kept), and the
documents of a page of parents, children, ancestors or descendants in one streaming pass of their own, so the full
release's concepts file is never held whole. A search or a completion is one pass over the name rows.
"""

from collections import defaultdict
from dataclasses import astuple
import json
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import NamedTuple
from typing import final

from oncospec.queries import ALL_ROLES
from oncospec.queries import ANY_VALUE_SET
from oncospec.queries import EDGES
from oncospec.queries import MATCHES
from oncospec.queries import ROLES
from oncospec.queries import Hit
from oncospec.queries import Match
from oncospec.queries import Name
from oncospec.queries import QueryError
from oncospec.queries import Reached
from oncospec.queries import ReachedPage
from oncospec.queries import Related
from oncospec.queries import RelatedPage
from oncospec.queries import SearchKey
from oncospec.queries import SearchPage
from oncospec.queries import UsageEntry
from oncospec.queries import UsagePage
from oncospec.queries import Use
from oncospec.words import words

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from oncospec.queries import Edge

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
        self._subsets: dict[str, set[str]] = self._read_subsets()
        self._down: dict[str, list[tuple[int, str]]]
        self._up: dict[str, list[tuple[int, str]]]
        self._down, self._up = self._read_closure()
        self._by_property: dict[str, dict[str, set[str]]] = {}
        self._parents: dict[str, dict[str, set[Edge]]]
        self._children: dict[str, dict[str, set[Edge]]]
        self._parents, self._children = self._read_edges()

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

    def _read_subsets(self) -> dict[str, set[str]]:
        subsets: dict[str, set[str]] = defaultdict(set)
        for row in _lines(self._dir / 'associations.jsonl'):
            if row['association'] == 'A8':
                subsets[row['target']].add(row['code'])
        return subsets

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
        """`oncospec.queries.descendants`, evaluated over the files: the rows of `closure.jsonl` with `code` as
        ancestor, within `max_depth` if given."""
        self._check(code, limit)
        return self._reached(self.below(code, max_depth), after, limit)

    def ancestors(self, code: str, *, after: tuple[int, str] | None = None, limit: int) -> ReachedPage:
        """`oncospec.queries.ancestors`, evaluated over the files: the rows of `closure.jsonl` with `code` as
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
        """`oncospec.queries.parents`, evaluated over the files: the concepts a row of `parents.jsonl` names as a
        parent of `code`."""
        return self._related(code, self._parents, after, limit)

    def children(self, code: str, *, after: str | None = None, limit: int) -> RelatedPage:
        """`oncospec.queries.children`, evaluated over the files: the concepts a row of `parents.jsonl` gives `code`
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
            Related(other, tuple(kind for kind in EDGES if kind in linked[other]), documents.get(other))
            for other in page
        ]
        return RelatedPage(len(ordered), related, page[-1] if len(later) > limit else None)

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


def _numbers(key: tuple[str, str]) -> tuple[int, tuple[int, ...]]:
    """A (public id, version) as numbers: the id, then the version's."""
    return int(key[0]), tuple(int(number) for number in key[1].split('.'))


@final
class UsageReference:
    """`oncospec.queries.usage`, evaluated over a registry state's `concept_usage.jsonl` (read once, here) and a
    terminology state's `Reference`."""

    def __init__(self, terminology: Reference, registry_dir: Path) -> None:
        self._terminology: Reference = terminology
        self._uses: dict[str, list[tuple[tuple[str, str], Use]]] = defaultdict(list)
        for line in _lines(registry_dir / 'concept_usage.jsonl'):
            if line['ncit']:
                use = Use(line['code'], line['role'], (line['item'][0], line['item'][1]))
                self._uses[line['code']].append(((line['data_element'][0], line['data_element'][1]), use))

    @property
    def lines(self) -> dict[str, int]:
        """The number of NCIt-reference usage lines of each code that has any."""
        return {code: len(uses) for code, uses in self._uses.items()}

    def usage(
        self,
        code: str,
        *,
        descendants: bool,
        roles: frozenset[str] = ALL_ROLES,
        after: tuple[str, str] | None = None,
        limit: int,
    ) -> UsagePage:
        """`oncospec.queries.usage`, evaluated over the files."""
        _check_usage(roles, limit)
        below = self._terminology.below(code)  # refuses a code with no concept
        codes = [code, *(other for _, other in below)] if descendants else [code]
        entries: dict[tuple[str, str], set[Use]] = defaultdict(set)
        for element, use in (found for used in codes for found in self._uses.get(used, [])):
            if use.role in roles:
                entries[element].add(use)
        ordered = sorted(entries, key=_numbers)
        later = [element for element in ordered if after is None or _numbers(element) > _numbers(after)]
        page = [UsageEntry(element, sorted(entries[element], key=_use_order)) for element in later[:limit]]
        return UsagePage(len(ordered), page, page[-1].data_element if len(later) > limit else None)


def _check_usage(roles: frozenset[str], limit: int) -> None:
    if not roles or roles - ALL_ROLES:
        message = f'roles {sorted(roles)}: a usage query names one or more roles of {", ".join(ROLES)}'
        raise QueryError(message)
    if limit < 1:
        raise QueryError(f'limit {limit}: a page holds at least one result')


def _use_order(use: Use) -> tuple[int, int, tuple[int, tuple[int, ...]]]:
    return number(use.code), ROLES.index(use.role), _numbers(use.item)
