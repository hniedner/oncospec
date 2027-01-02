# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (the answers are JSON and schemathesis's loader is untyped)
"""Behaviour of `GET|HEAD /terminology/{t}@{v}/concepts:nearby?codes=` (A18, D43), through the service: which concepts
stand in which group, their order, the refusals and what the read costs.

The rules this route shares with the others (tag, 304, lifetime, HEAD, trace context, CORS, 405, 404, 501, 503) are
in test_service_http.py and test_service_problems.py; two loaded states are in test_service_two_states.py.

The releases are synthetic and hold only what is written here; every expected value is worked out from that.
"""

from contextlib import contextmanager
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from urllib.parse import parse_qsl
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
import pytest
import schemathesis

from oncospec.service import create_app
from tests.ncit_support import DEPRECATED
from tests.ncit_support import STATUS_LIST
from tests.ncit_support import build_document
from tests.ncit_support import declaration
from tests.ncit_support import defining
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import parent
from tests.service_support import CONTRACT
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import concept_path
from tests.service_support import rows_read
from tests.store_support import load_current

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    from httpx2 import Response

    from tests.service_support import Reader
    from tests.store_support import Database

NEARBY: Final = '/terminology/ncit@26.09d/concepts:nearby'
STATE: Final = {'terminology': 'ncit', 'version': '26.09d', 'date': 'September 28, 2026'}
GROUPS: Final = ('parents', 'children', 'siblings')
DECLARED: Final = ''.join(
    declaration('owl:AnnotationProperty', code, label)
    for code, label in (('P106', 'Semantic_Type'), ('P108', 'Preferred_Name'), ('P310', 'Concept_Status'))
)


@contextmanager
def served(database: Database, directory: Path, body: str) -> Generator[TestClient]:
    """The service over a release holding `body`, made current."""
    state = build_document(directory, document(STATUS_LIST + DECLARED + body))
    _ = load_current(database, state)
    with TestClient(create_app(), follow_redirects=False) as running:
        yield running


def nearby(client: TestClient, codes: str) -> dict[str, Any]:
    return answered(client, f'{NEARBY}?codes={codes}')


def assert_conforms(response: Response) -> None:
    """The response is one the contract allows for the route: its status, headers and body schema."""
    described = schemathesis.openapi.from_path(CONTRACT)
    _ = described['/terminology/{t}@{v}/concepts:nearby']['GET'].validate_response(response)


def group(total: int, *concepts: dict[str, Any]) -> dict[str, Any]:
    return {'total': total, 'concepts': list(concepts)}


def leaf(code: str, of: str, children: int = 0) -> dict[str, Any]:
    """The item of an active concept without a name."""
    return {'code': code, 'stage': 'active', 'childCount': children, 'of': of}


def told(body: dict[str, Any]) -> dict[str, tuple[int, list[tuple[str, str]]]]:
    """Each group's total and, in order, each concept's code with the code it is reached from."""
    return {
        name: (body[name]['total'], [(item['code'], item['of']) for item in body[name]['concepts']]) for name in GROUPS
    }


# C50 is asked. It has C10 by both kinds of edge and C9 by definition only. Its children: C100 stated, C60 defining,
# C70 both. The other children of C9 and C10: C30, C40 (defining), and C45, which is under both. C5 is above C10 and
# C200 below C100: two steps away.
ONE_CODE: Final = ''.join(
    (
        klass('C5'),
        klass('C9', '<P108>Nine</P108>', '<P106>Some Type</P106>'),
        klass('C10', '<P108>Ten</P108>', parent('C5')),
        klass('C50', parent('C10'), defining('C10'), defining('C9')),
        klass('C30', parent('C9')),
        klass('C40', defining('C10')),
        klass('C45', parent('C9'), parent('C10')),
        klass('C60', defining('C50')),
        klass('C70', parent('C50'), defining('C50')),
        klass('C100', '<P108>Hundred</P108>', parent('C50')),
        klass('C200', parent('C100')),
    )
)


def test_one_code_answers_its_parents_children_and_siblings_over_both_kinds_of_edge(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a concept with parents, children and siblings held by stated edges, defining edges or both, when its
    nearby concepts are read, then 200 as the contract states, with A2's `state` and `license` and the code asked, each
    group with its total and, by code number, each concept once: A2's summary, `stage`, the number of its children and
    `of`; nothing two steps away."""
    del reader
    with served(database, tmp_path, ONE_CODE) as client:
        response = client.get(f'{NEARBY}?codes=C50')
        assert response.status_code == 200, response.text
        concept = answered(client, concept_path('C50'))

    assert_conforms(response)
    assert response.json() == {
        'state': concept['state'],
        'license': concept['license'],
        'codes': ['C50'],
        'parents': group(
            2,
            {
                'code': 'C9',
                'name': 'Nine',
                'semanticTypes': ['Some Type'],
                'stage': 'active',
                'childCount': 3,
                'of': 'C50',
            },
            {'code': 'C10', 'name': 'Ten', 'stage': 'active', 'childCount': 3, 'of': 'C50'},
        ),
        'children': group(
            3,
            leaf('C60', 'C50'),
            leaf('C70', 'C50'),
            {'code': 'C100', 'name': 'Hundred', 'stage': 'active', 'childCount': 1, 'of': 'C50'},
        ),
        'siblings': group(3, leaf('C30', 'C50'), leaf('C40', 'C50'), leaf('C45', 'C50')),
    }


# C500 has the parent C900 and the children C10, C100; C600 the parent C800 and the children C9, C11; C300 is a child
# of both. C101 is under C900, C12 under C800, C301 under both.
TWO_CODES: Final = ''.join(
    (
        klass('C800'),
        klass('C900'),
        klass('C500', parent('C900')),
        klass('C600', parent('C800')),
        klass('C10', parent('C500')),
        klass('C100', parent('C500')),
        klass('C300', parent('C500'), parent('C600')),
        klass('C9', parent('C600')),
        klass('C11', parent('C600')),
        klass('C101', parent('C900')),
        klass('C12', parent('C800')),
        klass('C301', parent('C900'), parent('C800')),
    )
)
ORDERS: Final = {
    'C500,C600': {
        'parents': (2, [('C900', 'C500'), ('C800', 'C600')]),
        'children': (
            5,
            [('C10', 'C500'), ('C100', 'C500'), ('C300', 'C500'), ('C9', 'C600'), ('C11', 'C600')],
        ),
        'siblings': (3, [('C101', 'C500'), ('C301', 'C500'), ('C12', 'C600')]),
    },
    'C600,C500': {
        'parents': (2, [('C800', 'C600'), ('C900', 'C500')]),
        'children': (
            5,
            [('C9', 'C600'), ('C11', 'C600'), ('C300', 'C600'), ('C10', 'C500'), ('C100', 'C500')],
        ),
        'siblings': (3, [('C12', 'C600'), ('C301', 'C600'), ('C101', 'C500')]),
    },
}


@pytest.mark.parametrize(('codes', 'expected'), ORDERS.items(), ids=ORDERS.keys())
def test_a_group_lists_the_first_codes_concepts_first_and_names_the_first_code_reaching_each(
    database: Database, reader: Reader, tmp_path: Path, codes: str, expected: dict[str, Any]
) -> None:
    """Given two codes that share a child and a sibling, when their nearby concepts are read in either order, then
    `codes` is as asked, each group holds the first code's concepts first and each code's by code number, and a concept
    both reach stands once with the first of them as `of`."""
    del reader
    with served(database, tmp_path, TWO_CODES) as client:
        body = nearby(client, codes)

    assert body['codes'] == codes.split(',')
    assert told(body) == expected


# C500 and C600 are asked. C20 is a parent of C500 and a sibling of C600; C50 a parent of C500 and a child of C600;
# C30 a child of C500 and a sibling of C600. C40 is a sibling of C600 alone.
TWO_WAYS: Final = ''.join(
    (
        klass('C800'),
        klass('C20', parent('C800')),
        klass('C50', parent('C600')),
        klass('C500', parent('C20'), parent('C50')),
        klass('C600', parent('C800')),
        klass('C30', parent('C500'), parent('C800')),
        klass('C40', parent('C800')),
    )
)


@pytest.mark.parametrize(
    ('codes', 'parents'),
    [
        ('C500,C600', [('C20', 'C500'), ('C50', 'C500'), ('C800', 'C600')]),
        ('C600,C500', [('C800', 'C600'), ('C20', 'C500'), ('C50', 'C500')]),
    ],
)
def test_a_concept_reached_in_two_ways_stands_in_the_first_group_alone(
    database: Database, reader: Reader, tmp_path: Path, codes: str, parents: list[tuple[str, str]]
) -> None:
    """Given concepts that are a parent of one asked code and a sibling or a child of the other, and one that is a child
    of one and a sibling of the other, when the two are asked, then each stands once, in the first of `parents`,
    `children`, `siblings` that reaches it, and the totals count it once. `of` is the code to which it stands as that
    group says, though the other code, asked first, reaches it too."""
    del reader
    with served(database, tmp_path, TWO_WAYS) as client:
        body = nearby(client, codes)

    assert told(body) == {
        'parents': (3, parents),
        'children': (1, [('C30', 'C500')]),
        'siblings': (1, [('C40', 'C600')]),
    }


# C100, C200 and C300 are asked: C100 is the parent of C200 and C300, which are each other's sibling. C100 also has the
# parent C50, under which C500 is its sibling, and the child C400, a sibling of C200 and C300.
ASKED: Final = ''.join(
    (
        klass('C50'),
        klass('C100', parent('C50')),
        klass('C200', parent('C100')),
        klass('C300', parent('C100')),
        klass('C400', parent('C100')),
        klass('C500', parent('C50')),
    )
)


def test_none_of_the_asked_codes_stands_in_a_group_or_is_counted(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given asked codes that are each other's parent, child and sibling, when they are read, then none of them is in a
    group or counted in a total, and the other concepts near them are."""
    del reader
    with served(database, tmp_path, ASKED) as client:
        body = nearby(client, 'C100,C200,C300')

    assert [body[name] for name in GROUPS] == [
        group(1, leaf('C50', 'C100', 2)),
        group(1, leaf('C400', 'C100')),
        group(1, leaf('C500', 'C100')),
    ]


def test_a_parent_code_without_a_concept_is_listed_with_its_code_alone(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given two concepts whose parent code C999 is no concept of the release, when one is asked, then `parents` holds
    `code` and `of` alone, the other child of C999 is its sibling, and the answer is one the contract allows."""
    del reader
    body = klass('C10', parent('C999')) + klass('C20', parent('C999'))
    with served(database, tmp_path, body) as client:
        response = client.get(f'{NEARBY}?codes=C10')
        assert response.status_code == 200, response.text

    assert_conforms(response)
    assert [response.json()[name] for name in GROUPS] == [
        group(1, {'code': 'C999', 'of': 'C10'}),
        group(0),
        group(1, leaf('C20', 'C10')),
    ]


def test_a_concept_with_no_parent_and_no_child_has_three_empty_groups(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a concept without any parent edge in either direction, beside concepts that have them, when it is asked,
    then 200 with each group `total` 0 and no concept."""
    del reader
    with served(database, tmp_path, klass('C7') + klass('C8') + klass('C9', parent('C8'))) as client:
        body = nearby(client, 'C7')

    assert [body[name] for name in GROUPS] == [group(0), group(0), group(0)]


def test_a_retired_concept_is_reached_and_says_that_it_is_retired(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a retired and deprecated child, when its parent is asked, then it is listed with its status, `deprecated`
    and the stage `retired`."""
    del reader
    body = klass('C5') + klass('C6', parent('C5'), '<P310>Retired_Concept</P310>', DEPRECATED)
    with served(database, tmp_path, body) as client:
        children = nearby(client, 'C5')['children']

    assert children == group(
        1,
        {
            'code': 'C6',
            'status': ['Retired_Concept'],
            'deprecated': True,
            'stage': 'retired',
            'childCount': 0,
            'of': 'C5',
        },
    )


# C500 is asked before C600. C500 has twelve parents, C99 to C110, which order differently as text; C99 has twelve other
# children; C500 has eight children, all with higher numbers than the five of C600.
PARENTS_OF_C500: Final = [f'C{number}' for number in range(99, 111)]
SIBLINGS: Final = [f'C{number}' for number in range(895, 907)] + ['C1000']
CHILDREN_OF_C500: Final = [f'C{number}' for number in range(2000, 2008)]
CHILDREN_OF_C600: Final = ['C9', 'C10', 'C11', 'C12', 'C13']
MANY: Final = ''.join(
    [klass(code) for code in PARENTS_OF_C500]
    + [klass('C500', *[parent(code) for code in PARENTS_OF_C500]), klass('C600')]
    + [klass(code, parent('C99')) for code in SIBLINGS]
    + [klass(code, parent('C500')) for code in CHILDREN_OF_C500]
    + [klass(code, parent('C600')) for code in CHILDREN_OF_C600]
)


def test_a_group_of_more_than_ten_states_its_whole_number_and_holds_the_first_ten(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given groups of more than ten, when the two codes are asked, then each `total` is the whole number and its
    concepts are the first ten of the group's order: by code number, and all eight children of the first code before
    two of the second's, though those have lower numbers."""
    del reader
    with served(database, tmp_path, MANY) as client:
        body = nearby(client, 'C500,C600')

    assert told(body) == {
        'parents': (12, [(code, 'C500') for code in PARENTS_OF_C500[:10]]),
        'children': (
            13,
            [(code, 'C500') for code in CHILDREN_OF_C500] + [('C9', 'C600'), ('C10', 'C600')],
        ),
        'siblings': (13, [(code, 'C500') for code in SIBLINGS[:10]]),
    }


# --- refusals ---

HELD: Final = ''.join(klass(code) for code in ('C1', 'C2', 'C3', 'C4', 'C10')) + klass('C11', parent('C999'))
REFUSED: Final = {
    'no codes': '',
    'empty codes': '?codes=',
    'four codes': '?codes=C1,C2,C3,C4',
    'a code twice': '?codes=C1,C2,C1',
    'a code in lower case': '?codes=c1',
    'a leading zero': '?codes=C01',
    'a space before a code': '?codes=C1,%20C2',
    'a space after the list': '?codes=C1%20',
    'a trailing comma': '?codes=C1,',
    'an empty code between two': '?codes=C1,,C2',
    'a code of eleven characters': '?codes=C1000000000',
    'codes twice': '?codes=C1&codes=C2',
    'codes twice alike': '?codes=C1&codes=C1',
    'an unknown parameter': '?codes=C1&color=blue',
    'a parameter of the lists': '?codes=C1&cursor=AAAA',
}


@pytest.mark.parametrize('query', REFUSED.values(), ids=REFUSED.keys())
def test_a_query_outside_the_contract_is_an_invalid_request(
    database: Database, reader: Reader, tmp_path: Path, query: str
) -> None:
    """Given `codes` missing, empty, more than three, a code twice, of another form, the parameter twice or another
    parameter, then 400 `invalid-request`; three held codes are answered."""
    del reader
    with served(database, tmp_path, HELD) as client:
        refused = client.get(f'{NEARBY}{query}')
        allowed = client.get(f'{NEARBY}?codes=C1,C2,C3')

    _ = assert_problem(refused, '/problems/invalid-request')
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()['codes'] == ['C1', 'C2', 'C3']


UNKNOWN: Final = {
    'the only code': ('C7', 'C7'),
    'the second of two': ('C1,C7', 'C7'),
    'a code that is only named as a parent': ('C999', 'C999'),
    'the longest list the contract allows': ('C100000001,C100000002,C100000003', 'C100000001'),
}


@pytest.mark.parametrize(('codes', 'named'), UNKNOWN.values(), ids=UNKNOWN.keys())
def test_a_code_the_release_does_not_hold_is_an_unknown_concept_naming_it(
    database: Database, reader: Reader, tmp_path: Path, codes: str, named: str
) -> None:
    """Given a well-formed code that is no concept of the release, alone or beside a held one, then 404
    `unknown-concept` naming that code and the release, with its `state`."""
    del reader
    with served(database, tmp_path, HELD) as client:
        body = assert_problem(client.get(f'{NEARBY}?codes={codes}'), '/problems/unknown-concept')

    assert body['state'] == STATE
    assert named in body['detail']
    assert 'ncit@26.09d' in body['detail']


def test_current_answers_as_the_release_and_names_its_pinned_url_with_the_codes(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given the release is current, when the nearby concepts are read from `current`, then the body is that of the
    pinned read and `Content-Location` is the pinned path with the same `codes`."""
    del reader
    with served(database, tmp_path, TWO_CODES) as client:
        response = client.get(f'{NEARBY.replace("@26.09d", "@current")}?codes=C600,C500')
        pinned = nearby(client, 'C600,C500')

    assert response.status_code == 200, response.text
    assert response.json() == pinned
    location = urlsplit(response.headers['content-location'])
    assert (location.scheme, location.netloc, location.path) == ('', '', NEARBY)
    assert parse_qsl(location.query) == [('codes', 'C600,C500')]


# --- the cost (D26) ---


def test_four_times_the_siblings_take_no_more_queries_and_no_more_than_four_times_the_rows(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a parent with N children and one with 4N, when a child of each is asked, then both answers hold ten
    siblings with the whole number as `total`, and the larger takes as many queries (none per sibling) and hands the
    service at most four times the rows (D26)."""
    del reader
    small = [f'C{number}' for number in range(1000, 1050)]
    large = [f'C{number}' for number in range(2000, 2200)]
    body = ''.join(
        [klass('C1'), klass('C2')]
        + [klass(code, parent('C1')) for code in small]
        + [klass(code, parent('C2')) for code in large]
    )
    with served(database, tmp_path, body) as client:
        _ = nearby(client, small[0])  # what a connection reads once is not counted
        _ = nearby(client, large[0])
        handed = rows_read(monkeypatch)
        few = nearby(client, small[0])
        of_few = list(handed)
        handed.clear()
        many = nearby(client, large[0])
        of_many = list(handed)

    assert [(answer['siblings']['total'], len(answer['siblings']['concepts'])) for answer in (few, many)] == [
        (49, 10),
        (199, 10),
    ]
    assert len(of_many) == len(of_few)
    assert sum(of_many) <= 4 * sum(of_few)
