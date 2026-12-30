# pyright: reportAny=false, reportExplicitAny=false
"""Behaviour of `oncospec.ncit.build` since format 3 (#40): the declared kinds in `kinds.jsonl`, the roles and
associations held to them, and the bounds that keep an A5 cursor within the contract. Every document is synthetic."""

import hashlib
import json
import re
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast

import pytest

from oncospec import contract
from oncospec import ncit
from oncospec import ncit_release
from oncospec import queries
from oncospec.ncit import build
from oncospec.service import relationships
from oncospec.service.hierarchy import cursor_text
from oncospec.states import BuildError
from tests.ncit_support import NS
from tests.ncit_support import association
from tests.ncit_support import build_document
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import link
from tests.ncit_support import parent
from tests.ncit_support import restriction
from tests.ncit_support import role

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

CONCEPT: Final = 'C900001'
TARGET: Final = 'C900002'


def _rows(state: Path, name: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (state / name).read_text(encoding='utf-8').splitlines()]


def _kinds(state: Path) -> list[dict[str, Any]]:
    assert (state / 'kinds.jsonl').is_file(), 'the state has no kinds.jsonl'
    return _rows(state, 'kinds.jsonl')


def _refused(tmp_path: Path, text: str, *fragments: str) -> None:
    source = tmp_path / 'source.owl'
    _ = source.write_text(text, encoding='utf-8')
    with pytest.raises(BuildError) as refusal:
        build(source, tmp_path / 'state', history=None)
    for fragment in fragments:
        assert fragment in str(refusal.value)
    assert not (tmp_path / 'state').exists()


def test_kinds_are_the_declared_roles_then_associations_each_by_code_number(tmp_path: Path) -> None:
    """Given associations A10 and A8 and roles R100 and R23 declared in that order (a role with a domain, a range and
    a super-property, and an annotation property that is no A-code), when built, then kinds.jsonl holds R23, R100, A8
    and A10, each with exactly its code, type and label as written, and the manifest holds the file's checksum."""
    extra = f'<rdfs:domain rdf:resource="{NS}{CONCEPT}"/><rdfs:subPropertyOf rdf:resource="{NS}R23"/>'
    body = (
        association('A10', 'Has_CDRH_Parent')
        + association('A8', 'Concept_In_Subset')
        + association('P90', 'FULL_SYN')
        + role('R100', 'Disease_Has_Associated_Anatomic_Site', extra=extra)
        + role('R23', 'Zuñi &amp; role')
        + klass(CONCEPT, f'<rdfs:subClassOf>{restriction("R100", TARGET)}</rdfs:subClassOf>', link('A8', TARGET))
    )

    state = build_document(tmp_path, document(body))

    assert _kinds(state) == [
        {'code': 'R23', 'type': 'role', 'label': 'Zuñi & role'},
        {'code': 'R100', 'type': 'role', 'label': 'Disease_Has_Associated_Anatomic_Site'},
        {'code': 'A8', 'type': 'association', 'label': 'Concept_In_Subset'},
        {'code': 'A10', 'type': 'association', 'label': 'Has_CDRH_Parent'},
    ]
    manifest = json.loads((state / 'manifest.json').read_text(encoding='utf-8'))
    assert manifest['files']['kinds.jsonl'] == hashlib.sha256((state / 'kinds.jsonl').read_bytes()).hexdigest()
    assert [row['role'] for row in _rows(state, 'roles.jsonl')] == ['R100']
    assert [row['association'] for row in _rows(state, 'associations.jsonl')] == ['A8']


def test_a_declaration_without_a_label_is_a_row_without_one(tmp_path: Path) -> None:
    """Given a role and an association declared without rdfs:label, when built, then their rows have no `label`."""
    state = build_document(tmp_path, document(role('R100') + association('A8') + klass(CONCEPT)))

    assert _kinds(state) == [{'code': 'R100', 'type': 'role'}, {'code': 'A8', 'type': 'association'}]


def test_an_empty_label_is_a_label_written_empty(tmp_path: Path) -> None:
    """Given a role declared with an empty rdfs:label, when built, then its row's label is empty, as written."""
    empty = f'    <owl:ObjectProperty rdf:about="{NS}R100"><rdfs:label/></owl:ObjectProperty>\n'
    state = build_document(tmp_path, document(empty + klass(CONCEPT)))

    assert _kinds(state) == [{'code': 'R100', 'type': 'role', 'label': ''}]


@pytest.mark.parametrize(('declare', 'code'), [(role, 'R100'), (association, 'A8')], ids=['role', 'association'])
def test_two_labels_on_one_declaration_fail_the_build(tmp_path: Path, declare: Any, code: str) -> None:  # noqa: ANN401
    """Given a role or an association declared with two labels, when built, then it fails naming the code."""
    _refused(tmp_path, document(declare(code, 'one', 'two') + klass(CONCEPT)), code, 'label')


@pytest.mark.parametrize('about', ['P900', 'A900', 'R900x', 'http://example.org/other#R900'])
def test_an_object_property_that_is_not_an_r_code_fails_the_build(tmp_path: Path, about: str) -> None:
    """Given an owl:ObjectProperty whose rdf:about is not the namespace and an R-code, when built, then it fails
    naming the property."""
    _refused(tmp_path, document(role(about, 'other') + klass(CONCEPT)), about.rsplit('#', 1)[-1])


def _uses_role(code: str) -> str:
    return klass(CONCEPT, f'<rdfs:subClassOf>{restriction(code, TARGET)}</rdfs:subClassOf>')


@pytest.mark.parametrize(
    ('declared', 'used', 'code'),
    [
        pytest.param(role('R100'), _uses_role('R777'), 'R777', id='role-not-declared'),
        pytest.param(association('A8'), klass(CONCEPT, link('A777', TARGET)), 'A777', id='association-not-declared'),
        pytest.param(association('R777', 'x'), _uses_role('R777'), 'R777', id='r-code-declared-as-an-association'),
        pytest.param(role('A777', 'x'), klass(CONCEPT, link('A777', TARGET)), 'A777', id='a-code-declared-as-a-role'),
    ],
)
def test_a_role_or_association_the_release_does_not_declare_as_such_fails_the_build(
    tmp_path: Path, declared: str, used: str, code: str
) -> None:
    """Given a restriction or an A-element whose code is not declared, or is declared only as the other type, when
    built, then it fails naming the code. By the form rules an R-code can only be declared a role and an A-code an
    association, so the two cases of the other type are refused as not declared. (An A-code declared as an object
    property is refused already as a property that is no R-code.)"""
    _refused(tmp_path, document(declared + used), code)


@pytest.mark.parametrize(
    ('declared', 'used', 'code'), [('', _uses_role('R777'), 'R777'), ('', link('A777', TARGET), 'A777')]
)
def test_the_refusal_of_an_undeclared_kind_names_the_concept(
    tmp_path: Path, declared: str, used: str, code: str
) -> None:
    """Given a concept using an undeclared kind, then the reason names the concept as well as the code."""
    body = used if used.lstrip().startswith('<owl:Class') else klass(CONCEPT, used)
    _refused(tmp_path, document(declared + body), CONCEPT, code)


def _declarations(roles: int, associations: int) -> str:
    return ''.join(role(f'R{number}') for number in range(1, roles + 1)) + ''.join(
        association(f'A{number}') for number in range(1, associations + 1)
    )


def test_as_many_kinds_as_the_bound_build(tmp_path: Path) -> None:
    """Given MAX_KINDS declarations, roles and associations together, when built, then each is a row."""
    body = _declarations(600, ncit.MAX_KINDS - 600) + klass(CONCEPT)

    assert len(_kinds(build_document(tmp_path, document(body)))) == ncit.MAX_KINDS


def test_one_kind_past_the_bound_fails_the_build(tmp_path: Path) -> None:
    """Given 600 roles and MAX_KINDS - 599 associations (neither past the bound alone), then the build fails."""
    body = _declarations(600, ncit.MAX_KINDS - 599) + klass(CONCEPT)

    _refused(tmp_path, document(body), str(ncit.MAX_KINDS))


def _code(letter: str, length: int) -> str:
    return letter + '1' * (length - 1)


# Every place a code enters a state that an A5 cursor can carry: what a release holding `code` there looks like.
_CODE_PLACES: Final[dict[str, tuple[str, Callable[[str], str]]]] = {
    'a concept': ('C', klass),
    'a role': ('R', lambda code: role(code) + _uses_role(code)),
    'an association': ('A', lambda code: association(code) + klass(CONCEPT, link(code, TARGET))),
    'a role target without a class': (
        'C',
        lambda code: role('R100') + klass(CONCEPT, f'<rdfs:subClassOf>{restriction("R100", code)}</rdfs:subClassOf>'),
    ),
    'an association target without a class': ('C', lambda code: association('A8') + klass(CONCEPT, link('A8', code))),
}


@pytest.mark.parametrize('place', _CODE_PLACES)
def test_a_code_at_the_length_bound_builds(tmp_path: Path, place: str) -> None:
    """Given a concept, role or association code of MAX_CODE_LENGTH characters, then the release builds."""
    letter, body = _CODE_PLACES[place]

    state = build_document(tmp_path, document(body(_code(letter, ncit.MAX_CODE_LENGTH))))

    assert (state / 'concepts.jsonl').read_text(encoding='utf-8')


@pytest.mark.parametrize('place', _CODE_PLACES)
def test_a_code_past_the_length_bound_fails_the_build(tmp_path: Path, place: str) -> None:
    """Given a code one character longer than MAX_CODE_LENGTH, wherever a cursor could carry it, then the build
    fails naming it."""
    letter, body = _CODE_PLACES[place]
    code = _code(letter, ncit.MAX_CODE_LENGTH + 1)

    _refused(tmp_path, document(body(code)), code)


def _at_expression(number: int) -> str:
    """A release whose one role stands in the class's top element number `number`."""
    parents = parent(TARGET) * number
    return document(
        role('R100') + klass(CONCEPT, parents, f'<rdfs:subClassOf>{restriction("R100", TARGET)}</rdfs:subClassOf>')
    )


def _at_member(number: int) -> str:
    """A release whose one role is member `number` of its definition's intersection."""
    named = f'<rdf:Description rdf:about="{NS}{TARGET}"/>' * number
    members = (
        f'<owl:intersectionOf rdf:parseType="Collection">{named}{restriction("R100", TARGET)}</owl:intersectionOf>'
    )
    return document(
        role('R100') + klass(CONCEPT, f'<owl:equivalentClass><owl:Class>{members}</owl:Class></owl:equivalentClass>')
    )


def _at_nested_member(number: int) -> str:
    """A release with a role at member `number` of a union inside its definition's intersection."""
    union = restriction('R100', TARGET) * (number + 1)
    union = f'<owl:Class><owl:unionOf rdf:parseType="Collection">{union}</owl:unionOf></owl:Class>'
    members = f'<owl:intersectionOf rdf:parseType="Collection">{union}</owl:intersectionOf>'
    return document(
        role('R100') + klass(CONCEPT, f'<owl:equivalentClass><owl:Class>{members}</owl:Class></owl:equivalentClass>')
    )


_PLACES: Final = {'expression': _at_expression, 'member': _at_member, 'nested member': _at_nested_member}


@pytest.mark.parametrize('which', _PLACES)
def test_a_place_number_at_the_bound_builds(tmp_path: Path, which: str) -> None:
    """Given a role whose `expression` or `member` number is MAX_PLACE_NUMBER, then the release builds."""
    state = build_document(tmp_path, _PLACES[which](ncit.MAX_PLACE_NUMBER))

    assert str(ncit.MAX_PLACE_NUMBER) in (state / 'roles.jsonl').read_text(encoding='utf-8')


@pytest.mark.parametrize('which', _PLACES)
def test_a_place_number_past_the_bound_fails_the_build(tmp_path: Path, which: str) -> None:
    """Given a role whose `expression` or `member` number is one past MAX_PLACE_NUMBER, then the build fails naming
    the concept."""
    _refused(tmp_path, _PLACES[which](ncit.MAX_PLACE_NUMBER + 1), CONCEPT)


def test_a_version_at_the_length_bound_builds(tmp_path: Path) -> None:
    """Given a release version of MAX_VERSION_LENGTH characters, then the release builds under it."""
    version = '2' * ncit_release.MAX_VERSION_LENGTH

    state = build_document(tmp_path, document(klass(CONCEPT), version=version))

    assert json.loads((state / 'manifest.json').read_text(encoding='utf-8'))['version'] == version


def test_a_version_past_the_length_bound_fails_the_build(tmp_path: Path) -> None:
    version = '2' * (ncit_release.MAX_VERSION_LENGTH + 1)

    _refused(tmp_path, document(klass(CONCEPT), version=version), version)


def _contract_parameter(name: str) -> dict[str, Any]:
    components = cast('dict[str, Any]', contract.document()['components'])
    return components['parameters'][name]['schema']


@pytest.mark.parametrize('version', ['26 09d', '26/09d', '../26.09d', '.26', '-26', '26.09d+1', 'vé'])
def test_a_version_the_contracts_pattern_refuses_fails_the_build(tmp_path: Path, version: str) -> None:
    """Given a release version outside the contract's pattern for `v`, so one no request could address and no cursor
    could be bounded for, when built, then it fails naming the version."""
    assert re.fullmatch(_contract_parameter('version')['pattern'], version) is None

    _refused(tmp_path, document(klass(CONCEPT), version=version), version)


def test_the_longest_cursor_the_builders_bounds_allow_fits_the_contracts(tmp_path: Path) -> None:
    """The tie between the builder's bounds and A5's cursor. Every part of the key is at its longest: the list name
    (`relationships`), the terminology name the builder writes into a manifest, the version, the concept, a `kind`
    filter and a `direction`, and the key (direction, type, kind, other concept and a role's place at the deepest
    nesting). A terminology of a longer name is seen only if this test builds it: it takes the name from the built
    NCIt state's manifest."""
    state = build_document(tmp_path, document(klass(CONCEPT)))
    terminology = json.loads((state / 'manifest.json').read_text(encoding='utf-8'))['terminology']
    direction = max(queries.DIRECTIONS, key=len)
    concept = _code('C', ncit.MAX_CODE_LENGTH)
    kind = _code('R', ncit.MAX_CODE_LENGTH)
    step = {'operator': 'intersectionOf', 'member': ncit.MAX_PLACE_NUMBER}
    place: dict[str, object] = {
        'in': 'equivalentClass',
        'expression': ncit.MAX_PLACE_NUMBER,
        'nesting': [step] * ncit._MAX_NESTING,  # pyright: ignore[reportPrivateUsage]
    }
    key = [direction, 'role', kind, concept, queries._place_text(place)]  # pyright: ignore[reportPrivateUsage]
    cursor = cursor_text(
        [
            relationships._NAME,  # pyright: ignore[reportPrivateUsage]
            terminology,
            '2' * ncit_release.MAX_VERSION_LENGTH,
            concept,
            [kind, direction],
            key,
        ]
    )

    assert len(cursor) <= _contract_parameter('cursor')['maxLength']


def _lattice(layers: int) -> str:
    """A release of `layers` layers of two concepts under one root, each concept with both concepts of the layer above
    as parents, so the paths from the bottom double with each layer: the bottom concept C1 has 2**layers paths."""
    codes = [[f'C{900000 + 2 * layer + side}' for side in (0, 1)] for layer in range(layers)]
    body = klass('C800000')
    for layer, pair in enumerate(codes):
        above = ['C800000'] if layer == 0 else codes[layer - 1]
        body += ''.join(klass(code, *(parent(code_above) for code_above in above)) for code in pair)
    return document(body + klass('C1', *(parent(code) for code in codes[-1])))


def _path_work(layers: int) -> int:
    """The sum of the lengths of C1's paths in `_lattice(layers)`: 2**layers paths of layers + 2 concepts each."""
    return 2**layers * (layers + 2)


def test_a_concept_whose_paths_work_is_within_the_bound_builds(tmp_path: Path) -> None:
    """Given a lattice whose bottom concept's paths have a summed length below MAX_PATH_WORK (the work A4's paths does
    for it), then the release builds."""
    layers = max(n for n in range(1, 40) if _path_work(n) <= ncit.MAX_PATH_WORK)

    state = build_document(tmp_path, _lattice(layers))

    assert (state / 'closure.jsonl').read_text(encoding='utf-8')


def test_a_concept_whose_paths_work_is_past_the_bound_fails_the_build(tmp_path: Path) -> None:
    """Given one layer more, past MAX_PATH_WORK, then the build fails naming the concept and the bound: a release can
    never make A4's paths do more work than the bound for one request."""
    layers = min(n for n in range(1, 40) if _path_work(n) > ncit.MAX_PATH_WORK)

    _refused(tmp_path, _lattice(layers), 'C1:', str(ncit.MAX_PATH_WORK))


def _chain(length: int) -> str:
    """A release whose concepts C1 to C<length> each have the next as their one parent: its closure holds
    length * (length - 1) / 2 rows."""
    return document(
        ''.join(klass(f'C{n}', *([parent(f'C{n + 1}')] if n < length else [])) for n in range(1, length + 1))
    )


def test_a_release_whose_closure_is_within_its_bound_builds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Given a chain whose closure holds exactly MAX_CLOSURE rows (a bound patched small for the test), then the
    release builds and its closure holds them all."""
    monkeypatch.setattr(ncit, 'MAX_CLOSURE', 45)

    state = build_document(tmp_path, _chain(10))

    assert len((state / 'closure.jsonl').read_text(encoding='utf-8').splitlines()) == 45


def test_a_release_whose_closure_passes_its_bound_fails_the_build_while_it_is_computed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a chain of 2,000 concepts (a closure of 1,999,000 rows: a small file making huge work) and MAX_CLOSURE
    patched to 45, then the build fails naming the bound and the rows counted when it stopped, which are within one
    concept's ancestors of the bound: the closure is refused while it is computed, never held whole."""
    monkeypatch.setattr(ncit, 'MAX_CLOSURE', 45)

    with pytest.raises(BuildError) as refusal:
        _ = build_document(tmp_path, _chain(2000))

    found = re.fullmatch(r'the closure of the parent edges passes 45 rows: (\d+) counted at C\d+', str(refusal.value))
    assert found is not None, str(refusal.value)
    assert 45 < int(found[1]) <= 45 + 2000


def test_the_closures_bound_is_ten_times_that_of_nci_thesaurus_26_09d() -> None:
    """The bound is named beside the others: about ten times the 1,640,321 rows of 26.09d's closure, so a real
    terminology that outgrows it is refused with its count, and the bound is raised with that evidence."""
    assert ncit.MAX_CLOSURE == 16_000_000


@pytest.mark.parametrize(
    ('declarations', 'code'),
    [
        pytest.param(role('R100', 'one') + role('R100', 'two'), 'R100', id='a role, two labels'),
        pytest.param(role('R100', 'one') + role('R100'), 'R100', id='a role, once without its label'),
        pytest.param(association('A8', 'one') + association('A8', 'two'), 'A8', id='an association'),
        pytest.param(
            association('P90', 'FULL_SYN') + association('P90', 'Synonym'), 'P90', id='an annotation property'
        ),
    ],
)
def test_a_property_declared_twice_fails_the_build(tmp_path: Path, declarations: str, code: str) -> None:
    """Given a role, an association or another annotation property declared twice, when built, then it fails naming
    the code: neither declaration is the property's, as with two labels on one."""
    _refused(tmp_path, document(declarations + klass(CONCEPT)), code, 'twice')


@pytest.mark.parametrize(
    ('declared', 'used', 'code'),
    [
        pytest.param(role('R0100', 'x'), _uses_role('R0100'), 'R0100', id='a role'),
        pytest.param(association('A08', 'x'), klass(CONCEPT, link('A08', TARGET)), 'A08', id='an association'),
    ],
)
def test_a_kind_code_with_a_leading_zero_fails_the_build(tmp_path: Path, declared: str, used: str, code: str) -> None:
    """Given a role or an association whose code has a leading zero, declared and used, when built, then it fails
    naming the code: the contract's `kind` cannot name it, and its number would tie with the code without the zero."""
    _refused(tmp_path, document(declared + used), code)


def test_a_concept_whose_paths_work_is_exactly_the_bound_builds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given MAX_PATH_WORK set to the work of a lattice's bottom concept, then the release builds; set one lower, the
    build fails naming the concept: the bound is the most work allowed, not the least refused."""
    at = tmp_path / 'at'
    at.mkdir()
    monkeypatch.setattr(ncit, 'MAX_PATH_WORK', _path_work(3))
    assert build_document(at, _lattice(3)).is_dir()

    monkeypatch.setattr(ncit, 'MAX_PATH_WORK', _path_work(3) - 1)
    _refused(tmp_path, _lattice(3), 'C1:')


def test_a_parent_named_twice_counts_once_in_the_paths_work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Given C1 below the root both by rdfs:subClassOf and inside its definition's intersection, then its paths work
    is that of its one path (two concepts long): with MAX_PATH_WORK at 2 the release builds."""
    defined = (
        '<owl:equivalentClass><owl:Class><owl:intersectionOf rdf:parseType="Collection">'
        f'<rdf:Description rdf:about="{NS}C800000"/><rdf:Description rdf:about="{NS}C800000"/>'
        '</owl:intersectionOf></owl:Class></owl:equivalentClass>'
    )
    monkeypatch.setattr(ncit, 'MAX_PATH_WORK', 2)

    assert build_document(tmp_path, document(klass('C800000') + klass('C1', parent('C800000'), defined))).is_dir()


def test_the_paths_work_is_bounded_whatever_order_the_file_lists_the_classes_in(tmp_path: Path) -> None:
    """Given the lattice past MAX_PATH_WORK with its classes listed bottom first (every class before its parents),
    then the build still fails naming the bottom concept: the work is reckoned for every concept, not only for those
    whose parents came before them."""
    layers = min(n for n in range(1, 40) if _path_work(n) > ncit.MAX_PATH_WORK)
    text = _lattice(layers)
    head, body = text.split('    <owl:Class', 1)
    classes = ['    <owl:Class' + part for part in body.split('    <owl:Class')]
    last, end = classes[-1].split('</owl:Class>\n', 1)
    classes[-1] = last + '</owl:Class>\n'

    _refused(tmp_path, head + ''.join(reversed(classes)) + end, 'C1:', str(ncit.MAX_PATH_WORK))


def test_an_association_row_held_twice_fails_the_build(tmp_path: Path) -> None:
    """Given a class that states the same association to the same target twice, after another stated once, then the
    build fails naming the concept and the row held twice: a row held twice would be counted twice and skipped by a
    keyset page (26.09d holds none). A role row cannot repeat: each restriction has a place of its own."""
    declared = association('A8', 'x') + association('A9', 'y')
    text = document(declared + klass(CONCEPT, link('A9', TARGET), link('A8', TARGET), link('A8', TARGET)))

    _refused(tmp_path, text, f'{CONCEPT}: states A8 to {TARGET} twice')


def test_a_publish_flag_held_twice_fails_the_build(tmp_path: Path) -> None:
    """Given a class holding P372 twice (`No`, then `Yes`), then the build fails naming the concept: which of the two
    is the value set's flag is not stated (26.09d holds none twice)."""
    text = document(association('P372', 'Publish_Value_Set') + klass(CONCEPT, '<P372>No</P372><P372>Yes</P372>'))

    _refused(tmp_path, text, CONCEPT, 'P372', 'twice')
