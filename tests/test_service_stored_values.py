# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of S5, what stored values mean (#231): `POST /semantic/values:resolve?terminology=`, through the service
over a small caDSR export and synthetic NCIt releases.

The export's concept domain is the one of test_service_permissible_values.py, whose hand-written expectations are read
here too; every other expected value is a literal of this module. Nothing is computed by the service's code.
"""

import functools
import json
import os
import re
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

import pytest
import schemathesis

from oncospec import service
from oncospec import store
from tests.service_support import CONTRACT
from tests.service_support import administer
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import contract
from tests.store_support import FIXTURE_VERSION
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import load_current
from tests.test_build_cadsr import bare_row
from tests.test_build_cadsr import part
from tests.test_service_permissible_values import CHECKED_VALUES
from tests.test_service_permissible_values import MERGED_INTO
from tests.test_service_permissible_values import NCIT
from tests.test_service_permissible_values import NCIT_LICENSE
from tests.test_service_permissible_values import NOT_CHECKED
from tests.test_service_permissible_values import OWN_EXPORT
from tests.test_service_permissible_values import OWN_STATE
from tests.test_service_permissible_values import built
from tests.test_service_permissible_values import expected_checked
from tests.test_service_permissible_values import load_releases
from tests.test_service_permissible_values import plain
from tests.test_service_permissible_values import value
from tests.test_service_problems import BACKSTOP
from tests.test_service_problems import locked_table
from tests.test_service_registry import license_for
from tests.test_service_registry import load_export
from tests.test_service_registry import running_service

if TYPE_CHECKING:
    from collections.abc import Iterator
    from collections.abc import Sequence
    from pathlib import Path

    from fastapi.testclient import TestClient
    import httpx2

    from tests.service_support import Reader
    from tests.store_support import Database

ROUTE: Final = '/semantic/values:resolve'
JSON: Final = 'application/json'
MAX_ITEMS: Final = 100
MAX_BODY: Final = 65536
POSITION: Final = 17
SENTINEL: Final = 'Zq7Sentinel'
ORIGIN: Final = 'https://elsewhere.example'
UNKNOWN_RELEASE: Final = 'terminology=ncit@25.01a'


def element(public_id: str, values: Sequence[str], version: str = '1', kind: str = 'Enumerated') -> str:
    """The data element `public_id@version`, whose value domain is `5{public_id}@{version}` holding `values`."""
    listed = f'<PermissibleValues>\n{"".join(values)}</PermissibleValues>\n' if values else ''
    inner = f'<ValueDomainType>{kind}</ValueDomainType>\n{listed}'
    domain = part('VALUEDOMAIN', f'5{public_id}', f'domain {public_id}', inner, version)
    return bare_row(domain, public_id=public_id, version=version)


# Meaning numbers from 21: those below belong to `CHECKED_VALUES`.
DATES: Final = '<PVBEGINDATE>2001-02-03</PVBEGINDATE><PVENDDATE>2002-03-04</PVENDDATE>'
GRADES: Final = [
    value(21, 'Grade 3', ('C900001', NCIT, '0'), DATES),
    value(22, 'tab\there'),
    value(23, 'line\nbreak'),
]
LOOK_ALIKES: Final = [value(11, 'low grade'), value(12, 'Low Grade'), value(13, 'LowGrade '), value(14, 'low grade')]
TWICE: Final = [value(33, 'twice'), value(31, 'between'), value(32, 'twice'), value(30, 'twice')]
ROWS: Final = (
    element('101', GRADES),
    element('102', LOOK_ALIKES),
    element('103', TWICE),
    element('104', [value(41, 'ten')], version='10'),
    element('104', [value(42, 'two')], version='2'),
    element('104', [value(43, 'two and more')], version='2.31'),
    element('106', [value(61, 'elsewhere')]),
    element('107', [], kind='NonEnumerated'),
    element('108', CHECKED_VALUES),
)


def asked(public_id: str, text: str, version: str = '1') -> dict[str, Any]:
    return {'dataElement': {'id': public_id, 'version': version}, 'value': text}


GRADE: Final = asked('101', 'Grade 3')


def domain_of(public_id: str, count: int, version: str = '1', kind: str = 'Enumerated') -> dict[str, Any]:
    return {
        'id': f'5{public_id}',
        'version': version,
        'longName': f'domain {public_id}',
        'type': kind,
        'valueCount': count,
    }


def meaning_of(number: int) -> dict[str, str]:
    return {'id': str(number), 'version': '1', 'name': f'meaning {number}'}


def held(text: str, number: int) -> dict[str, Any]:
    """A permissible value without concepts."""
    return {'value': text, 'meaning': meaning_of(number)}


@functools.cache
def contract_route() -> Any:  # noqa: ANN401 - schemathesis is untyped
    return schemathesis.openapi.from_path(CONTRACT)[ROUTE]['POST']  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]


def send(
    client: TestClient, content: bytes, query: str = '', content_type: str | None = JSON, **headers: str
) -> httpx2.Response:
    typed = {} if content_type is None else {'Content-Type': content_type}
    return client.post(f'{ROUTE}?{query}' if query else ROUTE, content=content, headers=typed | headers)


def body_of(*questions: object) -> bytes:
    """Every character outside ASCII as a JSON escape, so that a lone surrogate can be sent."""
    return json.dumps({'questions': list(questions)}).encode('ascii')


def resolve(client: TestClient, *questions: dict[str, Any], query: str = '') -> dict[str, Any]:
    """The 200 answer, which the contract allows."""
    response = send(client, body_of(*questions), query)
    assert response.status_code == 200, response.text
    _ = contract_route().validate_response(response)
    return response.json()


def results(client: TestClient, *questions: dict[str, Any], query: str = '') -> list[dict[str, Any]]:
    found = resolve(client, *questions, query=query)['results']
    assert [each['question'] for each in found] == list(questions)
    return found


def without_question(result: dict[str, Any]) -> dict[str, Any]:
    return {name: member for name, member in result.items() if name != 'question'}


@pytest.fixture
def client(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over this module's export, current, and two NCIt releases, `FIXTURE_VERSION` current."""
    del reader
    load_releases(database, tmp_path)
    load_export(database, tmp_path / 'export', *ROWS)
    with running_service() as running:
        yield running


# --- what a value leads to -------------------------------------------------------------------------------------------


ACTIVE_ATTRIBUTION: Final = f'NCI Thesaurus {FIXTURE_VERSION} (September 28, 2026), National Cancer Institute'


def test_a_stored_value_leads_to_its_permissible_value_meaning_and_concept_and_names_the_source_versions(
    client: TestClient,
) -> None:
    """Given a value with an end date, then `found` with the domain, the value, its dates, its meaning and the concept
    with its stage, and the answer names the caDSR export and the NCIt release."""
    body = resolve(client, GRADE)

    assert body.pop('checkedAgainst') | {'note': ''} == {
        'terminology': 'ncit',
        'version': FIXTURE_VERSION,
        'date': 'September 28, 2026',
        # Nothing of the history file is shown for an active concept, so the attribution does not name it.
        'license': NCIT_LICENSE | {'attribution': ACTIVE_ATTRIBUTION},
        'note': '',
    }
    assert body.pop('primaryConcept')['stated'] is False
    concept: dict[str, object] = {'system': NCIT, 'code': 'C900001', 'role': 'value meaning', 'order': '0'}
    concept['check'] = {'name': 'Alpha', 'stage': 'active'}
    [result] = body.pop('results')
    assert body == {'state': OWN_STATE, 'license': license_for(OWN_EXPORT)}
    result['permissibleValues'] = plain(result['permissibleValues'])
    assert result == {
        'question': GRADE,
        'outcome': 'found',
        'valueDomain': domain_of('101', 3),
        'permissibleValues': [
            {
                'value': 'Grade 3',
                'beginDate': '2001-02-03',
                'endDate': '2002-03-04',
                'meaning': meaning_of(21) | {'concepts': [concept]},
            }
        ],
    }


def test_the_four_outcomes_are_told_apart_in_one_call_each_at_its_questions_position(client: TestClient) -> None:
    """Given one question of each outcome, and an element unknown beside one known in other versions, then each result
    holds exactly the members of its outcome; `versions` are those the export has, by number."""
    found = results(
        client,
        asked('999', 'Grade 3'),
        asked('103', 'twice'),
        asked('101', 'Grade 9'),
        GRADE,
        asked('104', 'two', '3'),
        asked('101', 'Grade 3', '1.0'),
    )

    assert [each['outcome'] for each in found] == [
        'unknown-data-element',
        'ambiguous',
        'no-such-value',
        'found',
        'unknown-data-element',
        'unknown-data-element',
    ]
    assert without_question(found[0]) == {'outcome': 'unknown-data-element'}
    assert without_question(found[2]) == {'outcome': 'no-such-value', 'valueDomain': domain_of('101', 3)}
    assert without_question(found[4]) == {'outcome': 'unknown-data-element', 'versions': ['2', '2.31', '10']}
    assert without_question(found[5]) == {'outcome': 'unknown-data-element', 'versions': ['1']}


def test_a_value_listed_several_times_is_ambiguous_with_every_one_of_them_in_the_exports_order(
    client: TestClient,
) -> None:
    [result] = results(client, asked('103', 'twice'))

    assert result['outcome'] == 'ambiguous'
    assert result['valueDomain'] == domain_of('103', 4)
    assert plain(result['permissibleValues']) == [held('twice', 33), held('twice', 32), held('twice', 30)]


# --- exact comparison ------------------------------------------------------------------------------------------------

OTHER_VALUES: Final = [
    'grade 3',
    'GRADE 3',
    ' Grade 3',
    'Grade 3 ',
    'Grade  3',
    'Grade3',
    'Gra de 3',
    'Grade\t3',
    'Grade\u00a03',
    'Grade\n3',
    'Grade 3\n',
]


def test_a_value_differing_only_in_case_or_blanks_is_another_value_and_named_as_alike(client: TestClient) -> None:
    """Given `Grade 3` listed, when it is asked in another case, or with a blank, tab or line break added, doubled or
    left out, then never `found`: `no-such-value`, with the listed value as `alike`."""
    found = results(client, *(asked('101', text) for text in OTHER_VALUES))

    assert {each['question']['value']: (each['outcome'], each.get('alike')) for each in found} == dict.fromkeys(
        OTHER_VALUES, ('no-such-value', ['Grade 3'])
    )


def test_a_value_that_differs_in_more_than_case_or_blanks_has_no_alike(client: TestClient) -> None:
    found = results(client, *(asked('101', text) for text in ('Grade 4', 'Grade-3', 'Grade 33', 'Grade', '')))

    assert [(each['outcome'], 'alike' in each) for each in found] == [('no-such-value', False)] * 5


def test_alike_names_each_look_alike_once_in_the_exports_order(client: TestClient) -> None:
    [result] = results(client, asked('102', 'LOW GRADE'))

    assert (result['outcome'], result.get('alike')) == ('no-such-value', ['low grade', 'Low Grade', 'LowGrade '])


def test_an_exact_hit_beside_look_alikes_is_found_alone(client: TestClient) -> None:
    [result] = results(client, asked('102', 'Low Grade'))

    assert result['outcome'] == 'found'
    assert plain(result['permissibleValues']) == [held('Low Grade', 12)]
    assert 'alike' not in result


def test_a_value_holding_a_tab_or_a_line_break_is_found_when_sent_exactly(client: TestClient) -> None:
    found = results(client, asked('101', 'tab\there'), asked('101', 'line\nbreak'))

    assert [(each['outcome'], plain(each.get('permissibleValues', []))) for each in found] == [
        ('found', [held('tab\there', 22)]),
        ('found', [held('line\nbreak', 23)]),
    ]


# --- the element's own domain ----------------------------------------------------------------------------------------


def test_a_value_is_looked_up_in_the_domain_of_exactly_that_element_and_version(client: TestClient) -> None:
    """Given values listed in another version's domain and in another element's, then neither is found."""
    found = results(
        client,
        asked('104', 'two', '2'),
        asked('104', 'two', '10'),
        asked('104', 'ten', '2'),
        asked('104', 'elsewhere', '2'),
    )

    assert [(each['outcome'], each['valueDomain'], 'alike' in each) for each in found] == [
        ('found', domain_of('104', 1, '2'), False),
        ('no-such-value', domain_of('104', 1, '10'), False),
        ('no-such-value', domain_of('104', 1, '2'), False),
        ('no-such-value', domain_of('104', 1, '2'), False),
    ]


def test_a_domain_that_lists_no_values_has_no_such_value_with_a_count_of_zero(client: TestClient) -> None:
    [result] = results(client, asked('107', 'Grade 3'))

    assert without_question(result) == {
        'outcome': 'no-such-value',
        'valueDomain': domain_of('107', 0, kind='NonEnumerated'),
    }


# --- concepts against a release --------------------------------------------------------------------------------------

CONCEPT_TEXTS: Final = [
    'active',
    'merged',
    'alone',
    'absent',
    'absent, merged',
    'status alone',
    'not references',
    'unequal',
    ' padded  value ',
]
CONCEPT_QUESTIONS: Final = [asked('108', text) for text in CONCEPT_TEXTS]


def test_every_concept_has_its_stage_and_a_retired_one_stays_beside_its_replacements(client: TestClient) -> None:
    """Given meanings with active, retired (with and without replacements) and absent codes, codes of other systems and
    a compound one, then each is served as the export names it: a retired one stays and has its replacements, and what
    is no NCIt reference has no `check`."""
    found = results(client, *CONCEPT_QUESTIONS)

    assert [each['outcome'] for each in found] == ['found'] * len(CONCEPT_TEXTS)
    assert [plain(each['permissibleValues']) for each in found] == [[each] for each in expected_checked()]


def test_the_answer_says_the_primary_concept_is_not_stated_and_keeps_the_exports_order(client: TestClient) -> None:
    """Given a meaning of five concepts whose display orders run against the list, then `primaryConcept.stated` is
    false with a note, the concepts stand as the export lists them and none holds a member that ranks it."""
    body = resolve(client, asked('108', 'not references'))

    assert body['primaryConcept']['stated'] is False
    assert body['primaryConcept']['note']
    concepts = body['results'][0]['permissibleValues'][0]['meaning']['concepts']
    assert [(each['code'], each['order']) for each in concepts] == [
        ('C1000093', '4'),
        ('C900002', '3'),
        ('C900001::22', '2'),
        ('C900002', '1'),
        ('Free text', '0'),
    ]
    assert all(set(each) <= {'system', 'code', 'role', 'order', 'limits', 'check'} for each in concepts)


ACTIVE_ALPHA: Final = {'name': 'Alpha', 'stage': 'active'}
AGAINST_CURRENT: Final[list[dict[str, Any]]] = [
    ACTIVE_ALPHA,
    {'name': 'Merged', 'stage': 'retired', 'replacements': MERGED_INTO},
]
AGAINST_OTHER: Final[list[dict[str, Any]]] = [
    {'name': 'Alpha', 'stage': 'retired', 'replacements': []},
    {'name': 'Merged', 'stage': 'active'},
]


def checks(found: list[dict[str, Any]]) -> list[dict[str, Any] | None]:
    """The `check` of each result's first concept."""
    return [each['permissibleValues'][0]['meaning']['concepts'][0].get('check') for each in found]


@pytest.mark.parametrize(
    ('query', 'version', 'expected'),
    [
        ('', FIXTURE_VERSION, AGAINST_CURRENT),
        ('terminology=ncit@current', FIXTURE_VERSION, AGAINST_CURRENT),
        (f'terminology=ncit@{SYNTHETIC_VERSION}', SYNTHETIC_VERSION, AGAINST_OTHER),
    ],
    ids=['unnamed', 'current', 'another by its version'],
)
def test_the_stages_and_replacements_are_those_of_the_release_named_in_checked_against(
    client: TestClient, query: str, version: str, expected: list[dict[str, Any]]
) -> None:
    body = resolve(client, *CONCEPT_QUESTIONS[:2], query=query)

    assert body['checkedAgainst']['version'] == version
    assert body['checkedAgainst']['license']['attribution'].endswith(
        f'; history from subset_cumulative_history_{version}.zip'
    )
    assert checks(body['results']) == expected


def test_a_release_built_without_its_history_file_names_no_replacements(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    del reader
    _ = load_current(database, built(tmp_path / 'release', history=False))
    load_export(database, tmp_path / 'export', *ROWS)

    with running_service() as running:
        found = results(running, *CONCEPT_QUESTIONS[:2])

    assert checks(found) == [ACTIVE_ALPHA, {'name': 'Merged', 'stage': 'retired'}]


def test_with_no_release_current_the_values_are_resolved_and_nothing_is_checked(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    del reader
    load_export(database, tmp_path / 'export', *ROWS)

    with running_service() as running:
        body = resolve(running, CONCEPT_QUESTIONS[1])

    assert body['notChecked'] == NOT_CHECKED
    assert 'checkedAgainst' not in body
    assert body['results'][0]['outcome'] == 'found'
    assert checks(body['results']) == [None]


# --- bounds and refusals ---------------------------------------------------------------------------------------------


def numbered(count: int) -> list[dict[str, Any]]:
    return [asked('101', f'no {number}') for number in range(count)]


def test_a_hundred_questions_are_answered_and_a_hundred_and_one_refused_naming_the_bound(client: TestClient) -> None:
    assert len(results(client, *numbered(MAX_ITEMS))) == MAX_ITEMS

    body = assert_problem(send(client, body_of(*numbered(MAX_ITEMS + 1))), '/problems/invalid-request')

    assert re.search(rf'\b{MAX_ITEMS}\b', body['detail']), body


def padded(size: int) -> bytes:
    """One valid question in a body of `size` bytes."""
    start = body_of(GRADE).removesuffix(b'}')
    return start + b' ' * (size - len(start) - 1) + b'}'


def test_a_body_of_the_limit_is_read_and_one_byte_more_is_too_large(client: TestClient) -> None:
    assert send(client, padded(MAX_BODY)).status_code == 200

    body = assert_problem(send(client, padded(MAX_BODY + 1)), '/problems/payload-too-large')

    assert str(MAX_BODY) in body['detail']


def test_texts_of_exactly_their_longest_length_are_taken(client: TestClient) -> None:
    [result] = results(client, asked('i' * 64, '\u00e9' * 1000, 'v' * 64))

    assert result['outcome'] == 'unknown-data-element'


def test_the_contract_states_the_longest_texts_that_are_taken() -> None:
    question = contract()['components']['schemas']['StoredValueQuestion']['properties']
    element = question['dataElement']['properties']

    stated = (element['id']['maxLength'], element['version']['maxLength'], question['value']['maxLength'])
    assert stated == (64, 64, 1000)


BAD: Final = asked('101', SENTINEL)
REFUSED: Final[dict[str, object]] = {
    'value too long': asked('101', SENTINEL + 'x' * (1001 - len(SENTINEL))),
    'id too long': asked(SENTINEL + 'x' * (65 - len(SENTINEL)), SENTINEL),
    'version too long': asked('101', SENTINEL, SENTINEL + 'x' * (65 - len(SENTINEL))),
    'repeats the first': asked('101', f'{SENTINEL} 0'),
    'value a number': BAD | {'value': 98765432},
    'value null': BAD | {'value': None},
    'value a list': BAD | {'value': [SENTINEL]},
    'id a number': BAD | {'dataElement': {'id': 98765432, 'version': '1'}},
    'version a number': BAD | {'dataElement': {'id': SENTINEL, 'version': 98765432}},
    'no value': {'dataElement': BAD['dataElement']},
    'no data element': {'value': SENTINEL},
    'no id': BAD | {'dataElement': {'version': SENTINEL}},
    'no version': BAD | {'dataElement': {'id': SENTINEL}},
    'another member': BAD | {'note': SENTINEL},
    'another member of the element': BAD | {'dataElement': {'id': '101', 'version': '1', 'note': SENTINEL}},
    'not an object': SENTINEL,
    'element not an object': BAD | {'dataElement': SENTINEL},
    'U+0000 in the value': asked('101', f'{SENTINEL}\x00'),
    'U+0000 in the id': asked(f'{SENTINEL}\x00', 'a'),
    'U+0000 in the version': asked('101', 'a', f'{SENTINEL}\x00'),
    'lone surrogate in the value': asked('101', f'{SENTINEL}\ud800'),
    'lone surrogate in the id': asked(f'{SENTINEL}\udfff', 'a'),
}


@pytest.mark.parametrize('refused', REFUSED.values(), ids=REFUSED.keys())
def test_a_question_that_cannot_be_taken_refuses_the_call_naming_its_position_and_no_text(
    client: TestClient, refused: object
) -> None:
    """Given 17 good questions and then one that cannot be taken, then 400 `invalid-request` naming position 17, with
    none of the request's texts in the answer."""
    good = [asked('101', f'{SENTINEL} {number}') for number in range(POSITION)]

    response = send(client, body_of(*good, refused))

    body = assert_problem(response, '/problems/invalid-request')
    assert re.search(rf'\b{POSITION}\b', body['detail']), body
    assert SENTINEL not in response.text
    assert '98765432' not in response.text


ONE: Final = json.dumps(GRADE)


@pytest.mark.parametrize(
    'content',
    [
        b'',
        b'{"questions": [',
        f'[{ONE}]'.encode(),
        b'{}',
        b'{"questions": []}',
        f'{{"questions": {ONE}}}'.encode(),
        f'{{"questions": [{ONE}], "{SENTINEL}": 1}}'.encode(),
        f'{{"questions": [{ONE}], "questions": [{ONE}]}}'.encode(),
    ],
    ids=['empty', 'cut off', 'a list', 'no questions member', 'no question', 'not a list', 'another member', 'twice'],
)
def test_a_body_of_another_form_is_an_invalid_request(client: TestClient, content: bytes) -> None:
    response = send(client, content)

    _ = assert_problem(response, '/problems/invalid-request')
    assert SENTINEL not in response.text


@pytest.mark.parametrize('content_type', [None, 'text/plain'], ids=['none', 'text'])
def test_a_body_not_said_to_be_json_is_an_unsupported_media_type(client: TestClient, content_type: str | None) -> None:
    _ = assert_problem(send(client, body_of(GRADE), content_type=content_type), '/problems/unsupported-media-type')


def test_the_published_limits_of_s5_are_those_it_holds(client: TestClient) -> None:
    limits = answered(client, '/platform/limits')['limits']

    assert [each for each in limits if each['operation'] == 'S5'] == [
        {'operation': 'S5', 'timeLimitSeconds': 2.0, 'maxItems': MAX_ITEMS, 'maxBodyBytes': MAX_BODY}
    ]


@pytest.mark.parametrize(
    ('query', 'problem'),
    [
        ('limit=1', '/problems/invalid-request'),
        ('terminology=cadsr@current', '/problems/invalid-request'),
        (UNKNOWN_RELEASE, '/problems/unknown-state'),
    ],
    ids=['an unknown parameter', 'a registry as terminology', 'an unknown release'],
)
def test_a_query_the_route_cannot_serve_is_refused(client: TestClient, query: str, problem: str) -> None:
    _ = assert_problem(send(client, body_of(GRADE), query), problem)


def test_with_no_current_export_the_state_is_unknown(database: Database, reader: Reader, tmp_path: Path) -> None:
    del reader
    load_releases(database, tmp_path)

    with running_service() as running:
        body = assert_problem(send(running, body_of(GRADE)), '/problems/unknown-state')

    assert 'state' not in body


NOT_A_QUESTION: Final = body_of(SENTINEL)


@pytest.mark.parametrize(
    ('content', 'content_type', 'query', 'problem', 'detail'),
    [
        (b' ' * (MAX_BODY + 1), 'text/plain', 'limit=1', '/problems/unsupported-media-type', ''),
        (b' ' * (MAX_BODY + 1), JSON, 'limit=1', '/problems/payload-too-large', ''),
        (NOT_A_QUESTION, JSON, 'limit=1', '/problems/invalid-request', r'\b0\b'),
        (NOT_A_QUESTION, JSON, UNKNOWN_RELEASE, '/problems/invalid-request', r'\b0\b'),
        (body_of(GRADE), JSON, f'{UNKNOWN_RELEASE}&limit=1', '/problems/invalid-request', ''),
    ],
    ids=[
        'media type before size',
        'size before the body',
        'body before the query',
        'body before the states',
        'query before the states',
    ],
)
def test_the_first_check_that_fails_answers(  # noqa: PLR0913, PLR0917 - the fixture and the case
    client: TestClient, content: bytes, content_type: str, query: str, problem: str, detail: str
) -> None:
    body = assert_problem(send(client, content, query, content_type), problem)

    assert re.search(detail, body['detail']), body


# --- headers and methods ---------------------------------------------------------------------------------------------


def test_an_answer_is_never_stored_or_tagged(client: TestClient) -> None:
    response = send(client, body_of(GRADE), **{'If-None-Match': '*'})

    assert response.status_code == 200, response.text
    assert response.headers['cache-control'] == 'no-store'
    assert 'etag' not in response.headers
    assert 'traceparent' in response.headers


def test_the_route_grants_no_cross_origin_access(client: TestClient) -> None:
    posted = send(client, body_of(GRADE), Origin=ORIGIN)
    preflight = client.options(ROUTE, headers={'Origin': ORIGIN, 'Access-Control-Request-Method': 'POST'})

    assert (posted.status_code, preflight.status_code) == (200, 405), posted.text
    for response in (posted, preflight):
        assert 'access-control-allow-origin' not in response.headers


def test_a_get_is_not_allowed(client: TestClient) -> None:
    response = client.get(ROUTE)

    _ = assert_problem(response, '/problems/method-not-allowed')
    assert response.headers['allow'] == 'POST'


# --- the store -------------------------------------------------------------------------------------------------------


def test_a_store_that_goes_away_is_unavailable(client: TestClient, database: Database, reader: Reader) -> None:
    _ = resolve(client, GRADE)
    administer(f'alter database "{database.name}" allow_connections false')
    try:
        administer(
            f"select pg_terminate_backend(pid, 5000) from pg_stat_activity where datname = '{database.name}'"  # noqa: S608
            + f" and usename = '{reader.user}'"
        )
        response = send(client, body_of(GRADE))
    finally:
        administer(f'alter database "{database.name}" allow_connections true')

    body = assert_problem(response, '/problems/store-unavailable')
    assert os.environ['PGHOST'] not in body['detail']


def test_a_call_past_its_time_limit_is_unavailable_with_its_state(
    client: TestClient, database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given the export's data elements held locked and S5's limit half a second, then 503 naming the export; once the
    lock is let go the call is answered."""
    state = database.run(lambda connection: store.resolve(connection, 'cadsr', OWN_EXPORT, kind='registry'))
    assert state is not None
    with locked_table(database, f'"{state.schema}".data_elements'), monkeypatch.context() as patch:
        for operation in service.TIME_LIMITS:
            patch.setitem(service.TIME_LIMITS, operation, BACKSTOP * 6)
        patch.setitem(service.TIME_LIMITS, 'S5', 0.5)
        response = send(client, body_of(GRADE))

    body = assert_problem(response, '/problems/store-unavailable')
    assert body['state'] == OWN_STATE
    _ = resolve(client, GRADE)
