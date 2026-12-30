# pyright: reportAny=false, reportExplicitAny=false
"""A16's check (#49; docs/DECISIONS.md, D5, D6 and D35): the two routes of a release's closed lists through HTTP on a
loaded state, against an independent reading of the release's OWL file, timed.

Usage: python -m scripts.check_a16 <Thesaurus.owl> <report.json> --base-url URL [--passes N] [--untimed]

The reading takes from the file, read whole: the release's `owl:versionInfo`; the values of the datatypes
`Concept_Status-enum` and `Semantic_Type-enum`, each list followed from its first value by its `rdf:rest`; and every
`P106` a class holds itself, with the number of its entries. It reads neither the builder's code nor the state's files.

Against `oncospec serve` at `--base-url`, serving the file's release, a failure of either route is:
- the route, pinned to the file's version, not 200; or its answer's members other than `state`, `license` and, where
  the file declares the list, `conceptStatuses`, or `semanticTypes` and `unlisted`; a `state` that is not `ncit` at the
  file's version; no `license`;
- a list not the file's, whole and in order: each value missing, not expected or served twice, or the order;
  `unlisted` must be the types the classes hold and the list lacks, in the order of their characters;
- under `current`: not 200, a `state` that is not the file's, or an answer other than the pinned one;
- HEAD not 200, or with another `ETag` than GET's;
- a query parameter not refused with 400 `/problems/invalid-request`;
- unless `--untimed`, the p95 of the pinned read's timed requests over `LIMIT_MS` (D5).

The report gives the machine with its load averages; the state, the passes, whether timed and the limit;
`reading_seconds`; for each route the number of values expected in each list, by member (none where the file declares no
list), the pinned answer's size and the timed summary; `unlisted`, each type outside the list with its number of
entries; and every `failures`, each after its route. Exit 1 if there is a failure.
"""

from collections import Counter
from dataclasses import dataclass
from dataclasses import field
import os
import sys
import time
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast
from typing import override

from scripts.check_a4 import Client
from scripts.check_a4 import command
from scripts.check_a4 import report_head
from scripts.check_a4 import walk_all
from scripts.check_a6 import LIMIT_MS
from scripts.check_a6 import Check
from scripts.check_a6 import top_level

if TYPE_CHECKING:
    import argparse
    from collections.abc import Sequence
    from pathlib import Path
    from xml.etree.ElementTree import Element

_OWL: Final = '{http://www.w3.org/2002/07/owl#}'
_RDF: Final = '{http://www.w3.org/1999/02/22-rdf-syntax-ns#}'
_DATATYPE: Final = '{http://www.w3.org/2000/01/rdf-schema#}Datatype'
_STATUSES: Final = 'Concept_Status-enum'
_TYPES: Final = 'Semantic_Type-enum'


@dataclass
class Release:
    """What the check takes from the OWL file: its declared lists by the datatype's name, and the number of entries of
    each semantic type its classes hold."""

    version: str = ''
    lists: dict[str, list[str]] = field(default_factory=dict)
    held: Counter[str] = field(default_factory=Counter)

    def expected(self) -> dict[str, dict[str, list[str]]]:
        """Each route with the lists its answer must hold, by member; none for a list the file does not declare."""
        statuses, types = self.lists.get(_STATUSES), self.lists.get(_TYPES)
        return {
            'concept-statuses': {} if statuses is None else {'conceptStatuses': statuses},
            'semantic-types': {}
            if types is None
            else {'semanticTypes': types, 'unlisted': sorted(self.held.keys() - set(types))},
        }


def _listed(datatype: Element) -> list[str]:
    """The values of the datatype's `owl:oneOf`, from the first by each one's `rdf:rest` to the last. ValueError where
    the last one's does not say that the list ends there: what is read would be a part."""
    values: list[str] = []
    end: str | None = None
    held = datatype.find(f'.//{_OWL}oneOf/{_RDF}Description')
    while held is not None:
        values.append(held.findtext(f'{_RDF}first', ''))
        rest = held.find(f'{_RDF}rest')
        end = None if rest is None else rest.get(f'{_RDF}resource')
        held = None if rest is None else rest.find(f'{_RDF}Description')
    if end != f'{_RDF.strip("{}")}nil':
        raise ValueError(f'{datatype.get(f"{_RDF}about")}: its list is not read to an end')
    return values


def read_release(path: Path) -> Release:
    """A file without a version gives '' for it, which no service's answer agrees with."""
    release = Release()
    for element in top_level(path):
        name = element.get(f'{_RDF}about', '').rpartition('#')[2]
        if element.tag == f'{_OWL}Ontology':
            release.version = element.findtext(f'{_OWL}versionInfo', '')
        elif element.tag == _DATATYPE and name in {_STATUSES, _TYPES}:
            release.lists[name] = _listed(element)
        elif element.tag == f'{_OWL}Class':
            release.held.update(child.text or '' for child in element if child.tag.endswith('}P106'))
    return release


def values_failures(name: str, served: object, expected: list[str]) -> list[str]:
    """Every difference of a served list of values from the expected one, whole and in order."""
    if not isinstance(served, list):
        return [f'{name}: not a list']
    values = cast('list[object]', served)
    failures = [f'{name} {value!r}: missing' for value in expected if value not in values]
    failures += [f'{name} {value!r}: not expected from the file' for value in values if value not in expected]
    failures += [f'{name} {value!r}: served twice' for value in expected if values.count(value) > 1]
    if not failures and values != expected:
        failures.append(f'{name}: not in the expected order')
    return failures


class _List(Check):
    """One of the two routes, whose answer holds the lists `expected`, by member."""

    def __init__(self, client: Client, version: str, route: str, expected: dict[str, list[str]]) -> None:
        super().__init__(client, version, route, ('state', 'license', *expected))
        self.expected: Final = expected

    @override
    def content_failures(self, body: dict[str, Any]) -> list[str]:
        return [
            failure
            for member, values in self.expected.items()
            for failure in values_failures(member, body.get(member), values)
        ]

    def report(self, *, untimed: bool) -> dict[str, Any]:
        return {
            'values': {member: len(values) for member, values in self.expected.items()},
            'bytes': self.bytes,
            'read': self.judged('the pinned read', untimed=untimed),
        }


def run(options: argparse.Namespace) -> dict[str, Any]:
    start = os.getloadavg()  # before this script's own work: reading the file, the warm-up
    started = time.monotonic()
    release = read_release(cast('Path', options.state_dir))  # the OWL file: `command`'s first argument
    reading = round(time.monotonic() - started, 1)
    client = Client(cast('str', options.base_url))
    expected = release.expected()
    routes = [_List(client, release.version, route, lists) for route, lists in expected.items()]
    loads = walk_all(client, routes, (_List.warm, _List.timed), options.passes)
    return {
        **report_head(routes[0].state, options, (start, *loads), LIMIT_MS),
        'reading_seconds': reading,
        **{route.route: route.report(untimed=options.untimed) for route in routes},
        'unlisted': {value: release.held[value] for value in expected['semantic-types'].get('unlisted', ())},
        'failures': [f'{route.route}: {failure}' for route in routes for failure in route.failures],
    }


def main(argv: Sequence[str]) -> int:
    return command("A16's check of a release's closed lists through HTTP (D5).", argv, run, second=None, source='owl')


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
