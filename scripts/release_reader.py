"""An independent reading of an NCIt release file, for `scripts/compare_release.py` (#85, row 6).

It shares no code with the service, the builder or `scripts/reference_queries.py`: it reads Thesaurus.owl
(OWL/RDF-XML) itself with the standard library's streaming parser, which resolves no external entity and fetches
nothing, and derives from it what each route of M1.1 answers, by the contract (`spec/openapi.yaml`) and
`docs/DECISIONS.md` (D16, D22, D23). Where the contract is silent, the reading is stated where it is made.
"""

from __future__ import annotations

from collections import deque
import dataclasses
import json
import re
from typing import TYPE_CHECKING
from typing import cast
import urllib.parse
import xml.etree.ElementTree as ET

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

RDF = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'
RDFS = 'http://www.w3.org/2000/01/rdf-schema#'
OWL = 'http://www.w3.org/2002/07/owl#'
NCIT = 'http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#'
DC = 'http://purl.org/dc/elements/1.1/'

XML_BASE = '{http://www.w3.org/XML/1998/namespace}base'
ABOUT = f'{{{RDF}}}about'
RESOURCE = f'{{{RDF}}}resource'
DATATYPE = f'{{{RDF}}}datatype'
LOGICAL = {f'{{{RDFS}}}subClassOf': 'subClassOf', f'{{{OWL}}}equivalentClass': 'equivalentClass'}
SKIPPED = f'{{{OWL}}}disjointWith'
OPERATORS = ('intersectionOf', 'unionOf')
NAME, STATUS, DEPRECATED = f'{NCIT}P108', f'{NCIT}P310', f'{OWL}deprecated'
SEMANTIC_TYPE = f'{NCIT}P106'
SYNONYMS, DEFINITIONS = ('P90',), ('P97', 'P325')
EDGES = ('stated', 'defining')
PAGE = 100
CODE = re.compile(r'C[1-9][0-9]*')

type Item = dict[str, object]


@dataclasses.dataclass(frozen=True, slots=True)
class Annotation:
    """One annotation as the file writes it: the property's IRI, the value, the datatype, whether it names an IRI."""

    prop: str
    value: str
    datatype: str | None
    resource: bool = False


@dataclasses.dataclass(frozen=True, slots=True)
class Role:
    """One restriction of a class: its property, its filler and its place (A5's `in`, `expression`, `nesting`)."""

    kind: str
    target: str
    place: str
    expression: int
    nesting: tuple[tuple[str, int], ...]


@dataclasses.dataclass(slots=True)
class Concept:
    """A named class (`owl:Class` with `rdf:about`): its annotations, parent edges, roles and associations."""

    code: str
    annotations: list[Annotation] = dataclasses.field(default_factory=list)
    parents: dict[str, list[str]] = dataclasses.field(default_factory=dict)
    roles: list[Role] = dataclasses.field(default_factory=list)
    associations: list[tuple[str, str]] = dataclasses.field(default_factory=list)


@dataclasses.dataclass(slots=True)
class Release:
    """What the file holds, and the indexes derived once it is read."""

    version: str | None = None
    date: str | None = None
    base: str = ''
    concepts: dict[str, Concept] = dataclasses.field(default_factory=dict)
    labels: dict[str, str] = dataclasses.field(default_factory=dict)
    prefixes: dict[str, str] = dataclasses.field(default_factory=dict)
    axioms: dict[tuple[str, str, str], list[list[Annotation]]] = dataclasses.field(default_factory=dict)
    described: dict[str, list[Annotation]] = dataclasses.field(default_factory=dict)
    skipped: dict[str, int] = dataclasses.field(default_factory=dict)
    children: dict[str, dict[str, list[str]]] = dataclasses.field(default_factory=dict)
    incoming: dict[str, list[tuple[str, Role | str]]] = dataclasses.field(default_factory=dict)
    summaries: dict[str, Item] = dataclasses.field(default_factory=dict)
    association_codes: set[str] = dataclasses.field(default_factory=set)

    def code_of(self, iri: str) -> str:
        """A property's code: the local name in NCIt's namespace, else `prefix:local` by the file's prefixes."""
        namespace, _, local = iri.rpartition('#')
        if f'{namespace}#' == NCIT:
            return local
        prefix = self.prefixes.get(f'{namespace}#')
        return f'{prefix}:{local}' if prefix else iri

    def type_of(self, iri: str) -> str:
        """A property's label (`rdfs:label` of its declaration).

        Reading where the contract is silent: where the file declares no label (`owl:deprecated`), the IRI's local
        name, as the service answers.
        """
        return self.labels.get(iri, local(iri))


def local(iri: str) -> str:
    """The part of an IRI after its `#`: a concept's or a property's code."""
    return iri.rpartition('#')[2]


def tag_iri(tag: str) -> str:
    """ElementTree's `{namespace}local` as the IRI it stands for."""
    namespace, _, name = tag[1:].partition('}')
    return namespace + name


def order(code: str) -> tuple[int, str]:
    """A code's number order: its length, then its characters (the contract's `code` parameter)."""
    return len(code), code


def _annotation(element: ET.Element) -> Annotation:
    resource = element.get(RESOURCE)
    if resource is not None:
        return Annotation(tag_iri(element.tag), resource, None, resource=True)
    return Annotation(tag_iri(element.tag), element.text or '', element.get(DATATYPE))


def _restriction(element: ET.Element, place: str, expression: int, nesting: tuple[tuple[str, int], ...]) -> Role:
    kind = element.find(f'{{{OWL}}}onProperty[@{{{RDF}}}resource]')
    target = element.find(f'{{{OWL}}}someValuesFrom[@{{{RDF}}}resource]')
    if kind is None or target is None:
        raise ValueError('a restriction other than someValuesFrom a named class is not read')
    return Role(local(kind.attrib[RESOURCE]), local(target.attrib[RESOURCE]), place, expression, nesting)


def _roles(element: ET.Element, place: str, expression: int, nesting: tuple[tuple[str, int], ...]) -> Iterator[Role]:
    """Every restriction in a class expression, with the intersections and unions it stands in, outermost first."""
    if element.tag == f'{{{OWL}}}Restriction':
        yield _restriction(element, place, expression, nesting)
        return
    for operator in element:
        name = tag_iri(operator.tag).removeprefix(OWL)
        if name not in OPERATORS:
            raise ValueError(f'a class expression of {name} is not read')
        for member, sub in enumerate(operator):
            yield from _roles(sub, place, expression, (*nesting, (name, member)))


def _defining(element: ET.Element) -> list[str]:
    """The named classes in the intersection an `owl:equivalentClass` holds (the contract's `defining` edge)."""
    members = element.find(f'{{{OWL}}}Class/{{{OWL}}}intersectionOf')
    if members is None:
        return []
    return [local(member.attrib[ABOUT]) for member in members if ABOUT in member.attrib]


def _add_parent(concept: Concept, parent: str, edge: str) -> None:
    edges = {*concept.parents.get(parent, []), edge}
    concept.parents[parent] = sorted(edges, key=EDGES.index)


def _read_logical(concept: Concept, element: ET.Element, place: str, expression: int) -> None:
    """One `rdfs:subClassOf` or `owl:equivalentClass` of a class: its parent edges and its roles.

    Reading where the contract is silent: `expression` numbers the class's `rdfs:subClassOf` and
    `owl:equivalentClass` elements together, in file order, from 0; annotations do not count.
    """
    resource = element.get(RESOURCE)
    if resource is not None:
        _whole(concept, resource, place)
        return
    for sub in element:
        concept.roles.extend(_roles(sub, place, expression, ()))
    for parent in _defining(element) if place == 'equivalentClass' else []:
        _add_parent(concept, parent, 'defining')


def _whole(concept: Concept, resource: str, place: str) -> None:
    """A named class as a whole element: `rdfs:subClassOf` it is the stated parent edge."""
    if place != 'subClassOf':
        raise ValueError('an owl:equivalentClass of a named class is not read')
    _add_parent(concept, local(resource), 'stated')


def _read_class(release: Release, element: ET.Element, about: str) -> None:
    concept = Concept(local(about))
    expression = 0
    for child in element:
        place = LOGICAL.get(child.tag)
        if place is not None:
            _read_logical(concept, child, place, expression)
            expression += 1
        elif child.tag == SKIPPED:
            release.skipped['owl:disjointWith'] = release.skipped.get('owl:disjointWith', 0) + 1
        else:
            concept.annotations.append(_annotation(child))
    release.concepts[concept.code] = concept


def _read_axiom(release: Release, element: ET.Element) -> None:
    """An `owl:Axiom`: the qualifiers on one annotation, keyed by its source, property and value."""
    parts = {f'{{{OWL}}}annotated{name}': name for name in ('Source', 'Property', 'Target')}
    key: dict[str, str] = {}
    qualifiers: list[Annotation] = []
    for child in element:
        name = parts.get(child.tag)
        if name is None:
            qualifiers.append(_annotation(child))
        else:
            resource = child.get(RESOURCE)
            key[name] = child.text or '' if resource is None else urllib.parse.urljoin(release.base, resource)
    source = (local(key['Source']), key['Property'], key['Target'])
    release.axioms.setdefault(source, []).append(qualifiers)


def _read_top(release: Release, element: ET.Element) -> None:
    """One element under `rdf:RDF`."""
    about = element.get(ABOUT)
    if element.tag == f'{{{OWL}}}Axiom':
        _read_axiom(release, element)
    elif element.tag == f'{{{OWL}}}Ontology':
        release.version = element.findtext(f'{{{OWL}}}versionInfo')
        release.date = element.findtext(f'{{{DC}}}date')
    elif about is not None:
        _read_named(release, element, about)


def _read_named(release: Release, element: ET.Element, reference: str) -> None:
    about = urllib.parse.urljoin(release.base, reference)
    label = element.findtext(f'{{{RDFS}}}label')
    if label is not None:
        release.labels[about] = label
    if element.tag == f'{{{OWL}}}Class':
        _read_class(release, element, about)
    elif element.tag == f'{{{RDF}}}Description' and about.startswith(NCIT):
        release.described.setdefault(local(about), []).extend(_annotation(child) for child in element)


@dataclasses.dataclass(slots=True)
class _Stream:
    """The depth of the element being parsed; each element under `rdf:RDF` is read when it ends, then dropped."""

    release: Release
    depth: int = 0
    root: ET.Element | None = None

    def start(self, element: ET.Element) -> None:
        self.depth += 1
        if self.root is None:
            self.root = element
            self.release.base = element.get(XML_BASE, '')

    def end(self, element: ET.Element) -> None:
        self.depth -= 1
        if self.depth == 1 and self.root is not None:
            _read_top(self.release, element)
            self.root.clear()


def read_release(path: Path) -> Release:
    """Read the file once, streaming, and build the indexes the routes are derived from."""
    stream = _Stream(Release())
    # The stdlib parser on purpose (the brief): expat resolves no external entity and fetches nothing.
    for parsed in ET.iterparse(path, events=('start-ns', 'start', 'end')):  # noqa: S314
        event, item = cast('tuple[str, ET.Element | tuple[str, str]]', parsed)
        if isinstance(item, tuple):
            _ = stream.release.prefixes.setdefault(item[1], item[0])
        elif event == 'start':
            stream.start(item)
        else:
            stream.end(item)
    _index(stream.release)
    return stream.release


def _merge_described(release: Release) -> None:
    """Annotations an `rdf:Description` adds to a declared class are the class's; the others name no concept."""
    for code in [code for code in release.described if code in release.concepts]:
        release.concepts[code].annotations.extend(release.described.pop(code))


def _account_for_axioms(release: Release) -> None:
    """An `owl:Axiom` on a concept is read as qualifiers on a text it states; one that is not would be dropped, so it is
    refused. One on anything else (a property's declaration) is in no answer about a concept, and is counted."""
    unread = set(release.axioms)
    for code, concept in release.concepts.items():
        unread.difference_update(_stated(code, concept.annotations))
    for code, described in release.described.items():
        unread.difference_update(_stated(code, described))
    dropped = [key for key in unread if CODE.fullmatch(key[0])]
    if dropped:
        raise ValueError(
            f'an owl:Axiom on an association, or on nothing its concept states, is not read: {min(dropped)}'
        )
    elsewhere = sum(len(axioms) for key, axioms in release.axioms.items() if not CODE.fullmatch(key[0]))
    if elsewhere:
        release.skipped['owl:Axiom on no concept'] = elsewhere


def _stated(code: str, annotations: list[Annotation]) -> Iterator[tuple[str, str, str]]:
    return ((code, a.prop, a.value) for a in annotations if not a.resource)


def _index(release: Release) -> None:
    _merge_described(release)
    _account_for_axioms(release)
    for concept in release.concepts.values():
        links = [annotation for annotation in concept.annotations if annotation.resource]
        concept.associations = [(release.code_of(link.prop), local(link.value)) for link in links]
        for parent, edges in concept.parents.items():
            release.children.setdefault(parent, {})[concept.code] = edges
        for role in concept.roles:
            release.incoming.setdefault(role.target, []).append((concept.code, role))
        for kind, target in concept.associations:
            release.association_codes.add(kind)
            release.incoming.setdefault(target, []).append((concept.code, kind))
        release.summaries[concept.code] = _summary(concept)


def stage(statuses: list[str], *, deprecated: bool) -> str:
    """D45's stage, the furthest the concept has reached, from its P310 values and its `owl:deprecated` mark."""
    if deprecated or 'Retired_Concept' in statuses:
        return 'retired'
    if 'Obsolete_Concept' in statuses:
        return 'obsolete'
    return 'deprecated' if 'Deprecated_Concept' in statuses else 'active'


def _summary(concept: Concept) -> Item:
    """A2's summary: the first P108, every P310 and P106 in file order, `owl:deprecated` true; and D45's `stage`."""
    read = (NAME, STATUS, SEMANTIC_TYPE, DEPRECATED)
    values = {prop: [a.value for a in concept.annotations if a.prop == prop] for prop in read}
    summary: Item = {'code': concept.code}
    if values[NAME]:
        summary['name'] = values[NAME][0]
    if values[STATUS]:
        summary['status'] = values[STATUS]
    if values[SEMANTIC_TYPE]:
        summary['semanticTypes'] = values[SEMANTIC_TYPE]
    deprecated = 'true' in values[DEPRECATED]
    if deprecated:
        summary['deprecated'] = True
    summary['stage'] = stage(values[STATUS], deprecated=deprecated)
    return summary


def item(release: Release, code: str) -> Item:
    """A concept as an A4 item holds it: the summary with `stage`, or only `code` where no concept has it."""
    return dict(release.summaries.get(code, {'code': code}))


def parents(release: Release, code: str) -> dict[str, list[str]]:
    concept = release.concepts.get(code)
    return {} if concept is None else concept.parents


def related(release: Release, edges: dict[str, list[str]]) -> list[Item]:
    """Parents or children: each with its edges and, where a class has it, the number of its own children, by code
    number."""
    return [{**counted(release, code), 'edges': edges[code]} for code in sorted(edges, key=order)]


def counted(release: Release, code: str) -> Item:
    """A concept as a parents, children, top concepts or path item holds it: with `childCount` where a class has it."""
    below = {'childCount': len(release.children.get(code, {}))} if code in release.summaries else {}
    return {**item(release, code), **below}


def top_concepts(release: Release) -> list[Item]:
    """The classes without a parent edge of either kind, by code number."""
    tops = [code for code, concept in release.concepts.items() if not concept.parents]
    return [counted(release, code) for code in sorted(tops, key=order)]


def reached(release: Release, code: str, step: dict[str, dict[str, list[str]]] | None) -> list[Item]:
    """Ancestors (`step` None: up the parents) or descendants (`step` the children): the fewest edges, by depth."""
    depths: dict[str, int] = {code: 0}
    queue = deque([code])
    while queue:
        here = queue.popleft()
        nexts = parents(release, here) if step is None else step.get(here, {})
        for other in nexts:
            if other not in depths:
                depths[other] = depths[here] + 1
                queue.append(other)
    del depths[code]
    ranked = sorted(depths, key=lambda other: (depths[other], *order(other)))
    return [{**item(release, other), 'depth': depths[other]} for other in ranked]


def paths(release: Release, code: str) -> list[list[str]]:
    """Every path from the concept up to a concept without parents: the first through each parent, then the others, both
    step by step by code number."""
    found: list[list[str]] = []
    stack = [[code]]
    while stack:
        path = stack.pop()
        ups = [parent for parent in parents(release, path[-1]) if parent not in path]
        if not ups:
            found.append(path)
        stack.extend([*path, parent] for parent in ups)
    found.sort(key=lambda path: [order(step) for step in path])
    first = {path[1]: path for path in reversed(found) if len(path) > 1}
    return [path for path in found if path in first.values()] + [path for path in found if path not in first.values()]


def path_concepts(release: Release, page: list[list[str]]) -> list[Item]:
    """A paths page's `concepts`: every concept its paths hold, once, by code number."""
    return [counted(release, code) for code in sorted({code for path in page for code in path}, key=order)]


def _role_fields(role: Role) -> Item:
    nesting = [{'operator': operator, 'member': member} for operator, member in role.nesting]
    return {'in': role.place, 'expression': role.expression, 'nesting': nesting}


def relationships(release: Release, code: str) -> list[Item]:
    """A5: the concept's own roles and associations, outgoing and incoming, in the contract's order."""
    concept = release.concepts[code]
    rows: list[tuple[str, str, Role | str]] = [('outgoing', role.target, role) for role in concept.roles]
    rows.extend(('outgoing', target, kind) for kind, target in concept.associations)
    rows.extend(('incoming', subject, link) for subject, link in release.incoming.get(code, []))
    rows.sort(key=lambda row: _relationship_order(*row))
    return [_relationship(release, direction, other, link) for direction, other, link in rows]


def _relationship(release: Release, direction: str, other: str, link: Role | str) -> Item:
    if isinstance(link, Role):
        kind: Item = {'code': link.kind, 'type': 'role'}
        return {'direction': direction, 'kind': kind, 'concept': item(release, other), **_role_fields(link)}
    return {'direction': direction, 'kind': {'code': link, 'type': 'association'}, 'concept': item(release, other)}


def _relationship_order(direction: str, other: str, link: Role | str) -> tuple[object, ...]:
    """Direction (outgoing first), type (roles first), the kind's number, the other's number, then the place."""
    first = (direction != 'outgoing', not isinstance(link, Role))
    if not isinstance(link, Role):
        return (*first, order(link), order(other))
    nesting = json.dumps(_role_fields(link)['nesting'], separators=(',', ':'))
    return (*first, order(link.kind), order(other), link.place, link.expression, nesting)


def entries(release: Release, concept: Concept) -> list[Item]:
    """Every literal annotation of the class as an entry: code, label, value, datatype, the axioms on it."""
    return [_entry(release, concept.code, annotation) for annotation in concept.annotations if not annotation.resource]


def _entry(release: Release, code: str, annotation: Annotation) -> Item:
    entry = _qualifier(release, annotation)
    axioms = release.axioms.get((code, annotation.prop, annotation.value))
    if axioms:
        entry['axioms'] = [[_qualifier(release, qualifier) for qualifier in axiom] for axiom in axioms]
    return entry


def _qualifier(release: Release, annotation: Annotation) -> Item:
    qualifier: Item = {'code': release.code_of(annotation.prop), 'type': release.type_of(annotation.prop)}
    qualifier['value'] = annotation.value
    if annotation.datatype is not None:
        qualifier['datatype'] = annotation.datatype
    return qualifier


def concept_view(release: Release, code: str) -> Item:
    """A2's full view: the summary, and every entry once among `synonyms`, `definitions` and `properties`."""
    concept = release.concepts[code]
    view = dict(release.summaries[code])
    all_entries = entries(release, concept)
    view['synonyms'] = [entry for entry in all_entries if entry['code'] in SYNONYMS]
    view['definitions'] = [entry for entry in all_entries if entry['code'] in DEFINITIONS]
    view['properties'] = [entry for entry in all_entries if entry['code'] not in (*SYNONYMS, *DEFINITIONS)]
    return view


def unknown_codes(release: Release) -> list[str]:
    """Concept codes the file names (a parent, a target, a description) but declares no class of."""
    named = set(release.children) | set(release.incoming) | set(release.described)
    return sorted((code for code in named - set(release.concepts) if CODE.fullmatch(code)), key=order)


def absent_codes(release: Release) -> list[str]:
    """Every code no class has, up to the highest the file names, `unknown_codes` among them."""
    unknown = unknown_codes(release)
    named = [code for code in (*release.concepts, *unknown) if CODE.fullmatch(code)]
    highest = max((int(code[1:]) for code in named), default=0)
    return [code for code in (f'C{number}' for number in range(1, highest + 1)) if code not in release.concepts]
