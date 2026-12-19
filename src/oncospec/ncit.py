"""Build an NCIt content state from a published NCIt OWL release file (RDF/XML as the OWL API writes it).

`build(source, state_dir)` writes into a new directory:

- `concepts.jsonl`: one JSON object per top-level `owl:Class`, in code order;
- `release.json`: the release's version, date, annotation properties and its list of concept statuses;
- `manifest.json`: the terminology and version, the source file's name, size and SHA-256, and the SHA-256 of each
  file above.

It fails with `BuildError` rather than drop or invent content: every element and attribute inside a class or an axiom
is either served, deliberately ignored (the class expressions and links, served from milestone 0.3) or refused.
"""

from dataclasses import dataclass
from dataclasses import field
import hashlib
import json
import re
from typing import TYPE_CHECKING

from defusedxml import ElementTree

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path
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
# Class expressions and links, served from milestone 0.3 (hierarchy, roles, associations): ignored here.
_IGNORED = frozenset({f'{_RDFS}subClassOf', f'{_OWL}equivalentClass', f'{_OWL}disjointWith'})
_AXIOM_PARTS = {_SOURCE: frozenset({_RESOURCE}), _PROPERTY: frozenset({_RESOURCE}), _TARGET: frozenset({_DATATYPE})}
_P = re.compile(re.escape(_THESAURUS) + r'(P\d+)')
_A = re.compile(re.escape(_THESAURUS) + r'A\d+')
_CONCEPT = re.compile(r'C\d+')
_CODE = f'{_THESAURUS}NHC0'
_STATUS = 'P310'


class BuildError(Exception):
    """The source cannot be built faithfully; the message says why and where."""


@dataclass
class _Annotation:
    code: str
    type: str
    value: str
    axioms: list[list[dict[str, str]]] = field(default_factory=list)

    def as_json(self) -> dict[str, object]:
        entry: dict[str, object] = {'code': self.code, 'type': self.type, 'value': self.value}
        if self.axioms:
            entry['axioms'] = self.axioms
        return entry


@dataclass
class _Release:
    version: str | None = None
    date: str | None = None
    properties: dict[str, str] = field(default_factory=dict)
    statuses: list[str] | None = None
    concepts: dict[str, list[_Annotation]] = field(default_factory=dict)


def _local(uri: str | None) -> str:
    return (uri or '').removeprefix(NS)


def _top_level(source: Path) -> Iterator[Element]:
    """Each top-level element of the document, whole; the parsed tree is cleared behind it."""
    return _children_of_root(ElementTree.iterparse(source, events=('start', 'end')))


def _children_of_root(events: Iterator[tuple[str, Element]]) -> Iterator[Element]:
    depth = 0
    root: Element | None = None
    for event, element in events:
        depth += 1 if event == 'start' else -1
        if root is None:
            root = element
        elif event == 'end' and depth == 1:
            yield element
            root.clear()


def build(source: Path, state_dir: Path) -> None:
    """Build the content state of `source` into `state_dir`, which must not exist or be empty."""
    if state_dir.exists() and any(state_dir.iterdir()):
        raise BuildError(f'{state_dir} is not empty: a built state is never changed')
    release = _Release()
    for element in _top_level(source):
        reader = _READERS.get(element.tag)
        if reader is None:
            raise BuildError(f'unexpected top-level element {element.tag}')
        reader(element, release)
    if release.version is None:
        raise BuildError(f'{source.name}: the ontology has no owl:versionInfo')
    _write(source, state_dir, release)


def _read_ontology(element: Element, release: _Release) -> None:
    release.version = element.findtext(f'{_OWL}versionInfo')
    release.date = element.findtext(f'{_DC}date')


def _read_property(element: Element, release: _Release) -> None:
    label = element.findtext(f'{_RDFS}label')
    if label is not None:
        release.properties[_local(element.get(_ABOUT))] = label


def _read_datatype(element: Element, release: _Release) -> None:
    if _local(element.get(_ABOUT)) == 'Concept_Status-enum':
        release.statuses = [first.text or '' for first in element.iter(f'{_RDF}first')]


def _read_description(element: Element, _release: _Release) -> None:
    subject = _local(element.get(_ABOUT))
    if _CONCEPT.fullmatch(subject):
        raise BuildError(f'{subject} is described by an rdf:Description, not an owl:Class; it is not served yet')


def _ignore(_element: Element, _release: _Release) -> None:
    """Object properties: served from milestone 0.3, with the roles."""


def _read_class(element: Element, release: _Release) -> None:
    code = element.findtext(_CODE) or _local(element.get(_ABOUT))
    annotations = [_annotation(code, child, release) for child in element]
    release.concepts[code] = [annotation for annotation in annotations if annotation is not None]


def _annotation(code: str, child: Element, release: _Release) -> _Annotation | None:
    if child.tag in _IGNORED or _A.fullmatch(child.tag):
        _expect_attributes(code, child, frozenset({_RESOURCE}))
        return None
    if child.tag in _NAMED:
        prop, kind, allowed = _NAMED[child.tag]
        _expect_attributes(code, child, allowed)
        return _Annotation(prop, kind, child.text or '')
    prop = _p_code(code, child, 'the class')
    if prop == 'NHC0':
        return None
    if prop == _STATUS:
        _check_status(code, child.text or '', release)
    return _Annotation(prop, _label(code, prop, release), child.text or '')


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


def _check_status(code: str, status: str, release: _Release) -> None:
    if release.statuses is None:
        raise BuildError(f'{code}: has status {status!r}, but the release declares no Concept_Status-enum')
    if status not in release.statuses:
        raise BuildError(f'{code}: status {status!r} is not in the release Concept_Status-enum')


def _resource(element: Element, tag: str) -> str:
    part = element.find(tag)
    return '' if part is None else _local(part.get(_RESOURCE))


def _read_axiom(element: Element, release: _Release) -> None:
    code = _resource(element, _SOURCE)
    if code not in release.concepts:
        return  # an axiom on an annotation property, an object property or a description: not concept content
    qualifiers: list[dict[str, str]] = []
    for part in element:
        if part.tag in _AXIOM_PARTS:
            _expect_attributes(code, part, _AXIOM_PARTS[part.tag])
        else:
            prop = _p_code(code, part, 'an axiom')
            qualifiers.append({'code': prop, 'type': _label(code, prop, release), 'value': part.text or ''})
    target = element.findtext(_TARGET)
    _asserted(code, release.concepts[code], _resource(element, _PROPERTY), target).axioms.append(qualifiers)


def _asserted(code: str, annotations: list[_Annotation], prop: str, target: str | None) -> _Annotation:
    for annotation in annotations:
        if annotation.code == prop and annotation.value == target:
            return annotation
    raise BuildError(f'{code}: an axiom on {prop} {target!r}, which the class does not assert')


_READERS: dict[str, Callable[[Element, _Release], None]] = {
    f'{_OWL}Ontology': _read_ontology,
    f'{_OWL}AnnotationProperty': _read_property,
    f'{_OWL}ObjectProperty': _ignore,
    f'{_RDFS}Datatype': _read_datatype,
    f'{_RDF}Description': _read_description,
    f'{_OWL}Class': _read_class,
    f'{_OWL}Axiom': _read_axiom,
}


def _dumps(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def _write(source: Path, state_dir: Path, release: _Release) -> None:
    codes = sorted(release.concepts, key=lambda code: int(code[1:]))
    concepts = (
        _dumps({'code': code, 'annotations': [annotation.as_json() for annotation in release.concepts[code]]})
        for code in codes
    )
    description = {
        'terminology': 'ncit',
        'version': release.version,
        'date': release.date,
        'annotationProperties': release.properties,
        'conceptStatuses': release.statuses,
    }
    files = {'concepts.jsonl': ''.join(line + '\n' for line in concepts), 'release.json': _dumps(description) + '\n'}
    state_dir.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        _ = (state_dir / name).write_text(text, encoding='utf-8')
    manifest = {
        'terminology': 'ncit',
        'version': release.version,
        'source': {'name': source.name, 'bytes': source.stat().st_size, 'sha256': _sha256(source.read_bytes())},
        'files': {name: _sha256(text.encode('utf-8')) for name, text in files.items()},
    }
    _ = (state_dir / 'manifest.json').write_text(_dumps(manifest) + '\n', encoding='utf-8')


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
