"""Synthetic NCIt releases and history files for the tests of the builder (#40): a document holding only what a test
writes, so the declared kinds are exactly the ones it declares, and a `subset_cumulative_history_<v>.zip` of its own.
None of it exists in NCIt."""

from typing import TYPE_CHECKING
from typing import Final
import zipfile

from oncospec.ncit import build

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

NS: Final = 'http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#'
VERSION: Final = '26.09d'
DATE: Final = 'September 28, 2026'
MEMBER: Final = f'subset_cumulative_history_{VERSION}.txt'
DEPRECATED: Final = '<owl:deprecated rdf:datatype="http://www.w3.org/2001/XMLSchema#boolean">true</owl:deprecated>'
_LIST: Final = '<rdf:type rdf:resource="http://www.w3.org/1999/02/22-rdf-syntax-ns#List"/>'
_NIL: Final = '<rdf:rest rdf:resource="http://www.w3.org/1999/02/22-rdf-syntax-ns#nil"/>'


def closed_list(name: str, *values: str) -> str:
    """The datatype `name` listing `values` as the release writes one: each value's rest holds the next."""
    rest, nested = _NIL, ''
    for value in reversed(values):
        nested = f'<rdf:Description>{_LIST}<rdf:first>{value}</rdf:first>{rest}</rdf:Description>'
        rest = f'<rdf:rest>{nested}</rdf:rest>'
    return (
        f'    <rdfs:Datatype rdf:about="{NS}{name}"><owl:equivalentClass><rdfs:Datatype><owl:oneOf>{nested}'
        '</owl:oneOf></rdfs:Datatype></owl:equivalentClass></rdfs:Datatype>\n'
    )


STATUS_LIST: Final = closed_list('Concept_Status-enum', 'Retired_Concept')
"""The release's own list of statuses (the datatype `Concept_Status-enum`), holding `Retired_Concept` alone."""


def document(body: str, *, version: str = VERSION, date: str | None = DATE) -> str:
    """A release of `version`, dated `date` (no `dc:date` for None), holding `body` and nothing else."""
    dated = '' if date is None else f'<dc:date>{date}</dc:date>'
    return (
        f'<?xml version="1.0"?>\n<rdf:RDF xmlns="{NS}"\n'
        '     xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"\n'
        '     xmlns:owl="http://www.w3.org/2002/07/owl#"\n'
        '     xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"\n'
        '     xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'    <owl:Ontology rdf:about="{NS.removesuffix("#")}">{dated}<owl:versionInfo>{version}</owl:versionInfo>'
        f'</owl:Ontology>\n{body}</rdf:RDF>\n'
    )


def declaration(tag: str, about: str, *labels: str, extra: str = '') -> str:
    """A top-level declaration `tag` about `about` (a local name in the namespace, or an IRI), with `labels`."""
    iri = about if '://' in about else f'{NS}{about}'
    written = ''.join(f'<rdfs:label>{label}</rdfs:label>' for label in labels)
    return f'    <{tag} rdf:about="{iri}">{extra}{written}</{tag}>\n'


def role(code: str, *labels: str, extra: str = '') -> str:
    return declaration('owl:ObjectProperty', code, *labels, extra=extra)


def association(code: str, *labels: str) -> str:
    return declaration('owl:AnnotationProperty', code, *labels)


def klass(code: str, *lines: str) -> str:
    body = ''.join(lines)
    return f'    <owl:Class rdf:about="{NS}{code}">{body}<NHC0>{code}</NHC0></owl:Class>\n'


def parent(code: str) -> str:
    return f'<rdfs:subClassOf rdf:resource="{NS}{code}"/>'


def defining(code: str) -> str:
    """A parent edge of the other kind: `code` as a named class of the `owl:equivalentClass` intersection."""
    return (
        '<owl:equivalentClass><owl:Class><owl:intersectionOf rdf:parseType="Collection">'
        f'<rdf:Description rdf:about="{NS}{code}"/>'
        '</owl:intersectionOf></owl:Class></owl:equivalentClass>'
    )


def link(association_code: str, target: str) -> str:
    return f'<{association_code} rdf:resource="{NS}{target}"/>'


def restriction(role_code: str, target: str) -> str:
    return (
        f'<owl:Restriction><owl:onProperty rdf:resource="{NS}{role_code}"/>'
        f'<owl:someValuesFrom rdf:resource="{NS}{target}"/></owl:Restriction>'
    )


def build_document(directory: Path, text: str, *, history: Path | None = None) -> Path:
    """Build `text` into `directory / 'state'`."""
    source = directory / 'source.owl'
    _ = source.write_text(text, encoding='utf-8')
    build(source, directory / 'state', history=history)
    return directory / 'state'


def write_zip(path: Path, members: Iterable[tuple[str, bytes]]) -> Path:
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        for name, data in members:
            archive.writestr(zipfile.ZipInfo(name, date_time=(2026, 9, 29, 10, 0, 0)), data, zipfile.ZIP_DEFLATED, 1)
    return path


def history_bytes(*lines: str) -> bytes:
    """The history file of `lines`, each written `code|action|date|reference` and given the file's six fields."""
    return ''.join('{}||{}|{}|{}|\n'.format(*line.split('|')) for line in lines).encode()


def write_history(
    directory: Path, *lines: str, data: bytes | None = None, member: str | None = None, version: str = VERSION
) -> Path:
    """`subset_cumulative_history_<version>.zip` in `directory`, holding `lines` (see `history_bytes`) or `data`, as
    the member named for `version` unless `member` names another."""
    content = history_bytes(*lines) if data is None else data
    name = f'subset_cumulative_history_{version}'
    return write_zip(directory / f'{name}.zip', [(member or f'{name}.txt', content)])
