# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (the answers are JSON and schemathesis's loader is untyped)
"""Behaviour of `GET|HEAD /terminology/{t}@{v}/relationship-kinds` (A6, #40), through the service: the kinds a release
declares and the marks D22 gives them by code.

The rules this route shares with the others (tag, 304, lifetime, HEAD, trace context, CORS, 405, 404, 501, 503) are
in test_service_http.py and test_service_problems.py; two loaded states are in test_service_two_states.py.
"""

from contextlib import contextmanager
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from xml.etree import ElementTree as ET

from fastapi.testclient import TestClient
import pytest
import schemathesis

from oncospec.service import create_app
from tests.ncit_support import NS
from tests.ncit_support import association
from tests.ncit_support import build_document
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import role
from tests.service_support import CONTRACT
from tests.service_support import answered
from tests.service_support import assert_problem
from tests.service_support import concept_path
from tests.service_support import contract
from tests.store_support import FIXTURE
from tests.store_support import load_current

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    from tests.service_support import Reader
    from tests.store_support import Database

KINDS: Final = '/terminology/ncit@26.09d/relationship-kinds'
CONCEPT: Final = 'C900001'
CLASSIFICATION: Final = {'by': 'oncospec', 'decision': 'D22', 'decided': '2026-12-23'}
PARENT: Final = {
    'code': 'rdfs:subClassOf',
    'type': 'parent',
    'mark': 'hierarchical',
    'hierarchy': {'of': 'terminology'},
    'edges': ['stated', 'defining'],
}
"""The terminology's own parents, with both kinds of edge A4 walks."""


def _source(name: str) -> dict[str, object]:
    return {'mark': 'hierarchical', 'hierarchy': {'of': 'source', 'source': name}}


_EXCLUDING: Final[dict[str, object]] = {'mark': 'excluding'}
ORDINARY: Final[dict[str, object]] = {'mark': 'ordinary'}
# D22's codes, each with the label of 26.09d it was decided on and its mark: roles, then associations, by code number.
CLASSIFIED: Final[dict[str, tuple[str, dict[str, object]]]] = {
    'R135': ('Disease_Excludes_Primary_Anatomic_Site', _EXCLUDING),
    'R136': ('Disease_Excludes_Metastatic_Anatomic_Site', _EXCLUDING),
    'R137': ('Disease_Excludes_Normal_Tissue_Origin', _EXCLUDING),
    'R138': ('Disease_Excludes_Normal_Cell_Origin', _EXCLUDING),
    'R139': ('Disease_Excludes_Abnormal_Cell', _EXCLUDING),
    'R140': ('Disease_Excludes_Molecular_Abnormality', _EXCLUDING),
    'R141': ('Disease_Excludes_Cytogenetic_Abnormality', _EXCLUDING),
    'R142': ('Disease_Excludes_Finding', _EXCLUDING),
    'R156': ('Allele_Absent_From_Wild-type_Chromosomal_Location', _EXCLUDING),
    'A3': ('Role_Has_Parent', {'mark': 'hierarchical', 'hierarchy': {'of': 'role'}}),
    'A10': ('Has_CDRH_Parent', _source('CDRH')),
    'A11': ('Has_NICHD_Parent', _source('NICHD')),
    'A15': ('Has_CTCAE_5_Parent', _source('CTCAE_5')),
    'A16': ('Has_INC_Parent', _source('INC')),
    'A53': ('Has_PRO-CTCAE_Parent', _source('PRO-CTCAE')),
    'A54': ('Has_Ped-PRO-CTCAE_Parent', _source('Ped-PRO-CTCAE')),
}
TYPES: Final = {'R': 'role', 'A': 'association'}


def kind(code: str, label: str | None, mark: dict[str, object] = ORDINARY) -> dict[str, object]:
    """The entry of `kinds` for a declared code; no `label` for None."""
    labelled: dict[str, object] = {} if label is None else {'label': label}
    return {'code': code, 'type': TYPES[code[0]]} | labelled | mark


def classified(code: str, label: str | None) -> dict[str, object]:
    return kind(code, label, CLASSIFIED[code][1])


def undeclared(code: str) -> dict[str, object]:
    return {'code': code, 'expected': CLASSIFIED[code][0], 'reason': 'undeclared'}


def mislabelled(code: str, label: str | None) -> dict[str, object]:
    held: dict[str, object] = {} if label is None else {'label': label}
    return {'code': code, 'expected': CLASSIFIED[code][0], 'reason': 'label'} | held


def declared(code: str, *labels: str) -> str:
    return (role if code.startswith('R') else association)(code, *labels)


@contextmanager
def serving_release(database: Database, directory: Path, *declarations: str) -> Generator[TestClient]:
    """The service over a synthetic 26.09d that declares exactly `declarations` and holds one concept."""
    body = ''.join(declarations) + klass(CONCEPT)
    _ = load_current(database, build_document(directory, document(body)))
    with TestClient(create_app(), follow_redirects=False) as running:
        yield running


def _declared_in_the_fixture(tag: str) -> list[tuple[str, str]]:
    """The R- or A-coded declarations of `tag` in the fixture's OWL, as (code, label), by code number: read here from
    the file, apart from the builder."""
    letter = 'R' if tag == 'ObjectProperty' else 'A'
    found: list[tuple[str, str]] = []
    for element in ET.parse(FIXTURE).getroot().findall(f'{{http://www.w3.org/2002/07/owl#}}{tag}'):  # noqa: S314
        about = element.get('{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about', '')
        code = about.removeprefix(NS)
        if code.startswith(letter):
            [label] = element.findall('{http://www.w3.org/2000/01/rdf-schema#}label')
            found.append((code, label.text or ''))
    return sorted(found, key=lambda pair: int(pair[0][1:]))


@pytest.mark.usefixtures('loaded')
def test_the_fixtures_kinds_are_the_own_parents_then_every_declaration_with_d22s_marks(client: TestClient) -> None:
    """Given the fixture (97 roles and 53 associations, used by its concepts or not), when the kinds are read, then 200
    as the contract states: the state and licence, D22's classification, the terminology's own parents and then every
    declared role and association by code number, each with the file's label, D22's 16 codes with their marks and
    hierarchies, every other one ordinary without `hierarchy`, and nothing unmatched."""
    roles = _declared_in_the_fixture('ObjectProperty')
    associations = _declared_in_the_fixture('AnnotationProperty')
    assert (len(roles), len(associations)) == (97, 53)

    response = client.get(KINDS)

    assert response.status_code == 200, response.text
    described = schemathesis.openapi.from_path(CONTRACT)
    _ = described['/terminology/{t}@{v}/relationship-kinds']['GET'].validate_response(response)
    concept = answered(client, concept_path('C12578'))
    expected = [kind(code, label, CLASSIFIED.get(code, ('', ORDINARY))[1]) for code, label in roles + associations]
    assert response.json() == {
        'state': concept['state'],
        'license': concept['license'],
        'classification': CLASSIFICATION,
        'kinds': [PARENT, *expected],
        'unmatched': [],
    }


def test_roles_come_before_associations_each_by_code_number_labelled_as_written_and_used_or_not(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a release declaring A10, A2, R100, R10 and R9 in that order, of which only R10 is used, R9 and A2 without a
    label, when the kinds are read, then the terminology's own parents, R9, R10, R100, A2 and A10, each label as written
    and absent where there is none."""
    del reader
    used = (
        f'<rdfs:subClassOf><owl:Restriction><owl:onProperty rdf:resource="{NS}R10"/>'
        f'<owl:someValuesFrom rdf:resource="{NS}{CONCEPT}"/></owl:Restriction></rdfs:subClassOf>'
    )
    declarations = (
        declared('A10', 'Has_CDRH_Parent'),
        declared('A2'),
        declared('R100', 'Zuñi &amp; role'),
        declared('R10', 'used_role'),
        declared('R9'),
        klass('C900002', used),
    )

    with serving_release(database, tmp_path, *declarations) as client:
        found = answered(client, KINDS)['kinds']

    assert found == [
        PARENT,
        kind('R9', None),
        kind('R10', 'used_role'),
        kind('R100', 'Zuñi & role'),
        kind('A2', None),
        classified('A10', 'Has_CDRH_Parent'),
    ]


def test_a_release_without_a_declaration_lists_its_own_parents_and_every_classified_code_as_undeclared(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a release that declares no role and no association, when the kinds are read, then `kinds` holds the
    terminology's own parents alone and `unmatched` D22's 16 codes, roles then associations by code number, each with
    the expected label and `undeclared`."""
    del reader

    with serving_release(database, tmp_path) as client:
        body = answered(client, KINDS)

    assert body['kinds'] == [PARENT]
    assert body['unmatched'] == [undeclared(code) for code in CLASSIFIED]


def test_every_classified_code_labelled_otherwise_keeps_its_mark_and_is_reported_with_that_label(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a release declaring each of D22's 16 codes under another label, when the kinds are read, then each keeps
    its mark and hierarchy, and `unmatched` names each with the expected label, `label` and the release's own."""
    del reader
    declarations = [declared(code, f'Renamed_{code}') for code in CLASSIFIED]

    with serving_release(database, tmp_path, *declarations) as client:
        body = answered(client, KINDS)

    assert body['kinds'] == [PARENT, *(classified(code, f'Renamed_{code}') for code in CLASSIFIED)]
    assert body['unmatched'] == [mislabelled(code, f'Renamed_{code}') for code in CLASSIFIED]


def test_unmatched_tells_undeclared_labelled_otherwise_and_not_labelled_apart_in_the_order_of_kinds(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given a release where some of D22's codes are labelled as expected, some differ in case or carry another code's
    label or an empty one, some have no label and the rest are not declared, when the kinds are read, then `unmatched`
    names every code but the matching ones, in the order of `kinds` whatever the reason, with the release's label
    where it gives one; each declared one keeps its mark."""
    del reader
    labels: dict[str, str | None] = {
        'R135': CLASSIFIED['R135'][0],
        'R136': CLASSIFIED['R136'][0].lower(),
        'R137': None,
        'R156': '',
        'A3': CLASSIFIED['A3'][0],
        'A10': CLASSIFIED['A11'][0],
        'A54': None,
    }
    declarations = [declared(code, *([] if label is None else [label])) for code, label in labels.items()]

    with serving_release(database, tmp_path, *declarations) as client:
        body = answered(client, KINDS)

    assert body['kinds'] == [PARENT, *(classified(code, label) for code, label in labels.items())]
    assert body['unmatched'] == [
        mislabelled('R136', CLASSIFIED['R136'][0].lower()),
        mislabelled('R137', None),
        undeclared('R138'),
        undeclared('R139'),
        undeclared('R140'),
        undeclared('R141'),
        undeclared('R142'),
        mislabelled('R156', ''),
        mislabelled('A10', CLASSIFIED['A11'][0]),
        undeclared('A11'),
        undeclared('A15'),
        undeclared('A16'),
        undeclared('A53'),
        mislabelled('A54', None),
    ]


def test_a_label_that_names_a_parent_or_an_exclusion_marks_nothing(
    database: Database, reader: Reader, tmp_path: Path
) -> None:
    """Given codes D22 does not list, some one off a listed one or with its number under the other letter, labelled as
    exclusions or parents, when the kinds are read, then each is ordinary, without `hierarchy`."""
    del reader
    labels = {
        'R3': 'Role_Has_Parent',
        'R10': 'Has_CDRH_Parent',
        'R134': 'Disease_Excludes_Primary_Anatomic_Site',
        'R900': 'Disease_Excludes_Something',
        'A12': 'Has_NICHD_Parent',
        'A135': 'Disease_Excludes_Primary_Anatomic_Site',
        'A900': 'Has_Something_Parent',
    }

    with serving_release(database, tmp_path, *(declared(code, label) for code, label in labels.items())) as client:
        found: list[dict[str, Any]] = answered(client, KINDS)['kinds']

    assert found == [PARENT, *(kind(code, label) for code, label in labels.items())]


@pytest.mark.usefixtures('loaded')
def test_the_own_parents_entry_names_every_edge_a4_serves_and_is_no_kind_a5_takes(client: TestClient) -> None:
    """Given the entry of the terminology's own parents, then its `edges` are those of the contract's `Edge`, which A4's
    items name, and A5 refuses its `code` as a `kind`, 400 `invalid-request`, instead of answering an empty list."""
    entry = answered(client, KINDS)['kinds'][0]

    assert entry['edges'] == contract()['components']['schemas']['Edge']['enum']
    problem = client.get(f'{concept_path("C12578")}/relationships', params={'kind': entry['code']})
    assert 'kind' in assert_problem(problem, '/problems/invalid-request')['detail']
