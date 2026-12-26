"""Build an NCIt content state from a published NCIt OWL release file (RDF/XML as the OWL API writes it).

`build(source, state_dir, history=...)` writes a format-3 state (`FORMAT`) into a new directory:

- `concepts.jsonl`: one JSON object per top-level `owl:Class`, in code order, with its annotations;
- `parents.jsonl`: one row per parent edge, `defining` true for a named class inside the class's
  `owl:equivalentClass` intersection and false for an `rdfs:subClassOf` a named class;
- `roles.jsonl`: one row per `owl:Restriction` (an R-code with `owl:someValuesFrom` a concept), with the top element
  it stands in, that element's number in the class, and its nesting of intersections and unions, at most
  `_MAX_NESTING` deep;
- `associations.jsonl`: one row per A-property that links the class to a concept;
- `kinds.jsonl`: one row per declared kind, roles (`owl:ObjectProperty`, R-codes) then associations (A-coded
  `owl:AnnotationProperty`), each by number, with its code, type and `rdfs:label` where it has one;
- `history.jsonl`: the rows of the release's `subset_cumulative_history_<v>.zip` (`oncospec.ncit_history`), empty for
  a release built without one;
- `closure.jsonl`: every (ancestor, descendant, depth) over both kinds of parent edge, depth the fewest edges;
- `names.jsonl`: one row per preferred name (P108) and synonym (P90), with its position among the concept's
  annotations and its words (`oncospec.words.words`);
- `release.json`: the release's version, date, annotation properties, its list of concept statuses, the subjects it
  describes without declaring them, and the semantic types outside its `Semantic_Type-enum`;
- `manifest.json`: its format, the terminology and version, the source file's name, size and SHA-256, the history
  file's (or the name of the one the release lacks), and the SHA-256 of each file above.

Each served value is an entry with the property's `code`, its `type` and its `value`, plus the `rdf:datatype` where
the source writes one; NHC0 is one too. The type is the label the release declares for the property (a P-property
must be declared); the five others (`rdfs:label`, `oboInOwl:hasDbXref`, `owl:deprecated`, `rdfs:comment`, NHC0) take
their local name where the release declares none. A declaration with two labels fails the build. Every role and
association a class uses must be declared as one; their labels are in `kinds.jsonl`.

Bounds, past which the build fails: `MAX_KINDS` declared kinds (A6's list is never cut); codes of `MAX_CODE_LENGTH`
characters and place numbers of `MAX_PLACE_NUMBER` (no A5 cursor passes the contract's length; the version's bound
and the release's other checks are in `oncospec.ncit_release`); `MAX_PATH_WORK` concepts on one concept's paths
(`oncospec.ncit_parents`; A4's paths) and `MAX_CLOSURE` rows of the closure.

An `owl:Axiom` on a concept is attached to the value it annotates, wherever in the file the class stands. An axiom on
a subject the file has already declared as something other than a concept (an annotation or object property, a
datatype) is not concept content and is ignored; one on a subject only described (`rdf:Description`) is counted in the
release's record. Any other axiom is refused.

It fails with `BuildError` rather than drop or invent content: every element, attribute and text inside a class or an
axiom is either served, deliberately ignored (`owl:disjointWith`, which no operation reads) or refused. A cycle of
parents fails the build, and so does a source that is not a regular file in UTF-8 without a document type declaration
(`oncospec.sources`). The state is written into a temporary sibling directory and renamed into place, so a failed
build leaves nothing.
"""

from dataclasses import dataclass
from dataclasses import field
import re
from typing import TYPE_CHECKING
from typing import cast

from oncospec import contract
from oncospec import ncit_history
from oncospec import ncit_parents
from oncospec import ncit_release
from oncospec import sources
from oncospec.ncit_parents import number
from oncospec.sources import quoted
from oncospec.states import BuildError
from oncospec.states import check_target
from oncospec.states import json_line
from oncospec.states import publishing
from oncospec.states import write_lines
from oncospec.words import words

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path
    from typing import IO
    from xml.etree.ElementTree import Element

NS = 'http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#'
_OWL = '{http://www.w3.org/2002/07/owl#}'
_RDF = '{http://www.w3.org/1999/02/22-rdf-syntax-ns#}'
_RDFS = '{http://www.w3.org/2000/01/rdf-schema#}'
_DC = '{http://purl.org/dc/elements/1.1/}'
_OBO = '{http://www.geneontology.org/formats/oboInOwl#}'
_THESAURUS = '{' + NS + '}'

_ABOUT = f'{_RDF}about'
_RESOURCE = f'{_RDF}resource'
_DATATYPE = f'{_RDF}datatype'
_SOURCE = f'{_OWL}annotatedSource'
_PROPERTY = f'{_OWL}annotatedProperty'
_TARGET = f'{_OWL}annotatedTarget'

# Class children served besides the P-elements: (code, type, attributes allowed).
_NAMED: dict[str, tuple[str, str, frozenset[str]]] = {
    f'{_RDFS}label': ('rdfs:label', 'label', frozenset()),
    f'{_OBO}hasDbXref': ('oboInOwl:hasDbXref', 'hasDbXref', frozenset()),
    f'{_OWL}deprecated': ('owl:deprecated', 'deprecated', frozenset({_DATATYPE})),
    f'{_RDFS}comment': ('rdfs:comment', 'comment', frozenset()),
}
# Each non-P entry's code, and the key the release's declaration of its property is read under.
_IRIS = {code: tag.lstrip('{').replace('}', '') for tag, (code, _, _) in _NAMED.items()} | {'NHC0': 'NHC0'}
_SUBCLASS = f'{_RDFS}subClassOf'
_EQUIVALENT = f'{_OWL}equivalentClass'
_TOPS = {_SUBCLASS: 'subClassOf', _EQUIVALENT: 'equivalentClass'}
_OPERATORS = {f'{_OWL}intersectionOf': 'intersectionOf', f'{_OWL}unionOf': 'unionOf'}
_RESTRICTION = f'{_OWL}Restriction'
_ON_PROPERTY = f'{_OWL}onProperty'
_SOME_VALUES = f'{_OWL}someValuesFrom'
_PARSE_TYPE = f'{_RDF}parseType'
_NAMED_MEMBER = f'{_RDF}Description'
_MAX_NESTING = 3  # the deepest class operators between a top element and a restriction in 26.09d
# The one class link no operation reads: ignored, holding a resource and no text.
_IGNORED = frozenset({f'{_OWL}disjointWith'})
_AXIOM_PARTS = {_SOURCE: frozenset({_RESOURCE}), _PROPERTY: frozenset({_RESOURCE}), _TARGET: frozenset({_DATATYPE})}
# Top-level elements that declare a subject other than a concept; an axiom on one of them is ignored.
_DECLARING = {
    f'{_OWL}AnnotationProperty': 'owl:AnnotationProperty',
    f'{_OWL}ObjectProperty': 'owl:ObjectProperty',
    f'{_RDFS}Datatype': 'rdfs:Datatype',
    f'{_RDF}Description': 'rdf:Description',
}
_R = re.compile(re.escape(NS) + r'(R\d+)')
_P = re.compile(re.escape(_THESAURUS) + r'(P\d+)')
_A = re.compile(re.escape(_THESAURUS) + r'A\d+')
_CONCEPT = re.compile(r'C[1-9]\d*')  # A4 orders by length, then characters: the number, only without leading zeros
_CODE = f'{_THESAURUS}NHC0'
_STATUS = 'P310'
_SEMANTIC_TYPE = 'P106'
_NAMES = frozenset({'P108', 'P90'})  # the preferred name and the synonyms: one names row each
_BOOLEAN = 'http://www.w3.org/2001/XMLSchema#boolean'
FORMAT = 3
"""The manifest format this builder writes; a loader names the formats it reads."""
MAX_KINDS = 1000
"""The most kinds (roles and associations) a release may declare; past it the build fails, so A6 never cuts its list."""
MAX_CODE_LENGTH = 10
"""The longest concept, role or association code a build accepts, so no A5 cursor passes the contract's maxLength."""
MAX_PLACE_NUMBER = 9999
"""The largest `expression` and `member` number of a role's place a build accepts, for the same reason."""
MAX_PATH_WORK = 300_000
"""The largest sum of the lengths of one concept's paths up to a root (the work of A4's paths for it; 28,481 at most in
26.09d); past it the build fails, so no release can make one request do more."""
MAX_CLOSURE = 16_000_000
"""The most rows the closure may hold (about ten times 26.09d's 1,640,321); past it the build fails while it computes
them."""
_PROPERTIES = frozenset({f'{_OWL}AnnotationProperty', f'{_OWL}ObjectProperty'})
_KIND_CODE = re.compile(contract.pattern('kind'))
_BOUNDED_CONCEPT = re.compile(rf'C[1-9]\d{{0,{MAX_CODE_LENGTH - 2}}}')
_KIND = {'role': re.compile(re.escape(NS) + r'(R\d+)'), 'association': re.compile(re.escape(NS) + r'(A\d+)')}


@dataclass
class _Annotation:
    code: str
    type: str
    value: str
    datatype: str | None
    axioms: list[list[dict[str, str]]] = field(default_factory=list)

    def as_json(self) -> dict[str, object]:
        entry: dict[str, object] = dict(_entry(self.code, self.type, self.value, self.datatype))
        if self.axioms:
            entry['axioms'] = self.axioms
        return entry


@dataclass(frozen=True)
class _Axiom:
    code: str
    prop: str
    target: str
    qualifiers: list[dict[str, str]]


@dataclass
class _Release:
    versions: list[str] = field(default_factory=list)
    dates: list[str] = field(default_factory=list)
    properties: dict[str, str] = field(default_factory=dict)
    statuses: list[str] | None = None
    semantic_types: list[str] | None = None
    concepts: dict[str, list[_Annotation]] = field(default_factory=dict)
    parents: dict[str, list[tuple[str, bool]]] = field(default_factory=dict)
    roles: dict[str, list[dict[str, object]]] = field(default_factory=dict)
    associations: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    undeclared: dict[str, dict[str, object]] = field(default_factory=dict)
    subjects: set[str] = field(default_factory=set)
    pending: list[_Axiom] = field(default_factory=list)
    kinds: dict[str, dict[str, str]] = field(default_factory=dict)

    @property
    def version(self) -> str | None:
        return next(iter(self.versions), None)

    @property
    def date(self) -> str | None:
        return next(iter(self.dates), None)


def _entry(code: str, kind: str, value: str, datatype: str | None) -> dict[str, str]:
    entry = {'code': code, 'type': kind, 'value': value}
    if datatype is not None:
        entry['datatype'] = datatype
    return entry


def _local(uri: str | None) -> str:
    return (uri or '').removeprefix(NS)


def _concept_code(iri: str | None) -> str | None:
    """The code of a concept IRI (the namespace, C and digits without a leading zero), else None."""
    if iri is None or not iri.startswith(NS):
        return None
    code = iri.removeprefix(NS)
    if _CONCEPT.fullmatch(code) is None:
        return None
    if len(code) > MAX_CODE_LENGTH:
        raise BuildError(f'{quoted(code)}: a concept code longer than {MAX_CODE_LENGTH} characters')
    return code


def build(source: Path, state_dir: Path, *, history: Path | None) -> None:
    """Build the content state of `source` into `state_dir`, which must not exist or be an empty directory, with
    `history`, the release's `subset_cumulative_history_<v>.zip`, or None for a release built without one."""
    check_target(state_dir)
    release, read = sources.read_xml(source, _read, 'release file')
    version = ncit_release.check_version(source.name, release.versions, release.dates)
    for axiom in release.pending:
        _attach(axiom, release)
    _check_kinds(release)
    for code in release.concepts:
        release.concepts[code] = [_typed(annotation, release) for annotation in release.concepts[code]]
    past = ncit_history.History(file={'absent': ncit_history.file_name(version)})
    if history is not None:
        active = {code for code, annotations in release.concepts.items() if not _deprecated(annotations)}
        concepts = (release.concepts.keys(), active)
        past = ncit_history.history(history, version, release.date, concepts, _BOUNDED_CONCEPT)
    closure = ncit_parents.closure(release.parents, MAX_CLOSURE)
    ncit_parents.check_path_work(release.parents, MAX_PATH_WORK)
    _write(state_dir, release, read, closure, past)


def _read(handle: IO[bytes]) -> _Release:
    release, properties = _Release(), set[str]()
    for element in _top_level(handle):
        reader = _READERS.get(element.tag)
        if reader is None:
            raise BuildError(f'unexpected top-level element {element.tag}')
        if element.tag in _DECLARING:
            _subject(element, release, properties)
        reader(element, release)
    return release


def _subject(element: Element, release: _Release, properties: set[str]) -> None:
    """Note the subject a top-level declaration names; a property declared twice fails the build."""
    about = element.get(_ABOUT)
    if about is None:
        raise BuildError(f'a top-level {_DECLARING[element.tag]} without rdf:about: its subject is unnamed')
    if element.tag in _PROPERTIES:
        if about in properties:
            raise BuildError(f"{_local(about)}: declared twice, so neither declaration is the property's")
        properties.add(about)
    release.subjects.add(about)


def _top_level(handle: IO[bytes]) -> Iterator[Element]:
    """Each top-level element of the document, whole; the parsed tree is cleared behind it."""
    return _children_of_root(sources.events(handle))


def _children_of_root(events: Iterator[tuple[str, Element]]) -> Iterator[Element]:
    depth = 0
    root: Element | None = None
    for event, element in events:
        depth += 1 if event == 'start' else -1
        if root is None:
            if element.tag != f'{_RDF}RDF':
                raise BuildError(f'the document root is {element.tag}, not rdf:RDF')
            root = element
        elif event == 'end' and depth == 1:
            yield element
            root.clear()


def _read_ontology(element: Element, release: _Release) -> None:
    release.versions += [stated.text or '' for stated in element.findall(f'{_OWL}versionInfo')]
    release.dates += [stated.text or '' for stated in element.findall(f'{_DC}date')]


def _read_property(element: Element, release: _Release) -> None:
    label = _one_label(element)
    if label is not None:
        about = _local(element.get(_ABOUT))
        if not about:
            raise BuildError(f'an owl:AnnotationProperty about the empty IRI (rdf:about="") labelled {quoted(label)}')
        release.properties[about] = label
    if _KIND['association'].fullmatch(element.get(_ABOUT) or ''):
        _declare(element, 'association', label, release)


def _read_role(element: Element, release: _Release) -> None:
    """An `owl:ObjectProperty`: a role, whose rdf:about is the namespace and an R-code."""
    if _KIND['role'].fullmatch(element.get(_ABOUT) or '') is None:
        about = quoted(element.get(_ABOUT) or '')
        raise BuildError(f'an owl:ObjectProperty about {about}, which is not {NS} and an R-code')
    _declare(element, 'role', _one_label(element), release)


def _one_label(element: Element) -> str | None:
    """A declaration's rdfs:label, if it has one; two fail the build, since neither is the property's."""
    labels = [label.text or '' for label in element.findall(f'{_RDFS}label')]
    if len(labels) > 1:
        raise BuildError(f'{_local(element.get(_ABOUT))}: declared with {len(labels)} labels (rdfs:label)')
    return labels[0] if labels else None


def _declare(element: Element, kind: str, label: str | None, release: _Release) -> None:
    code = _local(element.get(_ABOUT))
    if len(code) > MAX_CODE_LENGTH:
        raise BuildError(f'{quoted(code)}: a {kind} code longer than {MAX_CODE_LENGTH} characters')
    if not _KIND_CODE.match(code):
        raise BuildError(f'{code}: a {kind} code with a leading zero, which the contract cannot name')
    release.kinds[code] = {'code': code, 'type': kind} | ({} if label is None else {'label': label})
    if len(release.kinds) > MAX_KINDS:
        raise BuildError(f'the release declares more than {MAX_KINDS} roles and associations')


def _deprecated(annotations: list[_Annotation]) -> bool:
    return any(annotation.code == 'owl:deprecated' for annotation in annotations)  # only `true` is ever built


def _check_kinds(release: _Release) -> None:
    """Every role and association a concept uses is declared as one: A5's `kind.type` and A6 never disagree."""
    for kind, rows, column in (('role', release.roles, 'role'), ('association', release.associations, 'association')):
        for code, used in rows.items():
            for row in used:
                declared = release.kinds.get(cast('str', row[column]), {}).get('type')
                if declared != kind:
                    raise BuildError(f'{code}: uses {row[column]} as a {kind}, which the release does not declare')


def _typed(annotation: _Annotation, release: _Release) -> _Annotation:
    """`annotation` typed by the label the release declares for its property, where the property is one of the non-P
    ones (`_NAMED`, NHC0): the local name only where the release declares none (in 26.09d rdfs:label, rdfs:comment
    and owl:deprecated)."""
    if annotation.code not in _IRIS:
        return annotation
    annotation.type = release.properties.get(_IRIS[annotation.code], annotation.type)
    return annotation


def _read_datatype(element: Element, release: _Release) -> None:
    if _local(element.get(_ABOUT)) == 'Semantic_Type-enum':
        release.semantic_types = [first.text or '' for first in element.iter(f'{_RDF}first')]
    if _local(element.get(_ABOUT)) == 'Concept_Status-enum':
        release.statuses = [first.text or '' for first in element.iter(f'{_RDF}first')]
        unlisted = sorted(set(release.statuses) - set(contract.enum('ConceptStatus')))
        if unlisted:
            raise BuildError(
                f'the release Concept_Status-enum lists {", ".join(map(repr, unlisted))}, which the contract'
                + "'s ConceptStatus does not: add it to spec/openapi.yaml first"
            )


def _read_description(element: Element, release: _Release) -> None:
    """A described subject with a concept's IRI but no owl:Class (C210483 in 26.09d) is no concept: it is named in the
    build's record with the number of its annotations and of the axioms on it."""
    code = _concept_code(element.get(_ABOUT))
    if code is None:
        return
    if code in release.concepts or code in release.undeclared:
        raise BuildError(f'{code}: described by an rdf:Description and by another element; its content would be split')
    release.undeclared[code] = {'subject': code, 'annotations': len(element), 'axioms': 0}


def _read_class(element: Element, release: _Release) -> None:
    code = _class_code(element, release)
    _no_text(code, element)
    annotations: list[_Annotation] = []
    parents: list[tuple[str, bool]] = []
    roles: list[dict[str, object]] = []
    associations: list[dict[str, str]] = []
    expressions = 0
    for child in element:
        if child.tag in _TOPS:
            _read_expression(code, child, _Expression(_TOPS[child.tag], expressions, parents, roles))
            expressions += 1
        elif _A.fullmatch(child.tag):
            associations.append(_association(code, child))
        elif (annotation := _annotation(code, child, release)) is not None:
            annotations.append(annotation)
    _check_once(code, annotations, associations)
    release.concepts[code] = annotations
    release.parents[code] = list(dict.fromkeys(parents))
    release.roles[code] = roles
    release.associations[code] = associations


def _check_once(code: str, annotations: list[_Annotation], associations: list[dict[str, str]]) -> None:
    """Refuse what a class may hold once only: an association to one target (a row held twice is counted twice and
    skipped by a keyset page), and P372 (which of two is the value set's flag is not stated). A role row cannot
    repeat: each restriction has a place of its own."""
    links = [(row['association'], row['target']) for row in associations]
    if len(set(links)) < len(links):
        twice = next(link for link in links if links.count(link) > 1)
        raise BuildError(f'{code}: states {twice[0]} to {twice[1]} twice')
    if sum(annotation.code == 'P372' for annotation in annotations) > 1:
        raise BuildError(f'{code}: holds P372 twice, so which is its flag is not stated')


def _class_code(element: Element, release: _Release) -> str:
    """The code of a class not seen before, named alike by its rdf:about and its one NHC0."""
    about = element.get(_ABOUT)
    code = _concept_code(about)
    if code is None:
        named, written = sources.cut(element.findtext(_CODE) or ''), quoted(about or '')
        raise BuildError(f'{named}: an owl:Class about {written}, which is not {NS} followed by a concept code')
    _expect_attributes(code, element, frozenset({_ABOUT}))
    codes = [_text(code, nhc0) for nhc0 in element.findall(_CODE)]
    if codes != [code]:
        raise BuildError(f'{code}: NHC0 is {quoted(str(codes))}, not exactly the code of rdf:about')
    if code in release.concepts:
        raise BuildError(f'{code}: an owl:Class with this code twice')
    if code in release.undeclared:
        raise BuildError(f'{code}: described by an rdf:Description and by an owl:Class; its content would be split')
    return code


@dataclass(frozen=True)
class _Expression:
    """One top element's place in its class and the lists its parents and roles go to."""

    kind: str
    number: int
    parents: list[tuple[str, bool]]
    roles: list[dict[str, object]]


def _read_expression(code: str, top: Element, expression: _Expression) -> None:
    """A parent (`subClassOf` a named class), a restriction, or a class operator; an `equivalentClass` is one
    intersection whose named members are the class's defining parents."""
    if top.tag == _SUBCLASS and _RESOURCE in top.attrib:
        _expect_attributes(code, top, frozenset({_RESOURCE}))
        _no_content(code, top)
        expression.parents.append((_concept_ref(code, top.get(_RESOURCE)), False))
        return
    _expect_attributes(code, top, frozenset())
    _no_text(code, top)
    if len(top) != 1:
        raise BuildError(f'{code}: {top.tag} holds {len(top)} elements, not one class expression')
    (item,) = top
    defining = top.tag == _EQUIVALENT
    if defining and item.tag != f'{_OWL}Class':
        raise BuildError(f'{code}: an owl:equivalentClass holding {item.tag}, not an owl:Class intersection')
    _member(code, item, [], expression, defining=defining)


def _member(
    code: str, item: Element, nesting: list[dict[str, object]], expression: _Expression, *, defining: bool = False
) -> None:
    """A restriction becomes a role row with its place; a class operator is read member by member. A named class
    is allowed only directly in a definition's intersection, where it is a defining parent."""
    if item.tag == _RESTRICTION:
        role, target = _restriction(code, item)
        numbers = [expression.number, *(cast('int', step['member']) for step in nesting)]
        if max(numbers) > MAX_PLACE_NUMBER:
            raise BuildError(f'{code}: a role whose place numbers {numbers} go past {MAX_PLACE_NUMBER}')
        expression.roles.append(
            {
                'code': code,
                'role': role,
                'target': target,
                'in': expression.kind,
                'expression': expression.number,
                'nesting': nesting,
            }
        )
        return
    if item.tag != f'{_OWL}Class':
        raise BuildError(f'{code}: unexpected element {item.tag} in a class expression')
    _operator(code, item, nesting, expression, defining=defining)


def _operator(
    code: str, item: Element, nesting: list[dict[str, object]], expression: _Expression, *, defining: bool
) -> None:
    """An `owl:Class` holding one intersectionOf or unionOf, read member by member, at most `_MAX_NESTING` deep."""
    operator, collection = _collection(code, item, defining=defining)
    for position, member in enumerate(collection):
        if defining and member.tag == _NAMED_MEMBER:
            _expect_attributes(code, member, frozenset({_ABOUT}))
            _no_content(code, member)
            expression.parents.append((_concept_ref(code, member.get(_ABOUT)), True))
            continue
        if len(nesting) == _MAX_NESTING:
            raise BuildError(f'{code}: a class expression nested deeper than {_MAX_NESTING} operators')
        _member(code, member, [*nesting, {'operator': operator, 'member': position}], expression)


def _collection(code: str, item: Element, *, defining: bool) -> tuple[str, Element]:
    """The operator and the collection of an `owl:Class` that holds exactly one; a definition's is an intersection."""
    _expect_attributes(code, item, frozenset())
    _no_text(code, item)
    kinds = [child.tag for child in item]
    if len(kinds) != 1 or kinds[0] not in _OPERATORS:
        raise BuildError(
            f'{code}: an owl:Class holding {", ".join(kinds) or "nothing"}, not one intersectionOf or unionOf'
        )
    (collection,) = item
    operator = _OPERATORS[collection.tag]
    if defining and operator != 'intersectionOf':
        raise BuildError(f'{code}: an owl:equivalentClass holding a {operator}, not an intersection')
    _expect_attributes(code, collection, frozenset({_PARSE_TYPE}))
    _no_text(code, collection)
    return operator, collection


def _restriction(code: str, item: Element) -> tuple[str, str]:
    """The role (an R-code) and target (a concept) of an `owl:Restriction` with `owl:someValuesFrom`."""
    _expect_attributes(code, item, frozenset())
    _no_text(code, item)
    kinds = sorted(child.tag for child in item)
    if kinds != sorted([_ON_PROPERTY, _SOME_VALUES]):
        raise BuildError(f'{code}: an owl:Restriction holding {", ".join(kinds)}; only onProperty and someValuesFrom')
    parts = {child.tag: child for child in item}
    for part in parts.values():
        _expect_attributes(code, part, frozenset({_RESOURCE}))
        _no_content(code, part)
    iri = parts[_ON_PROPERTY].get(_RESOURCE) or ''
    role = _R.fullmatch(iri)
    if role is None:
        raise BuildError(f'{code}: a restriction on {quoted(iri)}, which is not a role (an R-code of the release)')
    return role[1], _concept_ref(code, parts[_SOME_VALUES].get(_RESOURCE))


def _association(code: str, child: Element) -> dict[str, str]:
    _expect_attributes(code, child, frozenset({_RESOURCE}))
    _no_content(code, child)
    return {
        'code': code,
        'association': child.tag.removeprefix(_THESAURUS),
        'target': _concept_ref(code, child.get(_RESOURCE)),
    }


def _concept_ref(code: str, iri: str | None) -> str:
    referred = _concept_code(iri)
    if referred is None:
        raise BuildError(f'{code}: a class expression or link to {quoted(iri or "")}, which is not a concept IRI')
    return referred


def _no_content(code: str, element: Element) -> None:
    """An element that names its resource only: no element and no text inside."""
    if len(element) or (element.text or '').strip():
        raise BuildError(f'{code}: {element.tag} holds content (an element or text); it names its resource only')


def _annotation(code: str, child: Element, release: _Release) -> _Annotation | None:
    if _ignored(code, child):
        return None
    if child.tag in _NAMED:
        prop, kind, allowed = _NAMED[child.tag]
        _expect_attributes(code, child, allowed)
        return _check_deprecated(code, _Annotation(prop, kind, _text(code, child), child.get(_DATATYPE)))
    prop = _p_code(code, child, 'the class')
    if prop == 'NHC0':  # kept as written: the full view drops nothing; `code` is its projection
        return _Annotation(prop, prop, _text(code, child), child.get(_DATATYPE))
    value = _text(code, child)
    _check_value(code, prop, value, release)
    return _Annotation(prop, _label(code, prop, release), value, child.get(_DATATYPE))


def _ignored(code: str, child: Element) -> bool:
    """Whether `child` is a link no operation reads (`owl:disjointWith`), which holds a resource or elements and no
    text anywhere inside."""
    if child.tag not in _IGNORED:
        return False
    _expect_attributes(code, child, frozenset({_RESOURCE}))
    if ''.join(child.itertext()).strip():
        raise BuildError(f'{code}: text inside {child.tag}, which is ignored and would drop it')
    return True


def _text(code: str, element: Element) -> str:
    """The text of a served element, which holds no element of its own."""
    if len(element):
        raise BuildError(f'{code}: {element.tag} holds the element {element[0].tag}; only text is served')
    return element.text or ''


def _no_text(code: str, element: Element) -> None:
    """A class or an axiom holds elements only: text between them would be dropped."""
    if any((text or '').strip() for text in [element.text, *(child.tail for child in element)]):
        raise BuildError(f'{code}: text between the elements of {element.tag}')


def _p_code(code: str, child: Element, where: str) -> str:
    """The code of a P-element (or NHC0) with only the attributes a value may carry; anything else is refused."""
    matched = _P.fullmatch(child.tag)
    if matched is None and child.tag != _CODE:
        raise BuildError(f'{code}: unexpected element {child.tag} in {where}')
    _expect_attributes(code, child, frozenset({_DATATYPE}))
    return matched[1] if matched else 'NHC0'


def _label(code: str, prop: str, release: _Release) -> str:
    if prop not in release.properties:
        raise BuildError(f'{code}: {prop} has no declared annotation property with a label')
    return release.properties[prop]


def _expect_attributes(code: str, child: Element, allowed: frozenset[str]) -> None:
    unexpected = sorted(set(child.attrib) - allowed)
    if unexpected:
        raise BuildError(f'{code}: unexpected attribute {", ".join(unexpected)} on {child.tag}')


def _check_deprecated(code: str, annotation: _Annotation) -> _Annotation:
    """`annotation`, unless it is an `owl:deprecated` other than `true` of the boolean datatype: 26.09d never writes
    another value, and what `false` would mean for a served concept is not established."""
    if annotation.code == 'owl:deprecated' and (annotation.value, annotation.datatype) != ('true', _BOOLEAN):
        raise BuildError(
            f'{code}: owl:deprecated {annotation.value!r} (datatype {annotation.datatype!r}) is refused: only true of '
            + f'{_BOOLEAN} is served, since 26.09d never writes another value and what it would mean for a served '
            + 'concept is not established'
        )
    return annotation


def _check_value(code: str, prop: str, value: str, release: _Release) -> None:
    """A status must be one the release's enum lists."""
    if prop == _STATUS:
        _check_status(code, value, release)


def _check_status(code: str, status: str, release: _Release) -> None:
    if release.statuses is None:
        raise BuildError(f'{code}: has status {status!r}, but the release declares no Concept_Status-enum')
    if status not in release.statuses:
        raise BuildError(f'{code}: status {status!r} is not in the release Concept_Status-enum')


def _read_axiom(element: Element, release: _Release) -> None:
    source, prop, target, qualifiers = _axiom_parts(element)
    iri = source.get(_RESOURCE)
    _expect_attributes(f'an axiom on {iri!r}', element, frozenset())
    code = _concept_code(iri)
    if code is None:
        if iri in release.subjects:
            return
        raise BuildError(f'an axiom on {iri!r}, which is neither a concept nor a subject the file declared before')
    _no_text(code, element)
    _check_parts(code, source, prop, target)
    entries = [_qualifier(code, qualifier, release) for qualifier in qualifiers]
    value = _text(code, target)
    if (datatype := target.get(_DATATYPE)) is not None:  # 26.09d writes none; kept, not dropped
        entries.append(_entry('owl:annotatedTarget', 'annotatedTarget', value, datatype))
    axiom = _Axiom(code, _local(prop.get(_RESOURCE)), value, entries)
    if code in release.concepts or code in release.undeclared:
        _attach(axiom, release)
    else:
        release.pending.append(axiom)  # its class comes later in the file


def _axiom_parts(element: Element) -> tuple[Element, Element, Element, list[Element]]:
    """The source, property and target of an axiom, one of each, and its qualifiers."""
    parts: dict[str, list[Element]] = {tag: [] for tag in _AXIOM_PARTS}
    qualifiers: list[Element] = []
    for child in element:
        parts.get(child.tag, qualifiers).append(child)
    if any(len(found) != 1 for found in parts.values()):
        raise BuildError('an owl:Axiom without exactly one annotatedSource, annotatedProperty and annotatedTarget')
    (source,), (prop,), (target,) = parts.values()
    return source, prop, target, qualifiers


def _check_parts(code: str, source: Element, prop: Element, target: Element) -> None:
    """Each part carries only its attribute; the source and the property name a resource and hold nothing."""
    for part in (source, prop, target):
        _expect_attributes(code, part, _AXIOM_PARTS[part.tag])
    for part in (source, prop):
        text = _text(code, part)
        if text.strip():
            raise BuildError(f'{code}: text {text!r} inside {part.tag}, which names its resource only')


def _qualifier(code: str, qualifier: Element, release: _Release) -> dict[str, str]:
    prop = _p_code(code, qualifier, 'an axiom')
    if prop == 'NHC0':
        raise BuildError(f'{code}: NHC0 in an axiom; it names the class and is not a qualifier')
    return _entry(prop, _label(code, prop, release), _text(code, qualifier), qualifier.get(_DATATYPE))


def _attach(axiom: _Axiom, release: _Release) -> None:
    if axiom.code in release.undeclared:
        undeclared = release.undeclared[axiom.code]
        undeclared['axioms'] = cast('int', undeclared['axioms']) + 1
        return
    if axiom.code not in release.concepts:
        raise BuildError(f'{axiom.code}: an axiom on a concept the release has no owl:Class for')
    for annotation in release.concepts[axiom.code]:
        if annotation.code == axiom.prop and annotation.value == axiom.target:
            annotation.axioms.append(axiom.qualifiers)
            return
    raise BuildError(f'{axiom.code}: an axiom on {axiom.prop} {axiom.target!r}, which the class does not assert')


_READERS: dict[str, Callable[[Element, _Release], None]] = {
    f'{_OWL}Ontology': _read_ontology,
    f'{_OWL}AnnotationProperty': _read_property,
    f'{_OWL}ObjectProperty': _read_role,
    f'{_RDFS}Datatype': _read_datatype,
    f'{_RDF}Description': _read_description,
    f'{_OWL}Class': _read_class,
    f'{_OWL}Axiom': _read_axiom,
}


def _outside_enum(release: _Release, codes: list[str]) -> list[dict[str, str]] | None:
    """The P106 values the release's `Semantic_Type-enum` lacks, by concept; None if it declares no such enum. They are
    served as written: 26.09d itself writes 12, so refusing them would refuse the release."""
    if release.semantic_types is None:
        return None
    listed = set(release.semantic_types)
    return [
        {'code': code, 'value': annotation.value}
        for code in codes
        for annotation in release.concepts[code]
        if annotation.code == _SEMANTIC_TYPE and annotation.value not in listed
    ]


def _write(
    state_dir: Path,
    release: _Release,
    source: dict[str, object],
    closure: list[tuple[str, str, int]],
    past: ncit_history.History,
) -> None:
    codes = sorted(release.concepts, key=number)
    concepts = (
        json_line({'code': code, 'annotations': [annotation.as_json() for annotation in release.concepts[code]]})
        for code in codes
    )
    description = {
        'terminology': 'ncit',
        'version': release.version,
        'date': release.date,
        'annotationProperties': release.properties,
        'conceptStatuses': release.statuses,
        'undeclaredSubjects': [release.undeclared[code] for code in sorted(release.undeclared, key=number)],
        'semanticTypesOutsideEnum': _outside_enum(release, codes),
    } | ({} if past.counts is None else {'history': past.counts})
    kinds = sorted(release.kinds.values(), key=lambda kind: (kind['type'] != 'role', number(kind['code'])))
    lines = {
        'parents.jsonl': (
            json_line({'code': code, 'parent': parent, 'defining': defining})
            for code in codes
            for parent, defining in release.parents[code]
        ),
        'roles.jsonl': (json_line(role) for code in codes for role in release.roles[code]),
        'associations.jsonl': (json_line(link) for code in codes for link in release.associations[code]),
        'kinds.jsonl': (json_line(kind) for kind in kinds),
        'history.jsonl': (json_line(row) for row in past.rows),
        'closure.jsonl': (
            json_line({'ancestor': ancestor, 'descendant': descendant, 'depth': depth})
            for ancestor, descendant, depth in closure
        ),
        'names.jsonl': (
            json_line(
                {
                    'code': code,
                    'kind': annotation.code,
                    'position': position,
                    'text': annotation.value,
                    'words': words(annotation.value),
                }
            )
            for code in codes
            for position, annotation in enumerate(release.concepts[code])
            if annotation.code in _NAMES
        ),
    }
    with publishing(state_dir) as temporary:
        files = {
            'concepts.jsonl': write_lines(temporary / 'concepts.jsonl', concepts),
            'release.json': write_lines(temporary / 'release.json', [json_line(description)]),
            **{name: write_lines(temporary / name, written) for name, written in lines.items()},
        }
        manifest = {
            'format': FORMAT,
            'terminology': 'ncit',
            'version': release.version,
            'source': source,
            'history': past.file,
            'files': files,
        }
        _ = write_lines(temporary / 'manifest.json', [json_line(manifest)])
