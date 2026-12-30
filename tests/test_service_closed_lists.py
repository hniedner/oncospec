# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false
# (the answers are JSON and schemathesis's loader is untyped)
"""Behaviour of `GET|HEAD /terminology/{t}@{v}/concept-statuses` and `.../semantic-types` (A16, #49), through the
service: the closed lists a release declares, as it declares them, and the semantic types it writes outside its own.
Every expected list is written by hand from the release's text.

The rules these routes share with the others (tag, 304, lifetime, HEAD, trace context, CORS, 405, 404, 501, 503) are
in test_service_http.py and test_service_problems.py; two loaded states are in test_service_two_states.py.
"""

from contextlib import contextmanager
import re
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

from fastapi.testclient import TestClient
import pytest
import schemathesis

from oncospec import ncit_release
from oncospec.service import create_app
from tests.ncit_support import build_document
from tests.ncit_support import closed_list
from tests.ncit_support import declaration
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.service_support import CONTRACT
from tests.service_support import answered
from tests.service_support import concept_path
from tests.service_support import contract
from tests.service_support import rows_read
from tests.store_support import FIXTURE
from tests.store_support import FIXTURE_VERSION
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import load_current

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    from tests.service_support import Reader
    from tests.store_support import Database

STATUSES: Final = '/terminology/ncit@26.09d/concept-statuses'
TYPES: Final = '/terminology/ncit@26.09d/semantic-types'
CONCEPT: Final = 'C900001'
P106: Final = declaration('owl:AnnotationProperty', 'P106', 'Semantic_Type')


@contextmanager
def serving_release(database: Database, directory: Path, *body: str) -> Generator[TestClient]:
    """The service over a synthetic 26.09d that holds `body` and one concept without a status or a type."""
    _ = load_current(database, build_document(directory, document(P106 + ''.join(body) + klass(CONCEPT))))
    with TestClient(create_app(), follow_redirects=False) as running:
        yield running


def read(client: TestClient, path: str) -> dict[str, Any]:
    """The 200 answer, held to the contract, without the state and licence it shares with A2's."""
    response = client.get(path)
    assert response.status_code == 200, response.text
    described = schemathesis.openapi.from_path(CONTRACT)
    _ = described[path.replace('ncit@26.09d', '{t}@{v}')]['GET'].validate_response(response)
    concept = answered(client, concept_path(CONCEPT))
    body: dict[str, Any] = response.json()
    assert (body.pop('state'), body.pop('license')) == (concept['state'], concept['license'])
    return body


def test_the_lists_are_the_releases_own_in_its_order_used_or_not(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a release whose two lists are out of alphabetical order and hold values no concept uses, when they are
    read, then each is whole and in the release's order, beside the state and licence every answer carries."""
    del reader
    lists = (
        closed_list('Concept_Status-enum', 'Retired_Concept', 'Header_Concept', 'Obsolete_Concept'),
        closed_list('Semantic_Type-enum', 'Virus', 'Amino Acid, Peptide, or Protein', 'Gene &amp; Genome'),
        klass('C900002', '<P106>Virus</P106>'),
    )

    with serving_release(database, tmp_path, *lists) as client:
        assert read(client, STATUSES) == {'conceptStatuses': ['Retired_Concept', 'Header_Concept', 'Obsolete_Concept']}
        assert read(client, TYPES) == {
            'semanticTypes': ['Virus', 'Amino Acid, Peptide, or Protein', 'Gene & Genome'],
            'unlisted': [],
        }


def test_a_type_the_release_writes_but_does_not_list_is_named_apart_from_the_list(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given concepts that write two semantic types the release's list lacks, one of them twice, as 26.09d writes five,
    when the types are read, then the list is the release's alone and `unlisted` names each of the two once, in the
    order of their characters."""
    del reader
    body = (
        closed_list('Semantic_Type-enum', 'Virus'),
        klass('C900002', '<P106>Steroid</P106>', '<P106>Virus</P106>'),
        klass('C900003', '<P106>Lipid</P106>'),
        klass('C900004', '<P106>Steroid</P106>'),
    )

    with serving_release(database, tmp_path, *body) as client:
        assert read(client, TYPES) == {'semanticTypes': ['Virus'], 'unlisted': ['Lipid', 'Steroid']}


def test_a_list_the_release_does_not_declare_is_absent_not_empty_and_not_made_up(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a release that declares neither list, though a concept writes a semantic type, when they are read, then
    each answer is 200 with its state and licence alone: no list is made from the concepts, none is null or empty."""
    del reader

    with serving_release(database, tmp_path, klass('C900002', '<P106>Virus</P106>')) as client:
        assert read(client, STATUSES) == {}
        assert read(client, TYPES) == {}


@pytest.mark.usefixtures('loaded')
def test_the_fixtures_statuses_are_those_of_its_file(client: TestClient) -> None:
    """Given the fixture, cut from 26.09d with its list of statuses, when they are read, then they are the values the
    file writes, in its order."""
    text = FIXTURE.read_text(encoding='utf-8')

    assert answered(client, STATUSES)['conceptStatuses'] == re.findall('<rdf:first>(.*?)</rdf:first>', text)


def test_the_contract_bounds_the_lists_as_the_builder_does() -> None:
    """Given the contract's schema of the types' answer, then its lists hold at most what the builder accepts, so no
    release that was built is cut or breaks the contract."""
    properties = contract()['components']['schemas']['SemanticTypeList']['properties']

    assert {properties[name]['maxItems'] for name in ('semanticTypes', 'unlisted')} == {ncit_release.MAX_LISTED}


@pytest.mark.parametrize('path', [STATUSES, TYPES], ids=['statuses', 'types'])
def test_a_read_costs_the_same_rows_however_many_concepts_the_release_holds(
    database: Database, reader: Reader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    """Given a release of 25 concepts and one of 100, each concept with a type outside the list, when a list is read,
    then the store hands back the same rows for both, one per query (D26): the lists are read, never gathered from the
    concepts."""
    del reader
    states: list[Path] = []
    for version, count in ((FIXTURE_VERSION, 25), (SYNTHETIC_VERSION, 100)):
        directory = tmp_path / version
        directory.mkdir()
        concepts = ''.join(klass(f'C{code}', '<P106>Other</P106>') for code in range(1, count + 1))
        lists = closed_list('Semantic_Type-enum', 'Virus') + closed_list('Concept_Status-enum', 'Retired_Concept')
        states.append(build_document(directory, document(P106 + lists + concepts, version=version)))
    _ = load_current(database, *states)

    with TestClient(create_app(), follow_redirects=False) as client:
        urls = [path.replace(FIXTURE_VERSION, version) for version in (FIXTURE_VERSION, SYNTHETIC_VERSION)]
        for url in urls:  # once uncounted, so what a connection asks only the first time is not counted
            _ = answered(client, url)
        counted = rows_read(monkeypatch)
        handed: list[list[int]] = []
        for url in urls:
            start = len(counted)
            _ = answered(client, url)
            handed.append(counted[start:])

    small, large = handed
    assert small == large
    assert max(large) == 1, large
