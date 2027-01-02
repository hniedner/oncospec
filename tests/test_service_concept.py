# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of `GET /terminology/{t}@{v}/concepts/{code}` (A2), through the service over the loaded fixture state:
the envelope, both views, `current`, and the representation. Problems are in test_service_problems.py.

Expected values are read from the fixture file (26.09d): C12578 has no status; C3263 has the status Header_Concept;
C13111 has the status Retired_Concept and `owl:deprecated` true.
"""

from typing import TYPE_CHECKING
from typing import Any
from typing import Final

from fastapi.testclient import TestClient
import pytest

from oncospec import store
from oncospec.service import create_app
from tests.service_support import concept_path
from tests.service_support import contract
from tests.service_support import stored_documents
from tests.store_support import build_state

if TYPE_CHECKING:
    from pathlib import Path

    import asyncpg

    from oncospec.store import State
    from tests.service_support import Reader
    from tests.store_support import Database

STATE: Final = {'terminology': 'ncit', 'version': '26.09d', 'date': 'September 28, 2026'}
LICENSE: Final = {
    'spdx': 'CC-BY-4.0',
    'url': 'https://creativecommons.org/licenses/by/4.0/',
    'attribution': 'NCI Thesaurus 26.09d (September 28, 2026), National Cancer Institute',
    'statedBy': 'https://evs.nci.nih.gov/ftp1/NCI_Thesaurus/ThesaurusTermsofUse.htm',
}
SUMMARIES: Final = {
    'C12578': {'code': 'C12578', 'name': 'Epithelial Cell', 'semanticTypes': ['Cell'], 'stage': 'active'},
    'C3263': {
        'code': 'C3263',
        'name': 'Neoplasm by Site',
        'status': ['Header_Concept'],
        'semanticTypes': ['Neoplastic Process'],
        'stage': 'active',
    },
    'C13111': {
        'code': 'C13111',
        'name': 'Retired Anatomy Concepts',
        'status': ['Retired_Concept'],
        'deprecated': True,
        'semanticTypes': ['Conceptual Entity'],
        'stage': 'retired',
    },
}
SYNONYM_CODES: Final = ('P90',)
DEFINITION_CODES: Final = ('P97', 'P325')


def get(client: TestClient, path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
    """The 200 answer's body, which holds the concept."""
    response = client.get(path, params=params)
    assert response.status_code == 200
    body = response.json()
    assert 'concept' in body
    return body


@pytest.mark.parametrize('view', ['summary', None], ids=['named', 'default'])
@pytest.mark.parametrize('code', list(SUMMARIES))
def test_the_summary_view_holds_the_code_name_status_and_deprecation_the_release_states_and_nothing_else(
    client: TestClient, code: str, view: str | None
) -> None:
    """Given a concept with no status, one with a status and one with a status and `owl:deprecated` true, when the
    summary view is asked for by name or by default, then the answer's `concept` has exactly `code` and `name`, plus
    `stage`, `semanticTypes` (the P106 values), `status` (the P310 values) and `deprecated: true` where the release
    states them, no such key where it does not; no full-only field."""
    body = get(client, concept_path(code), params={} if view is None else {'view': view})

    assert body['concept'] == SUMMARIES[code]


def test_every_answer_names_its_state_and_carries_the_licence_statement(client: TestClient) -> None:
    """Given the loaded fixture state, when a concept is read, then the answer is application/json and its `state` is
    ncit 26.09d with the release date as the file writes it, and `license` is CC BY 4.0 with the attribution built
    from the release and the page that states it."""
    response = client.get(concept_path('C12578'))

    assert response.status_code == 200
    assert response.headers['content-type'].split(';')[0] == 'application/json'
    body = response.json()
    assert set(body) == {'state', 'license', 'concept'}
    assert body['state'] == STATE
    assert body['license'] == LICENSE


def test_the_full_view_adds_the_synonyms_definitions_and_properties_exactly_as_stored(client: TestClient) -> None:
    """Given C12578, when the full view is asked for, then the summary's fields are there and `synonyms` are its three
    P90 entries, `definitions` its P97 and P325 entries, `properties` its other eight (NHC0 among them), each entry as
    the release writes it (value, datatype where written, the axioms on it)."""
    concept = get(client, concept_path('C12578'), params={'view': 'full'})['concept']

    assert concept['code'] == 'C12578'
    assert concept['name'] == 'Epithelial Cell'
    assert concept['synonyms'] == [
        {
            'code': 'P90',
            'type': 'FULL_SYN',
            'value': value,
            'axioms': [[{'code': 'P383', 'type': 'Term Type', 'value': term_type}, source]],
        }
        for value, term_type, source in (
            ('EPITHELIAL CELL', 'PT', {'code': 'P384', 'type': 'Term Source', 'value': 'CDISC'}),
            ('Epithelial Cell', 'PT', {'code': 'P384', 'type': 'Term Source', 'value': 'NCI'}),
            ('Epithelial Cells', 'SY', {'code': 'P384', 'type': 'Term Source', 'value': 'NCI'}),
        )
    ]
    text = 'Any of the cells of the epithelium, which covers the body and lines its cavities and glands.'
    assert concept['definitions'] == [
        {
            'code': 'P325',
            'type': 'ALT_DEFINITION',
            'value': text,
            'axioms': [[{'code': 'P378', 'type': 'Definition Source', 'value': 'CDISC'}]],
        },
        {
            'code': 'P97',
            'type': 'DEFINITION',
            'value': text,
            'axioms': [[{'code': 'P378', 'type': 'Definition Source', 'value': 'NCI'}]],
        },
    ]
    assert [entry['code'] for entry in concept['properties']] == [
        'NHC0',
        'P106',
        'P107',
        'P108',
        'P207',
        'P322',
        'P366',
        'rdfs:label',
    ]
    assert concept['properties'][:2] == [
        {'code': 'NHC0', 'type': 'code', 'value': 'C12578'},
        {'code': 'P106', 'type': 'Semantic_Type', 'value': 'Cell'},
    ]


def test_the_full_view_drops_nothing_for_any_fixture_concept(
    client: TestClient, database: Database, loaded: State
) -> None:
    """Given every concept of the fixture state, when its full view is read, then its synonyms are the stored P90
    entries, its definitions the stored P97 and P325 entries and its properties every other stored entry, each list in
    the stored document's order, so the entries that `name`, `status` and `deprecated` project from (P108, P310,
    `owl:deprecated`) stay in `properties`; the three lists together are the stored `annotations` as a multiset."""
    documents = stored_documents(database, loaded)
    assert len(documents) == 31

    for code, document in documents.items():
        annotations = document['annotations']
        concept = get(client, concept_path(code), params={'view': 'full'})['concept']

        assert concept['synonyms'] == [a for a in annotations if a['code'] in SYNONYM_CODES], code
        assert concept['definitions'] == [a for a in annotations if a['code'] in DEFINITION_CODES], code
        assert concept['properties'] == [a for a in annotations if a['code'] not in SYNONYM_CODES + DEFINITION_CODES], (
            code
        )


def test_current_answers_as_the_pinned_read_and_names_the_pinned_url(client: TestClient) -> None:
    """Given a state made current, when `ncit@current` is read, with and without a query, then the body is the pinned
    read's and `Content-Location` is the pinned URL of the same read, the query string as given; the pinned read has
    no `Content-Location`."""
    for query in ('', '?view=full'):
        pinned = client.get(concept_path('C13111') + query)
        current = client.get(concept_path('C13111', 'current') + query)

        assert current.status_code == 200
        assert current.json() == pinned.json()
        assert current.json().get('state') == STATE
        assert current.headers['content-location'] == concept_path('C13111') + query
        assert 'content-location' not in pinned.headers


@pytest.mark.parametrize('accept', [None, '*/*', 'text/html'])
def test_the_answer_is_json_whatever_the_client_accepts(client: TestClient, accept: str | None) -> None:
    """Given a request without `Accept`, with `*/*` and with `Accept: text/html`, then the answer is a 200 of
    application/json that holds the concept; the representation is not negotiated."""
    response = client.get(concept_path('C12578'), headers={} if accept is None else {'Accept': accept})

    assert response.status_code == 200
    assert response.headers['content-type'].split(';')[0] == 'application/json'
    assert response.json().get('concept', {}).get('code') == 'C12578'


def test_every_view_the_contract_lists_is_accepted_and_gives_its_own_shape(client: TestClient) -> None:
    """Given the contract's `View` enum, when each value is asked for, then it is a 200, and the concept holds the
    synonyms, definitions and properties exactly when the view is `full`."""
    views = contract()['components']['schemas']['View']['enum']
    assert sorted(views) == ['full', 'summary']

    for view in views:
        concept = get(client, concept_path('C12578'), params={'view': view})['concept']

        assert ('synonyms' in concept) == (view == 'full'), view


def test_a_release_without_a_date_is_answered_without_one_and_attributed_without_one(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a release whose file has no `dc:date`, when a concept of it is read, then `state` has no `date` key
    (absent, not null or empty) and the attribution names the release without a date."""
    del reader
    state_dir = build_state(tmp_path / 'state', replace=('        <dc:date>September 28, 2026</dc:date>\n', ''))

    async def load(connection: asyncpg.Connection) -> None:
        await store.load(connection, state_dir)

    database.run(load)
    with TestClient(create_app(), follow_redirects=False) as running:
        body = get(running, concept_path('C12578'))

    assert body['state'] == {'terminology': 'ncit', 'version': '26.09d'}
    assert body['license']['attribution'] == 'NCI Thesaurus 26.09d, National Cancer Institute'


def test_a_concept_with_several_statuses_has_them_all_in_the_releases_order(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a release in which C13111 has the statuses Retired_Concept and then Obsolete_Concept (as 70 classes of
    26.09d have two or three), when its summary is read, then `status` lists both, in the release's order, which is
    not alphabetical."""
    del reader
    state_dir = build_state(
        tmp_path / 'state',
        replace=(
            '<P310>Retired_Concept</P310>',
            '<P310>Retired_Concept</P310>\n        <P310>Obsolete_Concept</P310>',
        ),
    )

    async def load(connection: asyncpg.Connection) -> None:
        await store.load(connection, state_dir)

    database.run(load)
    with TestClient(create_app(), follow_redirects=False) as running:
        concept = get(running, concept_path('C13111'))['concept']

    assert concept['status'] == ['Retired_Concept', 'Obsolete_Concept']
