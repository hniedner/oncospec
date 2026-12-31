# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of B14's groups and of the list of one of them (#183): `GET
/registry/data-elements/{id}@{v}/related-groups?terminology=&retired=` and, on `.../related`,
`component=object-class|property` with `primary=<code>` or `concepts=<codes joined by |>`, and
`component=value-domain` with `domain=<id>@<version>`; through the service over synthetic exports and NCIt releases.
The rules all registry routes share are in test_service_registry_rules.py.

What the routes answer is compared with `Reading` (test_service_related.py), a second reading of the export that shares
no code with the service, grouped here by `expected_groups`; that grouping is itself checked against literals worked out
by hand.
"""

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast
from urllib.parse import quote

import pytest
import schemathesis

from oncospec import related
from oncospec.service.related import COMMON_MEANING
from tests.ncit_support import build_document
from tests.ncit_support import declaration
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import parent
from tests.service_support import CONTRACT
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import concept_path
from tests.service_support import contract
from tests.service_support import cursor_of
from tests.service_support import rows_read
from tests.service_support import walk
from tests.service_support import with_query
from tests.store_support import FIXTURE_VERSION
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import load_current
from tests.test_service_permissible_values import linked
from tests.test_service_permissible_values import location
from tests.test_service_registry import load_export
from tests.test_service_registry import running_service
from tests.test_service_related import ASKED_WORDS
from tests.test_service_related import HIERARCHY
from tests.test_service_related import RETIRED
from tests.test_service_related import Export
from tests.test_service_related import Reading
from tests.test_service_related import counts_path
from tests.test_service_related import listed_by
from tests.test_service_related import numbered
from tests.test_service_related import parents_of
from tests.test_service_related import related_path
from tests.test_service_related import rows_of
from tests.test_service_related import wide_export

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from collections.abc import Sequence
    from pathlib import Path

    import asyncpg
    from fastapi.testclient import TestClient

    from tests.service_support import Reader
    from tests.store_support import Database

COMPONENTS: Final = {'objectClass': ('object-class', 'object_class'), 'property': ('property', 'prop')}
"""A component's field in the body: its name in the filter and in `Reading`'s items."""
SIDES: Final = {'broader': 'broader', 'narrower': 'narrower', 'samePrimary': 'same-primary-concept'}
DOMAIN_GROUP_WORDS: Final = (
    'same-meanings',
    'all-meanings-and-more',
    'part-of-meanings',
    'half-or-more',
    'same-kind-of-entry',
    'some-in-common',
)
"""The words of a value domain's groups, the closer first."""
SHOWN: Final = 8


def groups_path(ref: str, query: str = '') -> str:
    return f'/registry/data-elements/{ref}/related-groups' + (f'?{query}' if query else '')


def of_concept(component: str, primary: str) -> str:
    return f'component={component}&primary={quote(primary, safe="")}'


def of_set(component: str, codes: Sequence[str]) -> str:
    return f'component={component}&concepts={quote("|".join(codes), safe="")}'


def of_domain(public_id: str, version: str = '1') -> str:
    return f'component=value-domain&domain={public_id}@{version}'


def ref_of(entry: dict[str, Any]) -> str:
    return f'{entry["id"]}@{entry["version"]}'


def refs_of(entries: list[dict[str, Any]]) -> list[str]:
    return [ref_of(entry) for entry in entries]


# --- the second reading, grouped -------------------------------------------------------------------------------------


def _capped(groups: list[dict[str, Any]]) -> dict[str, Any]:
    left = groups[SHOWN:]
    return {'groups': groups[:SHOWN], 'more': {'groups': len(left), 'elements': sum(g['count'] for g in left)}}


def _placed(reading: Reading, field: str, entry: dict[str, Any]) -> tuple[str, tuple[str, ...], int]:
    """Where `entry` stands for one component: the place in the answer, what names its group there, and the steps."""
    word = entry[field]['word']
    held = getattr(reading.items[ref_of(entry)], COMPONENTS[field][1])
    if word in {'broader', 'narrower'}:
        return word, (held.primary,), entry[field]['steps']
    if word == 'same-primary-concept':
        return 'samePrimary', tuple(sorted(held.codes)), 0
    return 'sameConcepts' if word == 'same-concepts' else 'otherwise', (), 0


def _component_groups(reading: Reading, field: str, entries: list[dict[str, Any]]) -> dict[str, Any]:
    found = Counter(_placed(reading, field, entry) for entry in entries)
    answer: dict[str, Any] = {
        name: sum(count for (place, *_), count in found.items() if place == name)
        for name in ('sameConcepts', 'otherwise')
    }
    for side in ('broader', 'narrower'):
        nearest_first = side == 'broader'  # the narrower ones by use
        here = [
            (steps if nearest_first else 0, -count, steps, key[0])
            for (place, key, steps), count in found.items()
            if place == side
        ]
        answer[side] = _capped(
            [{'concept': {'code': code}, 'steps': steps, 'count': -less} for _, less, steps, code in sorted(here)]
        )
    sets = [(-count, key) for (place, key, _), count in found.items() if place == 'samePrimary']
    answer['samePrimary'] = _capped(
        [{'concepts': [{'code': code} for code in key], 'count': -less} for less, key in sorted(sets)]
    )
    return answer


def _domain_order(group: dict[str, Any]) -> tuple[int, float, int, int, float]:
    meanings = group.get('meanings')
    share = 0.0 if meanings is None else meanings['common'] / meanings['together']
    held = group['valueDomain']
    return (
        DOMAIN_GROUP_WORDS.index(group['word']),
        -share,
        -group['count'],
        int(held['id']),
        float(held['version']),
    )


def _domain_groups(entries: list[dict[str, Any]]) -> dict[str, Any]:
    found: dict[tuple[str, str], dict[str, Any]] = {}
    same, otherwise = 0, 0
    for entry in entries:
        domain = entry['valueDomain']
        word = domain['word']
        if word == 'same-value-domain':
            same += 1
        elif word not in DOMAIN_GROUP_WORDS:
            otherwise += 1
        else:
            head = {name: domain[name] for name in ('id', 'version', 'longName') if name in domain}
            group = found.setdefault((domain['id'], domain['version']), {'valueDomain': head, 'word': word, 'count': 0})
            group['count'] += 1
            if 'meanings' in domain:
                group['meanings'] = domain['meanings']
    return _capped(sorted(found.values(), key=_domain_order)) | {'sameValueDomain': same, 'otherwise': otherwise}


def expected_groups(reading: Reading, ref: str, *, retired: bool = False) -> dict[str, Any]:
    """`total` and the three components as the second reading gives them, concepts without their names."""
    entries = reading.related(ref, retired=retired)
    return {
        'total': len(entries),
        'objectClass': _component_groups(reading, 'objectClass', entries),
        'property': _component_groups(reading, 'property', entries),
        'valueDomain': _domain_groups(entries),
    }


def _concepts_of(component: dict[str, Any]) -> Iterator[dict[str, Any]]:
    for side in ('broader', 'narrower'):
        yield from (group['concept'] for group in component[side]['groups'])
    for group in component['samePrimary']['groups']:
        yield from group['concepts']


def unnamed(body: dict[str, Any]) -> dict[str, Any]:
    """The body's `total` and components, every concept without its name."""

    def bare(value: object) -> object:
        if isinstance(value, list):
            return [bare(each) for each in cast('list[object]', value)]
        if isinstance(value, dict):
            fields = cast('dict[str, object]', value)
            drop = {'name'} if 'code' in fields else set[str]()
            return {name: bare(each) for name, each in fields.items() if name not in drop}
        return value

    return {name: bare(body[name]) for name in ('total', 'objectClass', 'property', 'valueDomain')}


@dataclass(frozen=True)
class Group:
    """A group the route gave: the filter that names it, its count and which of the list's entries are in it."""

    query: str
    count: int
    holds: Callable[[dict[str, Any]], bool]


def _concept_group(reading: Reading, field: str, side: str, group: dict[str, Any]) -> Group:
    name, attribute = COMPONENTS[field]
    if side == 'samePrimary':
        codes = [concept['code'] for concept in group['concepts']]
        query, key = of_set(name, codes), frozenset(codes)
    else:
        query, key = of_concept(name, group['concept']['code']), group['concept']['code']

    def holds(entry: dict[str, Any]) -> bool:
        held = getattr(reading.items[ref_of(entry)], attribute)
        return entry[field]['word'] == SIDES[side] and key in {held.primary, held.codes}

    return Group(query, group['count'], holds)


def _domain_group(group: dict[str, Any]) -> Group:
    held = (group['valueDomain']['id'], group['valueDomain']['version'])

    def holds(entry: dict[str, Any]) -> bool:
        return (entry['valueDomain']['id'], entry['valueDomain']['version']) == held

    return Group(of_domain(*held), group['count'], holds)


def groups_of(reading: Reading, body: dict[str, Any]) -> Iterator[Group]:
    """Every group of `body`, with what the filter of the requirement names for it."""
    for field in COMPONENTS:
        for side in SIDES:
            for group in body[field][side]['groups']:
                yield _concept_group(reading, field, side, group)
    yield from map(_domain_group, body['valueDomain']['groups'])


# --- a rich export ---------------------------------------------------------------------------------------------------

M: Final = 'C900110'
"""The primary concept of 1@1's object class; its other concept is C900500."""
P: Final = 'C900210'
"""The concept of 1@1's property."""
OWN_CLASS: Final = f'{M}* C900500'
OWN_PROPERTY: Final = f'{P}*'
FAR: Final = 'C900700'


def _rich_hierarchy() -> dict[str, tuple[str, ...]]:
    above = {f'C9001{n:02}': (f'C9000{n + 90:02}',) for n in range(1, 6)}  # C900101..105 under C900091..095
    found = dict[str, tuple[str, ...]]({f'C9000{n}': () for n in range(91, 96)}) | above
    found[M] = tuple(above)
    found |= {f'C9001{n}': (M,) for n in range(21, 26)}
    found['C900126'] = (M, 'C900121')  # narrower by two ways
    found |= {f'C9001{n}': (f'C9001{n - 10}',) for n in range(31, 36)}
    found['C900120'] = ('C900121',)  # two steps below, its code before those one step below
    found |= {'C900190': (), 'C900200': ('C900190',), P: ('C900200',)}
    found |= {f'C900{n}': (P,) for n in range(221, 231)}
    found |= {f'C9005{n:02}': () for n in range(8)}  # C900508 and C900509 are in no release
    return found | {FAR: ()}


RICH_HIERARCHY: Final = _rich_hierarchy()


def named_release(directory: Path, version: str, hierarchy: dict[str, tuple[str, ...]]) -> Path:
    """A release of `hierarchy` whose concepts are named `name of <code>`."""
    declarations = declaration('owl:AnnotationProperty', 'P108', 'Preferred_Name')
    concepts = ''.join(
        klass(code, f'<P108>name of {code}</P108>', *map(parent, above)) for code, above in hierarchy.items()
    )
    directory.mkdir()
    return build_document(directory, document(declarations + concepts, version=version))


# Per object class: its concepts, how many elements have it, and how many retired ones besides.
NARROWER_CLASSES: Final = (
    ('C900121*', 1, 3),
    ('C900122*', 2, 0),
    ('C900122* C900500', 1, 0),
    ('C900123*', 2, 0),
    ('C900124*', 2, 0),
    ('C900125*', 1, 0),
    ('C900126*', 1, 0),
    ('C900131*', 5, 0),
    ('C900120*', 1, 0),
    *((f'C9001{n}*', 1, 0) for n in range(32, 36)),
)
BROADER_CLASSES: Final = (
    ('C900101*', 1, 0),
    ('C900102*', 3, 0),
    ('C900103*', 2, 0),
    ('C900104*', 2, 0),
    ('C900105*', 1, 0),
    ('C900091*', 5, 0),
    *((f'C9000{n}*', 1, 0) for n in range(92, 96)),
)
SAME_PRIMARY_CLASSES: Final = (
    (f'{M}*', 2, 0),
    (f'{M}* C900501', 2, 0),
    (f'C900501 {M}*', 2, 0),  # the same set, written the other way round
    (f'{M}* C900502', 3, 0),
    (f'{M}* C900503', 1, 1),
    *((f'{M}* C9005{n:02}', 1, 0) for n in (4, 5, 6, 8, 9)),
    (f'{M}* C900,7', 2, 0),
    (f'{M}* C900_8', 1, 1),
)
OTHER_CLASSES: Final = (
    ('C900500 C900110*', 2, 0),  # the same concepts
    ('C900110 C900501*', 1, 0),  # the set of a group, another primary concept
    ('C900121*~', 1, 0),  # a narrower group's code, of another origin than NCIt
    (f'{M} C900501', 1, 0),  # no primary concept
    (None, 1, 0),
    (f'{FAR}*', 1, 0),
)
PROPERTIES: Final = (
    ('C900200*', 2, 0),
    ('C900190*', 1, 0),
    *((f'C900{n}*', 2 if n == 222 else 1, 0) for n in range(221, 231)),
    (f'{P}* C900501', 2, 0),
    (f'{P}* C900502~', 1, 0),  # beside it another source's code, which the release holds as a code of its own
    (f'{FAR}*', 1, 0),
    (None, 1, 0),
)

# Each value domain of an element that shares 1@1's data element concept: its meanings and how many elements have it.
DOMAINS: Final[dict[str, tuple[tuple[int, ...], int]]] = {
    'same one': ((21, 22, 3, 14), 2),
    'same two': ((1, 2, 3, 4), 1),
    'more of five': ((1, 2, 3, 4, 5), 1),
    'more of six': ((1, 2, 3, 4, 5, 6), 3),
    'part three': ((1, 2, 3), 1),
    'part two, once': ((1, 2), 1),
    'part two, twice': ((3, 4), 2),
    'half': ((1, 2, 3, 90), 1),
    'some of nine': ((1, 2, 81, 82, 83, 84, 85), 1),
    'some of eight': ((1, 81, 82, 83, 84), 2),
}
FREE_DOMAINS: Final = {'free rep': ('NUMBER', 'mg', 'C900450*', 2), 'free int': ('Integer', 'mg', None, 1)}


def _add_classes(export: Export, domain: str) -> None:
    """Elements from id 1000 on that have 1@1's property and each object class of the tables, the retired ones after
    the others."""
    public_id = 1000
    for codes, count, retired in (*NARROWER_CLASSES, *BROADER_CLASSES, *SAME_PRIMARY_CLASSES, *OTHER_CLASSES):
        for status in ('RELEASED',) * count + (RETIRED,) * retired:
            export.add(public_id, (codes, OWN_PROPERTY), domain, status=status)
            public_id += 1


def _add_properties(export: Export, domain: str) -> None:
    """Elements from id 2000 on that have 1@1's object class and each property of the table."""
    codes = [code for code, count, _ in PROPERTIES for _ in range(count)]
    for public_id, held in enumerate(codes, start=2000):
        export.add(public_id, (OWN_CLASS, held), domain)


def _add_domains(export: Export, own: str) -> None:
    """Elements from id 3000 on of 1@1's data element concept, and 3999, listed by its values alone."""
    words = export.domain('words', numbered(61, 62, 63, 64, words=ASKED_WORDS))  # written alike, no common meaning
    held = [(export.domain(key, numbered(*meanings)), count) for key, (meanings, count) in DOMAINS.items()]
    domains = [domain for domain, count in (*held, (own, 2), (words, 1)) for _ in range(count)]
    for public_id, domain in enumerate(domains, start=3000):
        export.add(public_id, (OWN_CLASS, OWN_PROPERTY), domain, concept='asked')
    by_values = export.domain('same two', numbered(*DOMAINS['same two'][0]))
    export.add(3999, (f'{FAR}*', f'{FAR}*'), by_values)


def _add_free(export: Export) -> None:
    """2@1, a free entry, and from id 4000 on the others of its data element concept."""
    codes = ('C900400*', 'C900401*')
    export.add(2, codes, export.domain('F0', datatype='NUMBER', unit='mg'), concept='free')
    domains: list[str] = []
    for key, (datatype, unit, representation, count) in FREE_DOMAINS.items():
        domain = export.domain(key, datatype=datatype, unit=unit, representation=representation)
        domains += [domain] * count
    for public_id, domain in enumerate(domains, start=4000):
        export.add(public_id, codes, domain, concept='free')


def rich_rows() -> list[str]:
    """1@1 has more than eight groups at every place but the property's broader and same-primary ones; 2@1 is a free
    entry. The ids of the elements are chosen: each helper says from which on."""
    export = Export()
    own = export.domain('V0', numbered(1, 2, 3, 4, words=ASKED_WORDS))
    other = export.domain('other', numbered(71, 72))
    export.add(1, (OWN_CLASS, OWN_PROPERTY), own, concept='asked')
    _add_classes(export, other)
    _add_properties(export, other)
    _add_domains(export, own)
    _add_free(export)
    return export.rows


@dataclass(frozen=True)
class Served:
    client: TestClient
    reading: Reading


@pytest.fixture
def rich(database: Database, reader: Reader, tmp_path: Path) -> Iterator[Served]:
    """The service over the rich export and the release of its hierarchy."""
    del reader
    release = named_release(tmp_path / 'release', FIXTURE_VERSION, RICH_HIERARCHY)
    _ = load_current(database, release)
    rows = rich_rows()
    load_export(database, tmp_path / 'export', *rows)
    with running_service() as client:
        yield Served(client, Reading(rows_of(rows), parents_of(release)))


@pytest.fixture(params=['rich', 'wide'])
def either(request: pytest.FixtureRequest, database: Database, reader: Reader, tmp_path: Path) -> Iterator[Served]:
    """The rich export, and the wide one of test_service_related.py, which holds every word, tie and reason."""
    del reader
    rich_one = request.param == 'rich'
    release = named_release(tmp_path / 'release', FIXTURE_VERSION, RICH_HIERARCHY if rich_one else HIERARCHY)
    _ = load_current(database, release)
    rows = rich_rows() if rich_one else wide_export()
    load_export(database, tmp_path / 'export', *rows)
    with running_service() as client:
        yield Served(client, Reading(rows_of(rows), parents_of(release)))


# --- what was worked out by hand of 1@1 ------------------------------------------------------------------------------


def _narrow(rows: list[tuple[str, int, int]]) -> list[tuple[str, int, int]]:
    return [(f'C900{code}', steps, count) for code, steps, count in rows]


BY_HAND_CONCEPTS: Final = {
    ('objectClass', 'broader'): _narrow(
        [
            ('102', 1, 3),
            ('103', 1, 2),
            ('104', 1, 2),
            ('101', 1, 1),
            ('105', 1, 1),
            ('091', 2, 5),
            ('092', 2, 1),
            ('093', 2, 1),
        ]
    ),
    ('objectClass', 'narrower'): _narrow(
        [
            ('131', 2, 5),
            ('122', 1, 3),
            ('123', 1, 2),
            ('124', 1, 2),
            ('121', 1, 1),
            ('125', 1, 1),
            ('126', 1, 1),
            ('120', 2, 1),
        ]
    ),
    ('property', 'broader'): _narrow([('200', 1, 2), ('190', 2, 1)]),
    ('property', 'narrower'): _narrow(
        [('222', 1, 2), ('221', 1, 1), *((str(n), 1, 1) for n in (223, 224, 225, 226, 227, 228))]
    ),
}
BY_HAND_LEFT: Final = {
    ('objectClass', 'broader'): (2, 2),
    ('objectClass', 'narrower'): (4, 4),
    ('objectClass', 'samePrimary'): (3, 3),
    ('property', 'broader'): (0, 0),
    ('property', 'narrower'): (2, 2),
    ('property', 'samePrimary'): (0, 0),
}
BY_HAND_SETS: Final = {
    'objectClass': [
        (['C900110', 'C900501'], 4),
        (['C900110', 'C900502'], 3),
        (['C900,7', 'C900110'], 2),
        (['C900110'], 2),
        (['C900 8', 'C900110'], 1),
        (['C900110', 'C900503'], 1),
        (['C900110', 'C900504'], 1),
        (['C900110', 'C900505'], 1),
    ],
    'property': [(['C900210', 'C900501'], 2), (['C900210', 'C900502'], 1)],
}
# The word, the common and all meanings, and the elements of each value domain group of 1@1.
BY_HAND_DOMAINS: Final = [
    ('same one', 'same-meanings', (4, 4), 2),
    ('same two', 'same-meanings', (4, 4), 2),
    ('more of five', 'all-meanings-and-more', (4, 5), 1),
    ('more of six', 'all-meanings-and-more', (4, 6), 3),
    ('part three', 'part-of-meanings', (3, 4), 1),
    ('part two, twice', 'part-of-meanings', (2, 4), 2),
    ('part two, once', 'part-of-meanings', (2, 4), 1),
    ('half', 'half-or-more', (3, 5), 1),
]


def assert_by_hand(body: dict[str, Any]) -> None:
    for (field, side), expected in BY_HAND_CONCEPTS.items():
        found = [(g['concept']['code'], g['steps'], g['count']) for g in body[field][side]['groups']]
        assert found == expected, (field, side)
    for field, expected_sets in BY_HAND_SETS.items():
        found_sets = [([c['code'] for c in g['concepts']], g['count']) for g in body[field]['samePrimary']['groups']]
        assert found_sets == expected_sets, field
    for (field, side), (groups, elements) in BY_HAND_LEFT.items():
        assert body[field][side]['more'] == {'groups': groups, 'elements': elements}, (field, side)
    domains = [
        (g['valueDomain']['longName'], g['word'], (g['meanings']['common'], g['meanings']['together']), g['count'])
        for g in body['valueDomain']['groups']
    ]
    assert domains == [(f'domain {key}', word, share, count) for key, word, share, count in BY_HAND_DOMAINS]
    assert body['valueDomain']['more'] == {'groups': 2, 'elements': 3}
    assert body['valueDomain']['sameValueDomain'] == 2


def test_the_second_readings_grouping_gives_what_was_worked_out_by_hand() -> None:
    """A check of this module's oracle, not of the service."""
    reading = Reading(rows_of(rich_rows()), {code: set(above) for code, above in RICH_HIERARCHY.items() if above})

    assert_by_hand(expected_groups(reading, '1@1'))


def test_the_groups_of_an_element_hold_at_most_eight_of_each_word_in_order_and_say_what_is_left(rich: Served) -> None:
    """Given 1@1 with more than eight narrower, broader and same-primary object classes and value domains, when its
    groups are read, then each holds the first eight in the stated order, with what is left out."""
    body = answered(rich.client, groups_path('1@1'))

    assert_by_hand(body)


@pytest.mark.parametrize('retired', [False, True], ids=['without retired', 'retired=include'])
def test_every_elements_groups_are_those_of_the_second_reading_and_add_up_to_the_lists_total(
    either: Served, *, retired: bool
) -> None:
    """Given each element of an export, when its groups are read, then they are the second reading's and nothing else,
    the numbers of each component add up to `total`, and `total` is the list's."""
    query = 'retired=include' if retired else ''
    for ref in either.reading.items:
        body = answered(either.client, groups_path(ref, query))

        assert unnamed(body) == expected_groups(either.reading, ref, retired=retired), ref
        assert body['total'] == answered(either.client, related_path(ref, query))['total'], ref
        for field in COMPONENTS:
            part = body[field]
            grouped = sum(sum(g['count'] for g in part[side]['groups']) for side in SIDES)
            left = sum(part[side]['more']['elements'] for side in SIDES)
            assert grouped + left + part['sameConcepts'] + part['otherwise'] == body['total'], (ref, field)
        domain = body['valueDomain']
        counted = sum(g['count'] for g in domain['groups']) + domain['more']['elements']
        assert counted + domain['sameValueDomain'] + domain['otherwise'] == body['total'], ref


@pytest.mark.parametrize('retired', [False, True], ids=['without retired', 'retired=include'])
def test_the_list_filtered_by_any_group_the_route_gives_holds_exactly_that_groups_elements(
    either: Served, *, retired: bool
) -> None:
    """Given every group of every element of an export, when the list is read with the group's filter, then it holds
    `count` elements: those of the unfiltered list that are of the group, in the list's order."""
    query = 'retired=include' if retired else ''
    checked = 0
    for ref in either.reading.items:
        body = answered(either.client, groups_path(ref, query))
        listed = either.reading.related(ref, retired=retired)
        for group in groups_of(either.reading, body):
            asked = f'{group.query}&{query}' if query else group.query
            found = answered(either.client, related_path(ref, asked))

            expected = [ref_of(entry) for entry in listed if group.holds(entry)]
            assert (found['total'], refs_of(found['related'])) == (group.count, expected), (ref, asked)
            assert group.count == len(expected) > 0, (ref, asked)
            checked += 1

    assert checked > len(either.reading.items)


def test_retired_elements_count_and_order_the_groups_only_with_retired_include(rich: Served) -> None:
    """Given three retired elements of the narrower concept C900121, which has one other, then it comes second among
    the narrower ones with `retired=include`, with four, and its list holds them."""
    second = answered(rich.client, groups_path('1@1', 'retired=include'))['objectClass']['narrower']['groups'][1]

    assert (second['concept']['code'], second['count']) == ('C900121', 4)
    assert (
        answered(rich.client, related_path('1@1', f'{of_concept("object-class", "C900121")}&retired=include'))['total']
        == 4
    )
    assert answered(rich.client, related_path('1@1', of_concept('object-class', 'C900121')))['total'] == 1


def test_a_concept_is_named_as_the_release_names_it_and_has_no_name_where_the_release_lacks_it(rich: Served) -> None:
    """Given groups of concepts the release holds, of codes it does not (`C900,7`, `C900 8`) and of another source's
    code, then each concept of the release has the name the concept read gives it, and the others have a code alone."""
    body = answered(rich.client, groups_path('1@1'))

    narrower = body['objectClass']['narrower']['groups'][0]['concept']
    assert narrower == {'code': 'C900131', 'name': 'name of C900131'}
    assert body['objectClass']['samePrimary']['groups'][2]['concepts'] == [
        {'code': 'C900,7'},
        {'code': M, 'name': f'name of {M}'},
    ]
    # Another source's code that reads as one of the release's gets no name; the concept beside it has its own.
    assert body['property']['samePrimary']['groups'].pop()['concepts'] == [
        {'code': P, 'name': f'name of {P}'},
        {'code': 'C900502'},
    ]
    for concept in (*_concepts_of(body['objectClass']), *_concepts_of(body['property'])):
        code = concept['code']
        if code in RICH_HIERARCHY:
            assert concept == {'code': code, 'name': answered(rich.client, concept_path(code))['concept']['name']}
        else:
            assert concept == {'code': code}


def test_a_free_entrys_domains_of_the_same_kind_are_groups_without_meanings(rich: Served) -> None:
    body = answered(rich.client, groups_path('2@1'))

    groups = body['valueDomain']['groups']
    assert [(g['valueDomain']['longName'], g['word'], g['count']) for g in groups] == [
        ('domain free rep', 'same-kind-of-entry', 2),
        ('domain free int', 'same-kind-of-entry', 1),
    ]
    assert [set(g) for g in groups] == [{'valueDomain', 'word', 'count'}] * 2
    for group in groups:
        held = group['valueDomain']
        found = answered(rich.client, related_path('2@1', of_domain(held['id'], held['version'])))
        assert found['total'] == group['count']


def test_value_domains_alike_in_word_share_and_count_are_ordered_by_id_and_then_version(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given four value domains with the same meanings, one element each, ids 9, 10 and two versions of 20, then 9
    comes before 10 (as numbers) and version 2.31 before 2.4 (as decimals, D37)."""
    del reader
    export = Export()
    export.add(1, (OWN_CLASS, OWN_PROPERTY), export.domain('V0', numbered(1, 2)), concept='asked')
    for number, (public_id, version) in enumerate((('20', '2.31'), ('10', '1'), ('20', '2.4'), ('9', '1')), start=2):
        key = f'{public_id} {version}'
        export.ids[f'domain {key}'] = public_id
        written = export.domain(key, numbered(1, 2)).replace('<Version>1</Version>', f'<Version>{version}</Version>', 1)
        export.add(number, (OWN_CLASS, OWN_PROPERTY), written, concept='asked')
    load_export(database, tmp_path / 'export', *export.rows)

    with running_service() as client:
        groups = answered(client, groups_path('1@1'))['valueDomain']['groups']
        lists = [
            answered(client, related_path('1@1', of_domain(g['valueDomain']['id'], g['valueDomain']['version'])))
            for g in groups
        ]

    assert [(g['valueDomain']['id'], g['valueDomain']['version']) for g in groups] == [
        ('9', '1'),
        ('10', '1'),
        ('20', '2.31'),
        ('20', '2.4'),
    ]
    assert [refs_of(body['related']) for body in lists] == [['5@1'], ['3@1'], ['2@1'], ['4@1']]


# --- the answer ------------------------------------------------------------------------------------------------------


def test_the_answer_begins_as_the_counts_do_and_holds_the_three_components(rich: Served) -> None:
    """Given a release current, when the groups are read, then the export, licence, rule, release, element and total
    are those of the counts, and every component has its places."""
    body = answered(rich.client, groups_path('1@1'))
    counted = answered(rich.client, counts_path('1@1'))

    head = ('state', 'license', 'own', 'hierarchyOf', 'dataElement', 'total')
    assert set(body) == {*head, 'objectClass', 'property', 'valueDomain'}
    assert {name: body[name] for name in head} == {name: counted[name] for name in head}
    for field in COMPONENTS:
        assert set(body[field]) == {*SIDES, 'sameConcepts', 'otherwise'}
        for side in SIDES:
            assert set(body[field][side]) == {'groups', 'more'}
    assert set(body['valueDomain']) == {'groups', 'more', 'sameValueDomain', 'otherwise'}
    narrower = body['objectClass']['narrower']['groups'][0]
    assert set(narrower) == {'concept', 'steps', 'count'}
    assert set(body['objectClass']['samePrimary']['groups'][0]) == {'concepts', 'count'}
    domain = body['valueDomain']['groups'][0]
    assert set(domain) == {'valueDomain', 'word', 'meanings', 'count'}
    assert set(domain['valueDomain']) == {'id', 'version', 'longName'}


def test_with_no_release_nothing_is_narrower_or_broader_and_no_concept_is_named(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    del reader
    rows = rich_rows()
    load_export(database, tmp_path / 'export', *rows)
    reading = Reading(rows_of(rows), None)

    with running_service() as client:
        response = client.get(groups_path('1@1'))
        assert response.status_code == 200, response.text
        body = response.json()
        first = body['objectClass']['samePrimary']['groups'][0]
        found = answered(client, related_path('1@1', of_set('object-class', [c['code'] for c in first['concepts']])))
        narrower = answered(client, related_path('1@1', of_concept('object-class', 'C900122')))

    assert body['noHierarchy']
    assert 'hierarchyOf' not in body
    assert 'content-location' not in response.headers
    assert unnamed(body) == expected_groups(reading, '1@1')
    assert all(set(concept) == {'code'} for field in COMPONENTS for concept in _concepts_of(body[field]))
    assert found['total'] == first['count']
    assert narrower['total'] == 0


def test_a_named_release_gives_its_own_groups_and_an_unnamed_read_names_the_one_it_chose(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a second release in which C900122 is no longer below C900110, when it is named, then its groups and its
    lists are those of its hierarchy; unnamed, `Content-Location` names the current one and leads to the same body."""
    del reader
    moved_hierarchy = RICH_HIERARCHY | {'C900122': (FAR,)}
    first = named_release(tmp_path / 'release', FIXTURE_VERSION, RICH_HIERARCHY)
    second = named_release(tmp_path / 'other', SYNTHETIC_VERSION, moved_hierarchy)
    _ = load_current(database, first, second)
    rows = rich_rows()
    load_export(database, tmp_path / 'export', *rows)
    moved = Reading(rows_of(rows), parents_of(second))
    named = f'terminology=ncit@{SYNTHETIC_VERSION}'

    with running_service() as client:
        other = client.get(groups_path('1@1', named))
        unnamed_read = client.get(groups_path('1@1', 'retired=include'))
        assert (other.status_code, unnamed_read.status_code) == (200, 200), other.text
        followed = answered(client, unnamed_read.headers['content-location'])
        gone = answered(client, related_path('1@1', f'{of_concept("object-class", "C900122")}&{named}'))

    assert other.json()['hierarchyOf']['version'] == SYNTHETIC_VERSION
    assert unnamed(other.json()) == expected_groups(moved, '1@1')
    assert location(other) is None
    assert gone['total'] == 0
    assert location(unnamed_read) == (
        groups_path('1@1'),
        {'terminology': [f'ncit@{FIXTURE_VERSION}'], 'retired': ['include']},
    )
    assert followed == unnamed_read.json()


@pytest.mark.parametrize('current', [True, False], ids=['with a hierarchy', 'without'])
def test_the_groups_are_an_answer_the_contract_allows(
    database: Database, reader: Reader, tmp_path: Path, *, current: bool
) -> None:
    del reader
    if current:
        _ = load_current(database, named_release(tmp_path / 'release', FIXTURE_VERSION, RICH_HIERARCHY))
    load_export(database, tmp_path / 'export', *rich_rows())
    route = groups_path('{id}@{v}')

    with running_service() as client:
        responses = [client.get(groups_path(ref)) for ref in ('1@1', '2@1')]

    assert [response.status_code for response in responses] == [200, 200], responses[0].text
    assert route in contract()['paths'], f'the contract has no path {route}'
    schema = schemathesis.openapi.from_path(CONTRACT)  # pyright: ignore[reportUnknownMemberType]
    for response in responses:
        _ = schema[route]['GET'].validate_response(response)  # pyright: ignore[reportUnknownMemberType]


# --- the filter ------------------------------------------------------------------------------------------------------


def test_a_group_that_is_not_shown_has_its_list_too(rich: Served) -> None:
    """Given the narrower concept C900135, which is past the eighth, then its filter lists its one element."""
    body = answered(rich.client, related_path('1@1', of_concept('object-class', 'C900135')))

    assert body['total'] == 1
    assert [each['objectClass']['word'] for each in body['related']] == ['narrower']


# A filter of a group, filters of the list beside it, and how many of 1@1's related elements have all of them.
NARROWED: Final = {
    'its own word': (of_concept('object-class', 'C900122'), 'objectClass=narrower', 3),
    'another word of the component': (of_concept('object-class', 'C900122'), 'objectClass=broader', 0),
    'a word of the other component': (of_concept('object-class', 'C900122'), 'property=same-concepts', 3),
    'another word of the other component': (of_concept('object-class', 'C900122'), 'property=narrower', 0),
    'a word of the value domain': (of_domain('50001'), 'valueDomain=same-meanings', 0),
    'all of them': (
        of_concept('property', 'C900222'),
        'objectClass=same-concepts&property=narrower&valueDomain=not-related&retired=include',
        2,
    ),
}


@pytest.mark.parametrize('case', NARROWED)
def test_the_filter_of_a_group_narrows_together_with_the_lists_other_filters(rich: Served, case: str) -> None:
    group, others, count = NARROWED[case]
    alone = listed_by(rich.client, '1@1', group)

    body = answered(rich.client, related_path('1@1', f'{group}&{others}'))

    assert alone
    assert body['total'] == len(body['related']) == count
    assert set(refs_of(body['related'])) <= set(refs_of(alone))


NOTHING: Final = {
    'a concept no element has': of_concept('object-class', 'C999999'),
    'its own primary concept, as if it were narrower': of_concept('object-class', 'C900110'),
    'a narrower concept, as if it were a set beside its own': of_set('object-class', ['C900122']),
    'a code of another form': of_concept('property', 'no, such code'),
    'the longest value of a concept': of_concept('object-class', 'C' * 512),
    'a set no element has': of_set('object-class', ['C900110', 'C999999']),
    'the longest value of a set': of_set('property', ['C' * 1023, 'D' * 1024]),
    'a domain no element has': of_domain('999999999'),
    'a domain at another version': of_domain('50000', '9.99'),
}


@pytest.mark.parametrize('case', NOTHING)
def test_a_filter_of_the_right_form_that_nothing_matches_is_an_empty_list(rich: Served, case: str) -> None:
    body = answered(rich.client, related_path('1@1', NOTHING[case]))

    assert (body['total'], body['related'], body['next'], body['nextCursor']) == (0, [], None, None)


BY_CONCEPT: Final = 'component=object-class&primary=C900122'
BY_SET: Final = 'component=object-class&concepts=C900110%7CC900501'
BY_DOMAIN: Final = 'component=value-domain&domain=50000@1'
LONG: Final = 'C' * 513
LONG_SET: Final = 'C' * 2049  # 100 concepts of an item, the most the build takes (D37), fit below


def test_the_names_of_concepts_are_looked_up_by_the_index_of_their_codes(database: Database, rich: Served) -> None:
    """Given the store in which the groups are read, then no step of their query reads the release's concepts one by
    one: on a whole release that took 2 seconds, and nothing else of the answer shows it."""
    del rich

    async def plan(connection: asyncpg.Connection) -> str:
        states = {
            row['source']: f'"state_{row["id"]}"' for row in await connection.fetch('select * from oncospec.states')
        }
        _ = await connection.execute('set enable_seqscan = off')  # a small table is read whole unless that is dear
        query = related.groups_query(states['cadsr'], states['ncit'])
        rows = await connection.fetch(f'explain {query}', '1', '1', COMMON_MEANING, False)
        return '\n'.join(cast('str', row[0]) for row in rows)

    steps = database.run(plan)

    assert 'on concepts n' in steps
    assert 'Seq Scan on concepts n' not in steps


REFUSED_FILTERS: Final = {
    **{f'{component} without its parameter': f'component={component}' for component in ('object-class', 'property')},
    'value-domain without a domain': 'component=value-domain',
    'a concept and a set': f'{BY_CONCEPT}&concepts=C900110',
    'object-class with a domain': 'component=object-class&domain=50000@1',
    'property with a domain': 'component=property&domain=50000@1',
    'a concept beside a domain': f'{BY_CONCEPT}&domain=50000@1',
    'value-domain with a concept': 'component=value-domain&primary=C900122',
    'value-domain with a set': 'component=value-domain&concepts=C900110',
    'a domain beside a concept': f'{BY_DOMAIN}&primary=C900122',
    'a concept alone': 'primary=C900122',
    'a set alone': 'concepts=C900110',
    'a domain alone': 'domain=50000@1',
    'an unknown component': 'component=representation&primary=C900122',
    'a component in the body spelling': 'component=objectClass&primary=C900122',
    'a component in other case': 'component=Property&primary=C900122',
    'an empty component': 'component=&primary=C900122',
    'an empty component alone': 'component=',
    'an empty concept': 'component=object-class&primary=',
    'an empty set': 'component=object-class&concepts=',
    'an empty domain': 'component=value-domain&domain=',
    'a set with an empty code first': 'component=object-class&concepts=%7CC900110',
    'a set with an empty code last': 'component=object-class&concepts=C900110%7C',
    'a set with an empty code between': 'component=object-class&concepts=C900110%7C%7CC900501',
    'a set out of order': 'component=object-class&concepts=C900501%7CC900110',
    'a set with a code twice': 'component=object-class&concepts=C900110%7CC900110',
    **{
        f'a domain written {held}': f'component=value-domain&domain={held}'
        for held in ('50000', '50000@', '@1', 'abc@1', '050000@1', '50000@latest', '50000@1@1')
    },
    'a concept too long': f'component=object-class&primary={LONG}',
    'a set too long': f'component=object-class&concepts={LONG_SET}',
    'a component twice': f'component=object-class&{BY_CONCEPT}',
    'a concept twice': f'{BY_CONCEPT}&primary=C900122',
    'a set twice': f'{BY_SET}&concepts=C900110',
    'a domain twice': f'{BY_DOMAIN}&domain=50000@1',
}


@pytest.mark.parametrize('case', REFUSED_FILTERS)
def test_a_filter_of_a_group_in_a_wrong_form_is_an_invalid_request(rich: Served, case: str) -> None:
    """Given that each of the three accepted forms is answered, a wrong one is refused."""
    for accepted in (BY_CONCEPT, BY_SET, BY_DOMAIN):
        assert answered(rich.client, related_path('1@1', accepted))['total'] > 0

    _ = assert_problem(rich.client.get(related_path('1@1', REFUSED_FILTERS[case])), '/problems/invalid-request')


@pytest.mark.parametrize('suffix', [counts_path, groups_path], ids=['counts', 'groups'])
@pytest.mark.parametrize('query', [BY_CONCEPT, BY_SET, BY_DOMAIN, 'component=object-class'])
def test_the_counts_and_the_groups_take_no_filter_of_a_group(
    rich: Served, suffix: Callable[..., str], query: str
) -> None:
    assert answered(rich.client, related_path('1@1', BY_CONCEPT))['total'] == 3
    assert answered(rich.client, suffix('1@1'))['total'] > 0

    _ = assert_problem(rich.client.get(suffix('1@1', query)), '/problems/invalid-request')


# --- pages and cursors of a filtered list ----------------------------------------------------------------------------


def test_a_group_longer_than_a_page_is_walked_to_its_count(database: Database, reader: Reader, tmp_path: Path) -> None:
    """Given 150 elements of one narrower concept and 120 of another, when the first group's list is walked, then it
    holds the 150, a hundred and then fifty, and no other."""
    del reader
    _ = load_current(database, named_release(tmp_path / 'release', FIXTURE_VERSION, RICH_HIERARCHY))
    export = Export()
    listed = export.domain('one', numbered(1, 2))
    export.add(1, (f'{M}*', OWN_PROPERTY), listed)
    for first, count, code in ((1000, 150, 'C900121'), (2000, 120, 'C900122')):
        for number in range(first, first + count):
            export.add(number, (f'{code}*', OWN_PROPERTY), listed)
    load_export(database, tmp_path / 'export', *export.rows)
    path = related_path('1@1', of_concept('object-class', 'C900121'))

    with running_service() as client:
        group = answered(client, groups_path('1@1'))['objectClass']['narrower']['groups'][0]
        found = walk(client, path, 'related', 150)

    assert (group['concept']['code'], group['count']) == ('C900121', 150)
    assert sorted(int(each['id']) for each in found) == list(range(1000, 1150))


LINKED: Final = {
    'a concept': (of_concept('object-class', 'C900122'), {'component': 'object-class', 'primary': 'C900122'}),
    'a set with a comma in a code': (
        of_set('object-class', ['C900,7', M]),
        {'component': 'object-class', 'concepts': f'C900,7|{M}'},
    ),
    'a set with a blank in a code': (
        f'{of_set("object-class", ["C900 8", M])}&retired=include',  # its second element is a retired one
        {'component': 'object-class', 'concepts': f'C900 8|{M}', 'retired': 'include'},
    ),
    'a property set': (
        of_set('property', [P, 'C900501']),
        {'component': 'property', 'concepts': f'{P}|C900501'},
    ),
    'a value domain': (of_domain('50000'), {'component': 'value-domain', 'domain': '50000@1'}),
}


@pytest.mark.parametrize('case', LINKED)
def test_next_and_content_location_carry_the_filter_of_a_group(
    rich: Served, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Given pages of one element, when a group's list is read with no release named, then `next` and
    `Content-Location` name the release, the filter and the cursor, nothing else, and lead to the same answers."""
    monkeypatch.setattr('oncospec.service.related.PAGE', 1)
    query, asked = LINKED[case]
    said = {name: [value] for name, value in asked.items()} | {'terminology': [f'ncit@{FIXTURE_VERSION}']}
    path, bare = related_path('1@1', query), related_path('1@1')

    first = rich.client.get(path)
    assert first.status_code == 200, first.text
    cursor = first.json()['nextCursor']
    second = rich.client.get(with_query(path, f'cursor={cursor}'))
    assert second.status_code == 200, second.text

    assert linked(first.json()['next']) == (bare, said | {'cursor': [cursor]})
    assert location(first) == (bare, said)
    assert location(second) == (bare, said | {'cursor': [cursor]})
    assert answered(rich.client, first.json()['next']) == second.json()
    assert answered(rich.client, second.headers['content-location']) == second.json()
    assert refs_of(first.json()['related']) != refs_of(second.json()['related'])


OTHER_FILTERS: Final = {
    'no filter': '',
    'another concept': of_concept('object-class', 'C900123'),
    'the same concept of the other component': of_concept('property', 'C900122'),
    'a set': of_set('object-class', [M, 'C900501']),
    'a domain': of_domain('50000'),
    'the same and a word': f'{of_concept("object-class", "C900122")}&objectClass=narrower',
}


@pytest.mark.parametrize('other', OTHER_FILTERS)
def test_a_cursor_of_a_groups_list_is_bound_to_its_filter(
    rich: Served, monkeypatch: pytest.MonkeyPatch, other: str
) -> None:
    monkeypatch.setattr('oncospec.service.related.PAGE', 1)
    group = of_concept('object-class', 'C900122')
    cursor = cursor_of(rich.client, related_path('1@1', group))
    assert answered(rich.client, related_path('1@1', f'{group}&cursor={cursor}'))['related']

    url = with_query(related_path('1@1', OTHER_FILTERS[other]), f'cursor={cursor}')

    assert 'cursor' in assert_problem(rich.client.get(url), '/problems/invalid-request')['detail']


def test_a_cursor_of_the_whole_list_is_refused_with_the_filter_of_a_group(
    rich: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr('oncospec.service.related.PAGE', 1)
    cursor = cursor_of(rich.client, related_path('1@1'))
    group = of_concept('object-class', 'C900122')
    assert answered(rich.client, related_path('1@1', group))['total'] == 3

    url = related_path('1@1', f'{group}&cursor={cursor}')

    assert 'cursor' in assert_problem(rich.client.get(url), '/problems/invalid-request')['detail']


def test_the_cursor_does_not_grow_with_the_filter(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a set of forty concepts two elements have, then the cursor of its list is as long as without a filter."""
    del reader
    monkeypatch.setattr('oncospec.service.related.PAGE', 1)
    codes = [M, *(f'C91{n:04}' for n in range(40))]
    held = ' '.join([f'{M}*', *codes[1:]])
    export = Export()
    listed = export.domain('one', numbered(1, 2))
    for number in (1000, 1001, 1002):
        export.add(number, (f'{M}*' if number == 1000 else held, OWN_PROPERTY), listed)
    load_export(database, tmp_path / 'export', *export.rows)

    with running_service() as client:
        plain = answered(client, related_path('1000@1'))
        filtered = answered(client, related_path('1000@1', of_set('object-class', codes)))
        assert answered(client, filtered['next'])['related']

    assert filtered['total'] == 2
    assert len(filtered['nextCursor']) == len(plain['nextCursor'])


# --- cost (D26) ------------------------------------------------------------------------------------------------------


def _many_groups(count: int) -> list[str]:
    """1@1 with `count` groups of narrower object classes, `count` of same-primary ones and `count` of value
    domains, one element each."""
    export = Export()
    own = export.domain('V0', numbered(1, 2))
    other = export.domain('other', numbered(71, 72))
    export.add(1, (f'{M}*', OWN_PROPERTY), own, concept='asked')
    for n in range(count):
        export.add(10_000 + n, (f'C92{n:04}*', OWN_PROPERTY), other)
        export.add(20_000 + n, (f'{M}* C93{n:04}', OWN_PROPERTY), other)
        export.add(30_000 + n, (f'{M}*', OWN_PROPERTY), export.domain(f'domain {n}', numbered(1, 2)), concept='asked')
    return export.rows


def test_four_times_the_groups_make_neither_the_answer_nor_the_rows_read_grow(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given N and 4N groups at each of three places, when the groups are read, then eight of each are answered, the
    answer is no longer but for the digits of what is left out, and the store hands the service as many rows."""
    del reader
    few, many = 40, 160
    hierarchy: dict[str, tuple[str, ...]] = {M: ()} | {f'C92{n:04}': (M,) for n in range(many)}
    _ = load_current(database, named_release(tmp_path / 'release', FIXTURE_VERSION, hierarchy))
    rows: dict[int, int] = {}
    lengths: dict[int, int] = {}

    for day, count in (('2026-07-02', few), ('2026-07-03', many)):
        load_export(database, tmp_path / day, *_many_groups(count), day=day)
        with running_service() as client, monkeypatch.context() as patch:
            handed = rows_read(patch)
            response = client.get(groups_path('1@1'))
            rows[count] = sum(handed)
        assert response.status_code == 200, response.text
        body = response.json()
        lengths[count] = len(response.content)
        left = {'groups': count - SHOWN, 'elements': count - SHOWN}
        for part in (body['objectClass']['narrower'], body['objectClass']['samePrimary'], body['valueDomain']):
            assert (len(part['groups']), part['more']) == (SHOWN, left)
        assert body['total'] == 3 * count

    assert rows[few] == rows[many], rows
    assert lengths[many] - lengths[few] <= 32, lengths
