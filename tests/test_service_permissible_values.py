# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of B4, the permissible values of a value domain of the current caDSR export with their concepts checked
against one NCIt release (#162): `GET`/`HEAD /registry/value-domains/{id}@{v}/permissible-values?terminology=&cursor=`,
through the service over the fixture export of 1 July 2026 and over small exports and synthetic NCIt releases of this
module's own.

Expected values are read from the fixture's XML by the mapping below, or are literals written by hand; none is computed
by the service's code. The rules all registry routes share are asserted as test_service_registry.py asserts them for
B2.
"""

import hashlib
import json
import os
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from urllib.parse import parse_qs
from urllib.parse import quote
from urllib.parse import urlsplit

from defusedxml import ElementTree
import pytest
import schemathesis

from oncospec import service
from oncospec import store
from tests.ncit_support import DEPRECATED
from tests.ncit_support import STATUS_LIST
from tests.ncit_support import build_document
from tests.ncit_support import declaration
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import write_history
from tests.service_support import BAD_CURSORS
from tests.service_support import CONTRACT
from tests.service_support import OUTSIDE_THE_CONTRACTS_FORM
from tests.service_support import REPLACEMENTS_ROUTE
from tests.service_support import administer
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import batch_path
from tests.service_support import contract
from tests.service_support import cursor_holding
from tests.service_support import cursor_of
from tests.service_support import encoded
from tests.service_support import load_fixture_state
from tests.service_support import load_registry_state
from tests.service_support import parts_of
from tests.service_support import rows_read
from tests.service_support import sql
from tests.service_support import trace_of
from tests.service_support import walk
from tests.service_support import with_query
from tests.store_support import CADSR_FIXTURE
from tests.store_support import FIXTURE_VERSION
from tests.store_support import REGISTRY_VERSION
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import load_current
from tests.test_build_cadsr import bare_row
from tests.test_build_cadsr import part
from tests.test_service_problems import BACKSTOP
from tests.test_service_problems import locked_table
from tests.test_service_registry import BAD_IDS
from tests.test_service_registry import BAD_VERSIONS
from tests.test_service_registry import STATE
from tests.test_service_registry import license_for
from tests.test_service_registry import load_export
from tests.test_service_registry import running_service

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from collections.abc import Sequence
    from pathlib import Path
    from xml.etree.ElementTree import Element

    from fastapi.testclient import TestClient
    import httpx2

    from tests.service_support import Reader
    from tests.store_support import Database

DOMAINS: Final = '/registry/value-domains'
CONTRACT_ROUTE: Final = f'{DOMAINS}/{{id}}@{{v}}/permissible-values'
OWN_EXPORT: Final = '2026-07-02'
"""The day of this module's own export."""
OWN_STATE: Final = {'registry': 'cadsr', 'version': OWN_EXPORT}
NOT_CHECKED: Final = 'no NCIt release is current'
PAGE: Final = 100


def values_path(domain: str, query: str = '') -> str:
    return f'{DOMAINS}/{domain}/permissible-values' + (f'?{query}' if query else '')


CHECKED: Final = values_path('700@1')
NCIT_LICENSE: Final = {
    'spdx': 'CC-BY-4.0',
    'url': 'https://creativecommons.org/licenses/by/4.0/',
    'attribution': f'NCI Thesaurus {FIXTURE_VERSION} (September 28, 2026), National Cancer Institute'
    + f'; history from subset_cumulative_history_{FIXTURE_VERSION}.zip',
    'statedBy': 'https://evs.nci.nih.gov/ftp1/NCI_Thesaurus/ThesaurusTermsofUse.htm',
}
LONG: Final = values_path('800@1')
"""250 values: three pages."""
FULL_PAGE: Final = values_path('801@1')
"""Exactly 100 values: one page."""
OTHER_LONG: Final = values_path('802@1')

# --- exports of this module's own ----------------------------------------------------------------------------------

NCIT: Final = 'NCI Thesaurus'


def value(number: int, text: str, listed: tuple[str, ...] = (), extra: str = '') -> str:
    """One permissible value of the export's XML; its value meaning is `number@1`. `listed` are its concept codes,
    their origins and their display orders, each as the export joins them."""
    tags = ('MEANINGCONCEPTS', 'MEANINGCONCEPTORIGIN', 'MEANINGCONCEPTDISPLAYORDER')
    lists = ''.join(f'<{tag}>{held}</{tag}>' for tag, held in zip(tags, listed, strict=False) if held)
    return (
        f'<PermissibleValues_ITEM><VALIDVALUE>{text}</VALIDVALUE><VALUEMEANING>meaning {number}</VALUEMEANING>{lists}'
        f'{extra}<VMPUBLICID>{number}</VMPUBLICID><VMVERSION>1</VMVERSION></PermissibleValues_ITEM>\n'
    )


def domain_row(public_id: str, values: Sequence[str]) -> str:
    """A data element whose value domain is `public_id@1`, holding `values`."""
    held = f'<PermissibleValues>\n{"".join(values)}</PermissibleValues>\n' if values else ''
    domain = part('VALUEDOMAIN', public_id, f'domain {public_id}', held)
    return bare_row(domain, public_id=f'9{public_id}')


# One concept each, in turn, so that every page holds active, retired (with and without replacements) and absent codes.
CYCLE: Final = ('C900001', 'C900002', 'C900003', 'C900009')


def long_domain(public_id: str, count: int) -> str:
    """`count` values, their texts in no sorted order, so that only the export's order gives them as they are."""
    base = int(public_id) * 10_000
    return domain_row(
        public_id, [value(base + n, long_text(n, count), (CYCLE[n % 4], NCIT, '0')) for n in range(count)]
    )


def long_text(number: int, count: int) -> str:
    return f'v{(number * 7) % count:04}'


CHECKED_VALUES: Final = [
    value(1, 'active', ('C900001', NCIT, '0')),
    value(2, 'merged', ('C900002', NCIT, '0')),
    value(3, 'alone', ('C900003', NCIT, '0')),
    value(4, 'absent', ('C900009', NCIT, '0')),
    value(5, 'absent, merged', ('C900010', NCIT, '0')),
    value(6, 'status alone', ('C900005', NCIT, '0')),
    value(
        7,
        'not references',
        (
            'C1000093, C900002, C900001::22, C900002, Free text',
            'NCI Thesaurus, CTCAE, NCI Thesaurus, , NCI Thesaurus',
            '4, 3, 2, 1, 0',
        ),
    ),
    value(8, 'unequal', ('C900002, C900003', NCIT)),
    value(9, ' padded  value ', extra='<PVBEGINDATE>2001-02-03</PVBEGINDATE><PVENDDATE>2002-03-04</PVENDDATE>'),
]


def spoken(code: str, system: str = NCIT, order: str | None = '0', **rest: object) -> dict[str, Any]:
    ordered = {} if order is None else {'order': order}
    return {'system': system, 'code': code, 'role': 'value meaning'} | ordered | rest


def meant(number: int, *concepts: dict[str, Any], **rest: object) -> dict[str, Any]:
    held = {'concepts': list(concepts)} if concepts else {}
    return {'id': str(number), 'version': '1', 'name': f'meaning {number}'} | held | rest


def replacement(code: str, name: str, date: str) -> dict[str, Any]:
    return {'code': code, 'name': name, 'active': True, 'action': 'merge', 'date': date}


MERGED_INTO: Final = [
    replacement('C900007', 'Gamma', '2020-11-30'),
    replacement('C900001', 'Alpha', '2015-01-01'),
]
HISTORY: Final = [
    'C900002|merge|30-Nov-20|C900007',
    'C900002|merge|01-Jan-15|C900001',  # dated before the row above it
    'C900003|retire|30-Nov-20|C900001',  # no merge: no replacement
    'C900010|merge|01-Feb-15|C900001',
]
ACTIVE: Final = {'status': 'active'}
ABSENT: Final = {'status': 'absent'}


def expected_checked(*, history: bool = True) -> list[dict[str, Any]]:
    """The values of `CHECKED` against the current release, with or without its history file."""

    def retired(replacements: list[dict[str, Any]]) -> dict[str, Any]:
        return {'status': 'retired'} | ({'replacements': replacements} if history else {})

    unequal: dict[str, object] = {'limits': ['no-origin']}
    meanings = [
        meant(1, spoken('C900001', check=ACTIVE)),
        meant(2, spoken('C900002', check=retired(MERGED_INTO))),
        meant(3, spoken('C900003', check=retired([]))),
        meant(4, spoken('C900009', check=ABSENT)),
        meant(5, spoken('C900010', check=ABSENT)),
        meant(6, spoken('C900005', check=ACTIVE)),
        meant(
            7,
            spoken('C1000093', order='4', check=ABSENT),
            spoken('C900002', 'CTCAE', '3'),
            spoken('C900001::22', order='2', limits=['compound']),
            spoken('C900002', 'unknown', '1', limits=['no-origin']),
            spoken('Free text', order='0'),
        ),
        meant(
            8,
            spoken('C900002', 'unknown', None, **unequal),
            spoken('C900003', 'unknown', None, **unequal),
            limits=['unequal-lists'],
            origins=NCIT,
        ),
        meant(9),
    ]
    texts = ['active', 'merged', 'alone', 'absent', 'absent, merged', 'status alone', 'not references', 'unequal']
    values = [{'value': text, 'meaning': meaning} for text, meaning in zip(texts, meanings[:8], strict=True)]
    return [
        *values,
        {'value': ' padded  value ', 'beginDate': '2001-02-03', 'endDate': '2002-03-04', 'meaning': meanings[8]},
    ]


# --- synthetic releases ---------------------------------------------------------------------------------------------


def release(version: str, retired: tuple[str, ...], filler: int = 0) -> str:
    """A release holding Alpha, Merged, Alone, Status and Gamma, those in `retired` deprecated, and `filler` more
    concepts no value domain names."""
    declarations = (
        declaration('owl:AnnotationProperty', 'P108', 'Preferred_Name')
        + declaration('owl:AnnotationProperty', 'P310', 'Concept_Status')
        + STATUS_LIST
    )
    names = {'C900001': 'Alpha', 'C900002': 'Merged', 'C900003': 'Alone', 'C900005': 'Status', 'C900007': 'Gamma'}
    names |= {f'C{800_000 + number}': f'Filler {number}' for number in range(filler)}
    status = '<P310>Retired_Concept</P310>'
    concepts = ''.join(
        klass(
            code,
            f'<P108>{name}</P108>',
            status if code == 'C900005' else '',
            DEPRECATED if code in retired else '',
        )
        for code, name in names.items()
    )
    return document(declarations + concepts, version=version)


RETIRED: Final = ('C900002', 'C900003')
OTHER_RETIRED: Final = ('C900001',)


def built(
    directory: Path,
    version: str = FIXTURE_VERSION,
    retired: tuple[str, ...] = RETIRED,
    *,
    history: bool = True,
    filler: int = 0,
) -> Path:
    directory.mkdir()
    lines = [*HISTORY, *(f'C{800_000 + number}|merge|01-Jan-20|C900001' for number in range(filler))]
    file = write_history(directory, *lines, version=version) if history else None
    return build_document(directory, release(version, retired, filler), history=file)


ROWS: Final = (
    domain_row('700', CHECKED_VALUES),
    long_domain('800', 250),
    long_domain('801', PAGE),
    long_domain('802', 150),
)


def load_releases(database: Database, directory: Path) -> None:
    """26.09d, current, and `SYNTHETIC_VERSION`, in which Alpha is retired and Merged and Alone are not."""
    other = built(directory / 'other', SYNTHETIC_VERSION, OTHER_RETIRED)
    _ = load_current(database, built(directory / 'release'), other)


def activate(database: Database, version: str) -> None:
    database.run(lambda connection: store.activate(connection, 'ncit', version))


@pytest.fixture
def checked(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over this module's export, current, and its two releases."""
    del reader
    load_releases(database, tmp_path)
    load_export(database, tmp_path / 'export', *ROWS)
    with running_service() as running:
        yield running


@pytest.fixture
def unchecked(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over this module's export with no NCIt release loaded."""
    del reader
    load_export(database, tmp_path / 'export', *ROWS)
    with running_service() as running:
        yield running


def plain(values: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`values` with an empty `limits` list left out: the requirement does not say which of the two a route writes."""
    for each in values:
        meaning = each['meaning']
        for held in (meaning, *meaning.get('concepts', [])):
            if held.get('limits') == []:
                del held['limits']
    return values


def statuses(body: dict[str, Any]) -> list[str | None]:
    """The status of each value's first concept."""
    return [each['meaning']['concepts'][0].get('check', {}).get('status') for each in body['values'][:4]]


# --- the fixture export ---------------------------------------------------------------------------------------------


def text_of(element: Element, tag: str) -> str | None:
    """The element's text as written; None where it holds nothing."""
    text = element.findtext(tag)
    return text if text and text.strip() else None


def present(**fields: object) -> dict[str, Any]:
    return {name: held for name, held in fields.items() if held}


def expected_concepts(item: Element) -> tuple[list[dict[str, Any]], bool]:
    """The concepts of a permissible value's meaning by D4: its three comma-joined lists, origin and display order
    paired by place only where that list has the codes' length; and whether a list's length differs."""
    codes, origins, orders = (
        [token.strip() for token in held.split(',')] if (held := text_of(item, tag)) else []
        for tag in ('MEANINGCONCEPTS', 'MEANINGCONCEPTORIGIN', 'MEANINGCONCEPTDISPLAYORDER')
    )
    concepts: list[dict[str, Any]] = []
    for place, code in enumerate(codes):
        origin = origins[place] if len(origins) == len(codes) else ''
        order = orders[place] if len(orders) == len(codes) else ''
        limits = [name for name, holds in (('no-origin', not origin), ('compound', ':' in code)) if holds]
        concepts.append(
            {'system': origin or 'unknown', 'code': code, 'role': 'value meaning'} | present(order=order, limits=limits)
        )
    return concepts, bool(codes) and any(len(held) != len(codes) for held in (origins, orders))


def expected_value(item: Element) -> dict[str, Any]:
    concepts, unequal = expected_concepts(item)
    meaning = present(
        id=text_of(item, 'VMPUBLICID'),
        version=text_of(item, 'VMVERSION'),
        name=text_of(item, 'VALUEMEANING'),
        description=text_of(item, 'MEANINGDESCRIPTION'),
        limits=['unequal-lists'] if unequal else [],
        origins=text_of(item, 'MEANINGCONCEPTORIGIN') if unequal else None,
        concepts=concepts,
    )
    held = present(
        value=text_of(item, 'VALIDVALUE'),
        beginDate=text_of(item, 'PVBEGINDATE'),
        endDate=text_of(item, 'PVENDDATE'),
    )
    return held | {'meaning': meaning}


def fixture_domains() -> dict[str, tuple[str, list[dict[str, Any]]]]:
    """Every value domain of the committed fixture by `id@version`: its long name and its values."""
    found: dict[str, tuple[str, list[dict[str, Any]]]] = {}
    for path in CADSR_FIXTURE.glob('*.xml'):
        for row in ElementTree.fromstring(path.read_bytes()):
            domain = row.find('VALUEDOMAIN')
            assert domain is not None
            items = domain.findall('PermissibleValues/PermissibleValues_ITEM')
            key = f'{domain.findtext("PublicId")}@{domain.findtext("Version")}'
            found[key] = (domain.findtext('LongName') or '', [expected_value(item) for item in items])
    return found


def fixture_answer(domain: str, long_name: str, values: list[dict[str, Any]]) -> dict[str, Any]:
    public_id, version = domain.split('@')
    return {
        'state': STATE,
        'license': license_for(REGISTRY_VERSION),
        'valueDomain': {'id': public_id, 'version': version, 'longName': long_name},
        'notChecked': NOT_CHECKED,
        'total': len(values),
        'values': values,
        'next': None,
        'nextCursor': None,
    }


@pytest.fixture
def registry(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the fixture export; no terminology is loaded."""
    del reader
    _ = load_registry_state(database, tmp_path)
    with running_service() as running:
        yield running


def test_every_value_domain_of_the_fixture_is_answered_with_its_values_as_the_export_writes_them(
    registry: TestClient,
) -> None:
    """Given the fixture export and no NCIt release, when the values of each value domain are read, then the values in
    the export's order with their meanings and concepts, nothing null or empty, no `checkedAgainst` and no `check`; a
    domain without a list has `total` 0 and no values."""
    expected = {ref: fixture_answer(ref, name, values) for ref, (name, values) in fixture_domains().items()}
    assert any(not body['values'] for body in expected.values())

    got = {ref: answered(registry, values_path(ref)) for ref in expected}

    assert {ref: body | {'values': plain(body['values'])} for ref, body in got.items()} == expected


def test_a_code_in_umls_cui_form_labelled_nci_thesaurus_is_told_absent_beside_its_label(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given the fixture export and the fixture release, which holds none of the three codes, when the MedDRA value
    domain is read, then C1000093, a UMLS CUI the export labels NCI Thesaurus, is served with that label and told
    absent, as its neighbours are."""
    del reader
    _ = load_fixture_state(database, tmp_path)
    _ = load_registry_state(database, tmp_path)

    with running_service() as client:
        held = answered(client, values_path('3292828@1'))['values'][29]

    assert (held['value'], held['beginDate']) == ('10065853', '2014-05-29')
    assert (held['meaning']['id'], held['meaning']['name']) == (
        '4339094',
        'Nongerminomatous germ cell tumor of the CNS',
    )
    concepts = held['meaning']['concepts']
    assert [(each['system'], each['code'], each['order'], each['check']['status']) for each in concepts] == [
        (NCIT, 'C3708', '0', 'absent'),
        (NCIT, 'C1000093', '1', 'absent'),
        (NCIT, 'C9293', '2', 'absent'),
    ]


# --- the checked answer ---------------------------------------------------------------------------------------------


def test_a_checked_answer_states_the_release_each_reference_and_the_replacements_of_a_retired_one(
    checked: TestClient,
) -> None:
    """Given a domain whose codes are active, retired with and without replacements, and absent, then `checkedAgainst`
    names the current release with the note, each NCIt reference has its status, a retired one its replacements in the
    history file's order, and what is no NCIt reference has no `check`."""
    body = answered(checked, CHECKED)

    note = body['checkedAgainst'].pop('note')
    assert all(word in note for word in ('active', 'definition', 'split'))
    body['values'] = plain(body['values'])
    assert body == {
        'state': OWN_STATE,
        'license': license_for(OWN_EXPORT),
        'valueDomain': {'id': '700', 'version': '1', 'longName': 'domain 700'},
        'checkedAgainst': {
            'terminology': 'ncit',
            'version': FIXTURE_VERSION,
            'date': 'September 28, 2026',
            'license': NCIT_LICENSE,
        },
        'total': 9,
        'values': expected_checked(),
        'next': None,
        'nextCursor': None,
    }


def test_the_replacements_are_what_the_replacements_route_answers(checked: TestClient) -> None:
    body = answered(checked, CHECKED)
    route = checked.post(batch_path(FIXTURE_VERSION, route=REPLACEMENTS_ROUTE), json={'codes': ['C900002', 'C900003']})

    assert route.status_code == 200, route.text
    served = [each['meaning']['concepts'][0]['check']['replacements'] for each in body['values'][1:3]]
    assert served == [result['replacements'] for result in route.json()['results']]


def test_a_release_built_without_its_history_file_has_statuses_and_no_replacements(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    del reader
    _ = load_current(database, built(tmp_path / 'release', history=False))
    load_export(database, tmp_path / 'export', ROWS[0])

    with running_service() as client:
        body = answered(client, CHECKED)

    assert plain(body['values']) == expected_checked(history=False)


# --- which NCIt release ---------------------------------------------------------------------------------------------

AGAINST_CURRENT: Final = ['active', 'retired', 'retired', 'absent']
AGAINST_OTHER: Final = ['retired', 'active', 'active', 'absent']


@pytest.mark.parametrize(
    ('query', 'version', 'found', 'located'),
    [
        ('', FIXTURE_VERSION, AGAINST_CURRENT, True),
        ('terminology=ncit@current', FIXTURE_VERSION, AGAINST_CURRENT, True),
        (f'terminology=ncit@{FIXTURE_VERSION}', FIXTURE_VERSION, AGAINST_CURRENT, False),
        (f'terminology=ncit@{SYNTHETIC_VERSION}', SYNTHETIC_VERSION, AGAINST_OTHER, False),
    ],
    ids=['unnamed', 'current', 'the current one by its version', 'another by its version'],
)
def test_the_release_is_the_one_named_else_the_current_one_and_a_content_location_names_what_was_not(
    checked: TestClient, query: str, version: str, found: list[str], located: bool
) -> None:
    """Given two releases, when the values are read, then they are checked against the release named, else the current
    one; where it was not named by its version, `Content-Location` is the same path naming it; else there is none."""
    response = checked.get(with_query(CHECKED, query) if query else CHECKED)

    assert response.status_code == 200, response.text
    assert response.json()['checkedAgainst']['version'] == version
    assert statuses(response.json()) == found
    assert 'notChecked' not in response.json()
    assert location(response) == ((CHECKED, {'terminology': [f'ncit@{version}']}) if located else None)


def location(response: httpx2.Response) -> tuple[str, dict[str, list[str]]] | None:
    """The `Content-Location`'s path and query parameters; None without the header."""
    named = response.headers.get('content-location')
    if named is None:
        return None
    split = urlsplit(named)
    return split.path, parse_qs(split.query)


def test_the_content_location_of_a_page_read_by_cursor_keeps_the_cursor(checked: TestClient) -> None:
    cursor = cursor_of(checked, LONG)

    response = checked.get(f'{LONG}?cursor={cursor}')

    assert response.status_code == 200, response.text
    assert location(response) == (LONG, {'cursor': [cursor], 'terminology': [f'ncit@{FIXTURE_VERSION}']})


@pytest.mark.parametrize(
    'query',
    [
        'terminology=',
        'terminology=ncit',
        'terminology=ncit@',
        f'terminology=@{FIXTURE_VERSION}',
        f'terminology={FIXTURE_VERSION}',
        f'terminology=NCIT@{FIXTURE_VERSION}',
        f'terminology=ncit@{FIXTURE_VERSION}@x',
        f'terminology=ncit@{FIXTURE_VERSION}&terminology=ncit@{FIXTURE_VERSION}',
        f'terminology=cadsr@{REGISTRY_VERSION}',
        'terminology=cadsr@current',
        'color=blue',
        'view=full',
        'color=',
        '=',
        '&',
    ],
)
def test_a_query_outside_the_two_parameters_and_their_forms_is_an_invalid_request(
    checked: TestClient, query: str
) -> None:
    _ = assert_problem(checked.get(f'{CHECKED}?{query}'), '/problems/invalid-request')


def test_a_release_that_is_not_loaded_is_an_unknown_state(checked: TestClient) -> None:
    body = assert_problem(checked.get(f'{CHECKED}?terminology=ncit@99.99z'), '/problems/unknown-state')

    assert 'ncit@99.99z' in body['detail']


def test_with_no_release_current_the_values_are_not_checked_unless_one_is_named(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a release loaded and never activated, then an unnamed read is answered with `notChecked`, no
    `checkedAgainst`, no `check` and no `Content-Location`; the release named is checked against; `current` is an
    unknown state."""
    del reader
    state = built(tmp_path / 'release')
    database.run(lambda connection: store.load(connection, state))
    load_export(database, tmp_path / 'export', ROWS[0])

    with running_service() as client:
        unnamed = client.get(CHECKED)
        named = answered(client, f'{CHECKED}?terminology=ncit@{FIXTURE_VERSION}')
        _ = assert_problem(client.get(f'{CHECKED}?terminology=ncit@current'), '/problems/unknown-state')

    assert unnamed.status_code == 200, unnamed.text
    body = unnamed.json()
    assert body['notChecked'] == NOT_CHECKED
    assert 'checkedAgainst' not in body
    assert all('check' not in concept for each in body['values'] for concept in each['meaning'].get('concepts', []))
    assert 'content-location' not in unnamed.headers
    assert plain(named['values']) == expected_checked()


# --- pages -----------------------------------------------------------------------------------------------------------

LONG_TEXTS: Final = [long_text(number, 250) for number in range(250)]


def test_next_walks_the_domain_in_pages_of_a_hundred_in_the_exports_order(checked: TestClient) -> None:
    found = walk(checked, LONG, 'values', 250)

    assert [each['value'] for each in found] == LONG_TEXTS


def test_next_cursor_walks_the_same_pages_and_the_last_names_none(checked: TestClient) -> None:
    pages = [answered(checked, LONG)]
    while (cursor := pages[-1]['nextCursor']) is not None:
        assert len(pages) < 3
        pages.append(answered(checked, f'{LONG}?cursor={cursor}'))

    assert [len(page['values']) for page in pages] == [PAGE, PAGE, 50]
    assert [page['total'] for page in pages] == [250] * 3
    assert [page['next'] is None for page in pages] == [False, False, True]
    assert [each['value'] for page in pages for each in page['values']] == LONG_TEXTS


def test_a_domain_of_exactly_a_page_names_no_next_one(checked: TestClient) -> None:
    body = answered(checked, FULL_PAGE)

    assert (body['total'], len(body['values']), body['next'], body['nextCursor']) == (PAGE, PAGE, None, None)


@pytest.mark.parametrize('followed', ['next', 'nextCursor'])
def test_a_walk_begun_without_a_release_stays_on_its_release_after_another_is_activated(
    checked: TestClient, database: Database, followed: str
) -> None:
    first = answered(checked, LONG)
    following = first['next'] if followed == 'next' else f'{LONG}?cursor={first["nextCursor"]}'

    activate(database, SYNTHETIC_VERSION)
    second = answered(checked, following)

    assert second['checkedAgainst']['version'] == FIXTURE_VERSION
    assert statuses(second) == AGAINST_CURRENT
    assert answered(checked, LONG)['checkedAgainst']['version'] == SYNTHETIC_VERSION


def test_a_walk_begun_with_no_release_current_stays_unchecked_after_one_is_activated(
    unchecked: TestClient, database: Database, tmp_path: Path
) -> None:
    """Given a walk begun with no release, when one is then loaded and activated, the walk stays unchecked, and naming
    that release on its cursor is refused."""
    cursor = cursor_of(unchecked, LONG)
    _ = load_current(database, built(tmp_path / 'release'))

    second = answered(unchecked, f'{LONG}?cursor={cursor}')

    assert second['notChecked'] == 'no NCIt release was current when this walk began'
    assert 'checkedAgainst' not in second
    assert 'check' not in second['values'][0]['meaning']['concepts'][0]
    named = f'{LONG}?terminology=ncit@{FIXTURE_VERSION}&cursor={cursor}'
    refused_cursor(unchecked, named)


# --- cursors ---------------------------------------------------------------------------------------------------------


def refused_cursor(client: TestClient, url: str) -> None:
    body = assert_problem(client.get(url), '/problems/invalid-request')
    assert 'cursor' in body['detail']


def test_a_cursor_is_followed_with_its_own_release_and_refused_with_another(
    checked: TestClient, database: Database
) -> None:
    """Given the cursor of a walk on 26.09d, then it is followed with that release named, and refused with another; so
    is `current` once it names another."""
    cursor = cursor_of(checked, LONG)
    on_current = f'{LONG}?terminology=ncit@current&cursor={cursor}'

    assert answered(checked, f'{LONG}?terminology=ncit@{FIXTURE_VERSION}&cursor={cursor}')['values']
    assert answered(checked, on_current)['values']
    refused_cursor(checked, f'{LONG}?terminology=ncit@{SYNTHETIC_VERSION}&cursor={cursor}')
    activate(database, SYNTHETIC_VERSION)
    refused_cursor(checked, on_current)


def test_a_cursor_of_another_value_domain_is_refused(checked: TestClient) -> None:
    cursor = cursor_of(checked, OTHER_LONG)

    refused_cursor(checked, f'{LONG}?cursor={cursor}')

    assert answered(checked, f'{OTHER_LONG}?cursor={cursor}')['values']


def test_a_cursor_of_an_export_that_is_no_longer_current_is_refused(
    checked: TestClient, database: Database, tmp_path: Path
) -> None:
    cursor = cursor_of(checked, LONG)

    load_export(database, tmp_path / 'later', *ROWS, day='2026-07-03')

    refused_cursor(checked, f'{LONG}?cursor={cursor}')


REWRITTEN: Final[dict[str, Callable[[str], str]]] = {
    **OUTSIDE_THE_CONTRACTS_FORM,
    'spaces between the parts': lambda cursor: encoded(json.dumps(parts_of(cursor))),
    'a part more': lambda cursor: cursor_holding([*parts_of(cursor), 0]),
    'a part fewer': lambda cursor: cursor_holding(parts_of(cursor)[:-1]),
}


@pytest.mark.parametrize('forged', BAD_CURSORS.values(), ids=BAD_CURSORS.keys())
def test_a_cursor_the_service_could_not_have_issued_is_refused(checked: TestClient, forged: str) -> None:
    refused_cursor(checked, f'{LONG}?cursor={forged}')


@pytest.mark.parametrize('rewrite', REWRITTEN.values(), ids=REWRITTEN.keys())
def test_an_issued_cursor_altered_is_refused(checked: TestClient, rewrite: Callable[[str], str]) -> None:
    cursor = cursor_of(checked, LONG)

    refused_cursor(checked, f'{LONG}?cursor={quote(rewrite(cursor), safe="%")}')

    assert answered(checked, f'{LONG}?cursor={cursor}')['values']


@pytest.mark.parametrize('position', [2**63, -(2**63) - 1, 10**40, 0, -1, True, 1.0, '1', None])
def test_a_cursor_with_a_position_no_value_can_have_is_refused(checked: TestClient, position: object) -> None:
    """Given the cursor of a walk rewritten to the export's first domain, which holds position 1, then with 1 it is
    followed, and with a position no value can have, `true` among them, it is refused."""
    held = parts_of(cursor_of(checked, LONG))
    assert held[2] == '800@1'
    held[2] = '700@1'

    assert answered(checked, f'{CHECKED}?cursor={cursor_holding([*held[:-1], 1])}')['values']
    refused_cursor(checked, f'{CHECKED}?cursor={cursor_holding([*held[:-1], position])}')


def test_a_cursor_one_past_the_end_is_refused(checked: TestClient) -> None:
    """Given the cursors of the first and the second page, which differ in where they stand alone, when that place is
    set past the last value, then 400. It takes the cursor to be a list of parts in base64, as the other lists'."""
    first = cursor_of(checked, LONG)
    second = answered(checked, f'{LONG}?cursor={first}')['nextCursor']
    held, after = parts_of(first), parts_of(second)
    moved = [place for place, (one, other) in enumerate(zip(held, after, strict=True)) if one != other]
    assert len(moved) == 1, f'the two cursors differ in {len(moved)} parts'
    one, other = held[moved[0]], after[moved[0]]
    assert isinstance(one, int) and isinstance(other, int), 'the place is no number: rewrite this test'
    held[moved[0]] = one + 3 * (other - one)

    refused_cursor(checked, f'{LONG}?cursor={cursor_holding(held)}')


def test_a_cursor_at_the_domains_last_value_is_refused(checked: TestClient) -> None:
    """Given a cursor that names the last value of the domain, which no page's cursor does as nothing follows it, then
    it is refused, and the one before it is followed to that last value alone."""
    held, total = parts_of(cursor_of(checked, LONG)), answered(checked, LONG)['total']
    assert isinstance(held[-1], int)
    last = held[-1] + total - 100

    before = answered(checked, f'{LONG}?cursor={cursor_holding([*held[:-1], last - 1])}')
    assert (len(before['values']), before['next']) == (1, None)
    refused_cursor(checked, f'{LONG}?cursor={cursor_holding([*held[:-1], last])}')


def test_a_cursor_at_a_value_of_a_domain_before_this_one_is_refused(checked: TestClient) -> None:
    """Given a cursor of this domain at the export's first value, which another domain holds, then it is refused though
    all of this domain's values follow it."""
    held = parts_of(cursor_of(checked, LONG))

    refused_cursor(checked, f'{LONG}?cursor={cursor_holding([*held[:-1], 1])}')


def test_a_cursor_of_another_list_with_the_same_parts_is_refused(checked: TestClient) -> None:
    held = parts_of(cursor_of(checked, LONG))

    refused_cursor(checked, f'{LONG}?cursor={cursor_holding(["used-by", *held[1:]])}')


# --- cost (D26) ------------------------------------------------------------------------------------------------------


def read_for_two_pages(client: TestClient, monkeypatch: pytest.MonkeyPatch, url: str) -> tuple[int, int]:
    """The rows handed back for the first page of `url` and for its second."""
    with monkeypatch.context() as patch:
        handed = rows_read(patch)
        first = answered(client, url)
        first_rows = sum(handed)
        handed.clear()
        second = answered(client, with_query(url, f'cursor={first["nextCursor"]}'))
        second_rows = sum(handed)
    assert (len(first['values']), len(second['values'])) == (PAGE, PAGE)
    return first_rows, second_rows


def test_the_rows_read_for_a_page_grow_neither_with_the_domain_nor_with_the_release(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given domains of N and 4N values and releases holding N and 4N concepts and history rows no page names, when a
    first and a second page are read, then each reads the same number of rows."""
    del reader
    small = built(tmp_path / 'small', filler=250)
    large = built(tmp_path / 'large', SYNTHETIC_VERSION, filler=1000)
    _ = load_current(database, small, large)
    load_export(database, tmp_path / 'export', long_domain('900', 250), long_domain('901', 1000))

    with running_service() as client:
        found = {
            (domain, version): read_for_two_pages(
                client, monkeypatch, values_path(domain, f'terminology=ncit@{version}')
            )
            for domain in ('900@1', '901@1')
            for version in (FIXTURE_VERSION, SYNTHETIC_VERSION)
        }

    assert len(set(found.values())) == 1, found


# --- the rules of every registry route (D37) -------------------------------------------------------------------------


@pytest.mark.parametrize(
    'domain',
    [*(f'{public_id}@1' for public_id in BAD_IDS), *(f'700@{version}' for version in BAD_VERSIONS)],
)
def test_an_address_outside_the_forms_is_an_invalid_request(unchecked: TestClient, domain: str) -> None:
    _ = assert_problem(unchecked.get(values_path(domain)), '/problems/invalid-request')


@pytest.mark.parametrize('domain', ['700@2', '700@1.0', '9700@1', '9999999999@1'])
def test_a_value_domain_the_export_lacks_is_an_unknown_registry_item(unchecked: TestClient, domain: str) -> None:
    body = assert_problem(unchecked.get(values_path(domain)), '/problems/unknown-registry-item')

    assert body['state'] == OWN_STATE
    for named in ('value domain', domain, OWN_EXPORT):
        assert named in body['detail']


@pytest.mark.parametrize('loaded_as', ['nothing', 'an export never activated'])
def test_without_a_current_export_the_route_is_an_unknown_state(
    database: Database, reader: Reader, tmp_path: Path, loaded_as: str
) -> None:
    del reader
    if loaded_as != 'nothing':
        load_export(database, tmp_path / 'export', ROWS[0], activate=False)

    with running_service() as client:
        body = assert_problem(client.get(CHECKED), '/problems/unknown-state')

    assert 'state' not in body


@pytest.mark.parametrize(('kind', 'layout'), [('registry', 2), ('registry', 4), ('terminology', 3)])
def test_a_state_in_another_table_layout_is_not_implemented(
    checked: TestClient, database: Database, kind: str, layout: int
) -> None:
    sql(database, f"update oncospec.states set layout = {layout} where kind = '{kind}'")  # noqa: S608

    _ = assert_problem(checked.get(CHECKED), '/problems/unreadable-layout')


def test_a_store_that_goes_away_is_unavailable(checked: TestClient, database: Database, reader: Reader) -> None:
    _ = answered(checked, CHECKED)
    administer(f'alter database "{database.name}" allow_connections false')
    try:
        administer(
            f"select pg_terminate_backend(pid, 5000) from pg_stat_activity where datname = '{database.name}'"  # noqa: S608
            + f" and usename = '{reader.user}'"
        )
        response = checked.get(CHECKED)
    finally:
        administer(f'alter database "{database.name}" allow_connections true')

    body = assert_problem(response, '/problems/store-unavailable')
    assert os.environ['PGHOST'] not in body['detail']


def test_a_read_past_the_limit_of_b4_is_unavailable_with_its_state(
    unchecked: TestClient, database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given the permissible values held locked, B4's limit half a second and every other far past the lock's end, then
    503 naming the current export; once the lock is let go the read is answered."""
    state = database.run(lambda connection: store.resolve(connection, 'cadsr', OWN_EXPORT, kind='registry'))
    assert state is not None
    with locked_table(database, f'"{state.schema}".permissible_values'), monkeypatch.context() as patch:
        for operation in service.TIME_LIMITS:
            patch.setitem(service.TIME_LIMITS, operation, BACKSTOP * 6)
        patch.setitem(service.TIME_LIMITS, 'B4', 0.5)
        response = unchecked.get(CHECKED)

    body = assert_problem(response, '/problems/store-unavailable')
    assert body['state'] == OWN_STATE
    _ = answered(unchecked, CHECKED)


def test_the_limits_list_two_seconds_for_b4(unchecked: TestClient) -> None:
    limits = answered(unchecked, '/platform/limits')['limits']

    assert [each for each in limits if each['operation'] == 'B4'] == [{'operation': 'B4', 'timeLimitSeconds': 2.0}]


@pytest.mark.parametrize('query', ['', f'terminology=ncit@{FIXTURE_VERSION}'], ids=['unnamed', 'named'])
def test_a_read_is_tagged_cached_a_minute_and_answers_head_and_its_tag(checked: TestClient, query: str) -> None:
    """Given a read, its release named or not, then it is cached 60 seconds, tagged with the hash of its body and
    traced; HEAD and a read with the tag answer with the same headers, the tag with 304 and no body."""
    path = f'{CHECKED}?{query}' if query else CHECKED

    answer = checked.get(path)

    assert answer.status_code == 200, answer.text
    assert answer.headers['cache-control'] == 'public, max-age=60, must-revalidate'
    assert answer.headers['etag'] == f'"{hashlib.sha256(answer.content).hexdigest()}"'
    _ = trace_of(answer)
    condition = {'If-None-Match': answer.headers['etag']}
    head = checked.head(path)
    not_modified = [checked.get(path, headers=condition), checked.head(path, headers=condition)]
    assert [head.status_code, *(response.status_code for response in not_modified)] == [200, 304, 304]
    assert not_modified[0].content == b''
    for response in (head, *not_modified):
        for name in ('etag', 'cache-control'):
            assert response.headers[name] == answer.headers[name]
        assert response.headers.get('content-location') == answer.headers.get('content-location')


@pytest.mark.parametrize('changed', ['another NCIt release', 'another export'])
def test_the_old_tag_gets_the_answer_in_full_once_what_is_current_changes(
    checked: TestClient, database: Database, tmp_path: Path, changed: str
) -> None:
    tag = checked.get(CHECKED).headers.get('etag', '"none"')

    if changed == 'another NCIt release':
        activate(database, SYNTHETIC_VERSION)
    else:
        load_export(database, tmp_path / 'later', *ROWS, day='2026-07-03')
    after = [checked.request(method, CHECKED, headers={'If-None-Match': tag}) for method in ('GET', 'HEAD')]

    assert [response.status_code for response in after] == [200, 200]
    assert after[0].headers['etag'] != tag


@pytest.mark.parametrize(
    ('path', 'status'), [(CHECKED, 200), (values_path('9700@1'), 404), (values_path('abc@1'), 400)]
)
def test_no_answer_of_the_route_grants_cross_origin_access(unchecked: TestClient, path: str, status: int) -> None:
    response = unchecked.get(path, headers={'Origin': 'https://example.org'})

    assert response.status_code == status, response.text
    if status != 200:
        assert response.json()['type'] != '/problems/unknown-route'
    assert [name for name in response.headers if name.startswith('access-control-')] == []


@pytest.mark.parametrize('method', ['OPTIONS', 'POST', 'PUT', 'DELETE'])
def test_a_method_other_than_get_and_head_is_not_allowed_and_no_preflight_is_granted(
    unchecked: TestClient, method: str
) -> None:
    preflight = {'Origin': 'https://example.org', 'Access-Control-Request-Method': 'GET'}

    response = unchecked.request(method, CHECKED, headers=preflight)

    _ = assert_problem(response, '/problems/method-not-allowed')
    assert {'GET', 'HEAD'} <= {name.strip() for name in response.headers['allow'].split(',')}
    assert [name for name in response.headers if name.startswith('access-control-')] == []


# --- the contract ----------------------------------------------------------------------------------------------------


def test_the_contract_names_the_operations_of_b4_with_a_key_that_is_switched_off() -> None:
    document_ = contract()
    assert CONTRACT_ROUTE in document_['paths'], f'the contract has no path {CONTRACT_ROUTE}'

    for method, operation_id in {'get': 'listPermissibleValues', 'head': 'headPermissibleValues'}.items():
        operation = document_['paths'][CONTRACT_ROUTE][method]
        assert (operation['operationId'], operation['x-operation']) == (operation_id, 'B4')
        assert operation['security'] == [{}, {'registryKey': []}]


@pytest.mark.parametrize('served', ['checked', 'unchecked'])
def test_an_answer_is_one_the_contract_allows(request: pytest.FixtureRequest, served: str) -> None:
    """Given a checked answer with replacements and pages, and one not checked, then each conforms to the contract's
    schema of the route."""
    client: TestClient = request.getfixturevalue(served)
    responses = [client.get(CHECKED), client.get(LONG)]
    assert [response.status_code for response in responses] == [200, 200], responses[0].text
    schema = schemathesis.openapi.from_path(CONTRACT)  # pyright: ignore[reportUnknownMemberType]

    for response in responses:
        _ = schema[CONTRACT_ROUTE]['GET'].validate_response(response)  # pyright: ignore[reportUnknownMemberType]
