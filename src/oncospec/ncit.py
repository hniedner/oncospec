"""Build an NCIt content state from a published NCIt OWL release file (RDF/XML as the OWL API writes it).

`build(source, state_dir)` writes into a new directory:

- `concepts.jsonl`: one JSON object per top-level `owl:Class`, in code order;
- `release.json`: the release's version, date, annotation properties and its list of concept statuses;
- `manifest.json`: its format (`FORMAT`), the terminology and version, the source file's name, size and SHA-256, and
  the SHA-256 of each file above.

Each served value is an entry with the property's `code`, its `type` and its `value`, plus the `rdf:datatype` where
the source writes one. The type of a P-property is its declared label; the four other annotations (`rdfs:label`,
`oboInOwl:hasDbXref`, `owl:deprecated`, `rdfs:comment`) take their local name as type.

An `owl:Axiom` on a concept is attached to the value it annotates, wherever in the file the class stands. An axiom on
a subject the file has already declared as something other than a concept (an annotation or object property, a
datatype, a description) is not concept content and is ignored. Any other axiom is refused.

It fails with `BuildError` rather than drop or invent content: every element, attribute and text inside a class or an
axiom is either served, deliberately ignored (the class expressions and links, served from milestone 0.3) or refused.
The state is written into a temporary sibling directory and renamed into place, so a failed build leaves nothing.
"""

from dataclasses import dataclass
from dataclasses import field
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
from typing import TYPE_CHECKING
from xml.etree.ElementTree import ParseError

from defusedxml import DefusedXmlException
from defusedxml import ElementTree

from oncospec import contract

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterable
    from collections.abc import Iterator
    from typing import BinaryIO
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
# Top-level elements that declare a subject other than a concept; an axiom on one of them is ignored.
_DECLARING = {
    f'{_OWL}AnnotationProperty': 'owl:AnnotationProperty',
    f'{_OWL}ObjectProperty': 'owl:ObjectProperty',
    f'{_RDFS}Datatype': 'rdfs:Datatype',
    f'{_RDF}Description': 'rdf:Description',
}
# Format 2's files beside concepts and release (stub: written empty until the class expressions are read).
_DERIVED = ('parents.jsonl', 'roles.jsonl', 'associations.jsonl', 'closure.jsonl', 'names.jsonl')
_P = re.compile(re.escape(_THESAURUS) + r'(P\d+)')
_A = re.compile(re.escape(_THESAURUS) + r'A\d+')
_CONCEPT = re.compile(r'C\d+')
_CODE = f'{_THESAURUS}NHC0'
_STATUS = 'P310'
_BOOLEAN = 'http://www.w3.org/2001/XMLSchema#boolean'
FORMAT = 2
"""The manifest format this builder writes; a loader names the formats it reads."""


class BuildError(Exception):
    """The source cannot be built faithfully; the message says why and where."""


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
    version: str | None = None
    date: str | None = None
    properties: dict[str, str] = field(default_factory=dict)
    statuses: list[str] | None = None
    concepts: dict[str, list[_Annotation]] = field(default_factory=dict)
    subjects: set[str] = field(default_factory=set)
    pending: list[_Axiom] = field(default_factory=list)


def _entry(code: str, kind: str, value: str, datatype: str | None) -> dict[str, str]:
    entry = {'code': code, 'type': kind, 'value': value}
    if datatype is not None:
        entry['datatype'] = datatype
    return entry


def _local(uri: str | None) -> str:
    return (uri or '').removeprefix(NS)


def _concept_code(iri: str | None) -> str | None:
    """The code of a concept IRI (the namespace, C and digits), else None."""
    if iri is None or not iri.startswith(NS):
        return None
    code = iri.removeprefix(NS)
    return code if _CONCEPT.fullmatch(code) else None


def build(source: Path, state_dir: Path) -> None:
    """Build the content state of `source` into `state_dir`, which must not exist or be an empty directory."""
    if state_dir.exists() and not state_dir.is_dir():
        raise BuildError(f'{state_dir} is not a directory')
    if state_dir.exists() and any(state_dir.iterdir()):
        raise BuildError(f'{state_dir} is not empty: a built state is never changed')
    release, read = _read_source(source)
    if not (release.version or '').strip():
        raise BuildError(f'{source.name}: the ontology has no owl:versionInfo')
    for axiom in release.pending:
        _attach(axiom, release)
    _write(state_dir, release, read)


def _read_source(source: Path) -> tuple[_Release, dict[str, object]]:
    """The release, and the source's name, size and SHA-256 as read: one open file, parsed, then hashed."""
    try:
        with source.open('rb') as handle:
            release = _read(handle)
            _ = handle.seek(0)
            digest = hashlib.file_digest(handle, 'sha256').hexdigest()
            return release, {'name': source.name, 'bytes': handle.tell(), 'sha256': digest}
    except OSError as error:
        raise BuildError(f'{source}: {error.strerror}') from error
    except (ParseError, DefusedXmlException) as error:
        raise BuildError(f'{source.name}: not a well-formed release file: {error}') from error


def _read(handle: BinaryIO) -> _Release:
    release = _Release()
    for element in _top_level(handle):
        reader = _READERS.get(element.tag)
        if reader is None:
            raise BuildError(f'unexpected top-level element {element.tag}')
        if element.tag in _DECLARING:
            about = element.get(_ABOUT)
            if about is None:
                raise BuildError(f'a top-level {_DECLARING[element.tag]} without rdf:about: its subject is unnamed')
            release.subjects.add(about)
        reader(element, release)
    return release


def _top_level(handle: BinaryIO) -> Iterator[Element]:
    """Each top-level element of the document, whole; the parsed tree is cleared behind it."""
    return _children_of_root(ElementTree.iterparse(handle, events=('start', 'end')))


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
    release.version = element.findtext(f'{_OWL}versionInfo')
    release.date = element.findtext(f'{_DC}date')


def _read_property(element: Element, release: _Release) -> None:
    label = element.findtext(f'{_RDFS}label')
    if label is not None:
        release.properties[_local(element.get(_ABOUT))] = label


def _read_datatype(element: Element, release: _Release) -> None:
    if _local(element.get(_ABOUT)) == 'Concept_Status-enum':
        release.statuses = [first.text or '' for first in element.iter(f'{_RDF}first')]
        unlisted = sorted(set(release.statuses) - set(contract.enum('ConceptStatus')))
        if unlisted:
            raise BuildError(
                f'the release Concept_Status-enum lists {", ".join(map(repr, unlisted))}, which the contract'
                + "'s ConceptStatus does not: add it to spec/openapi.yaml first"
            )


def _read_description(element: Element, _release: _Release) -> None:
    subject = _local(element.get(_ABOUT))
    if _CONCEPT.fullmatch(subject):
        raise BuildError(f'{subject} is described by an rdf:Description, not an owl:Class; it is not served yet')


def _ignore(_element: Element, _release: _Release) -> None:
    """Object properties: served from milestone 0.3, with the roles."""


def _read_class(element: Element, release: _Release) -> None:
    about = element.get(_ABOUT)
    code = _concept_code(about)
    if code is None:
        named = element.findtext(_CODE)
        raise BuildError(f'{named}: an owl:Class about {about!r}, which is not {NS} followed by a concept code')
    _expect_attributes(code, element, frozenset({_ABOUT}))
    codes = [_text(code, nhc0) for nhc0 in element.findall(_CODE)]
    if codes != [code]:
        raise BuildError(f'{code}: NHC0 is {codes}, not exactly the code of rdf:about')
    if code in release.concepts:
        raise BuildError(f'{code}: an owl:Class with this code twice')
    _no_text(code, element)
    annotations = [_annotation(code, child, release) for child in element]
    release.concepts[code] = [annotation for annotation in annotations if annotation is not None]


def _annotation(code: str, child: Element, release: _Release) -> _Annotation | None:
    if _ignored(code, child):
        return None
    if child.tag in _NAMED:
        prop, kind, allowed = _NAMED[child.tag]
        _expect_attributes(code, child, allowed)
        return _check_deprecated(code, _Annotation(prop, kind, _text(code, child), child.get(_DATATYPE)))
    prop = _p_code(code, child, 'the class')
    if prop == 'NHC0':
        return None
    value = _text(code, child)
    if prop == _STATUS:
        _check_status(code, value, release)
    return _Annotation(prop, _label(code, prop, release), value, child.get(_DATATYPE))


def _ignored(code: str, child: Element) -> bool:
    """Whether `child` is a class expression or link, which holds a resource or elements but no text of its own."""
    if child.tag not in _IGNORED and not _A.fullmatch(child.tag):
        return False
    _expect_attributes(code, child, frozenset({_RESOURCE}))
    if (child.text or '').strip():
        raise BuildError(f'{code}: text inside {child.tag}, which is not served yet')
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
    axiom = _Axiom(code, _local(prop.get(_RESOURCE)), _text(code, target), entries)
    if code in release.concepts:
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
    f'{_OWL}ObjectProperty': _ignore,
    f'{_RDFS}Datatype': _read_datatype,
    f'{_RDF}Description': _read_description,
    f'{_OWL}Class': _read_class,
    f'{_OWL}Axiom': _read_axiom,
}


def _json_line(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8')


def _write(state_dir: Path, release: _Release, source: dict[str, object]) -> None:
    codes = sorted(release.concepts, key=lambda code: int(code[1:]))
    concepts = (
        _json_line({'code': code, 'annotations': [annotation.as_json() for annotation in release.concepts[code]]})
        for code in codes
    )
    description = {
        'terminology': 'ncit',
        'version': release.version,
        'date': release.date,
        'annotationProperties': release.properties,
        'conceptStatuses': release.statuses,
    }
    state_dir.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=f'.{state_dir.name}.', dir=state_dir.parent))
    try:
        files = {
            'concepts.jsonl': _write_lines(temporary / 'concepts.jsonl', concepts),
            'release.json': _write_lines(temporary / 'release.json', [_json_line(description)]),
            **{name: _write_lines(temporary / name, []) for name in _DERIVED},
        }
        manifest = {
            'format': FORMAT,
            'terminology': 'ncit',
            'version': release.version,
            'source': source,
            'files': files,
        }
        _ = _write_lines(temporary / 'manifest.json', [_json_line(manifest)])
        _ = temporary.replace(state_dir)
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def _write_lines(path: Path, lines: Iterable[bytes]) -> str:
    """Write `lines` to a new file at `path`; the SHA-256 of the bytes written."""
    digest = hashlib.sha256()
    with path.open('xb') as file:
        for line in lines:
            _ = file.write(line)
            digest.update(line)
    return digest.hexdigest()
