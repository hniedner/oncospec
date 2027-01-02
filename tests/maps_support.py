"""Synthetic releases with `Maps_To` rows for the tests of the mappings (A10, #205). Every concept code, target code,
field and term is invented: none is from NCIt, GDC or ICD-O. Built on `ncit_support`."""

from typing import TYPE_CHECKING
from typing import Final
from xml.sax.saxutils import escape

from oncospec import store
from tests.ncit_support import NS
from tests.ncit_support import build_document
from tests.ncit_support import closed_list
from tests.ncit_support import declaration
from tests.ncit_support import document
from tests.ncit_support import klass

if TYPE_CHECKING:
    from pathlib import Path

    import asyncpg

    from tests.store_support import Database

_PROPERTIES: Final = ('P108', 'P90', 'P310', 'P375', 'P393', 'P394', 'P395', 'P396', 'P397')
_QUALIFIERS: Final = ('P393', 'P394', 'P395', 'P396', 'P397')
_STATUSES: Final = closed_list(
    'Concept_Status-enum', 'Deprecated_Concept', 'Header_Concept', 'Obsolete_Concept', 'Retired_Concept'
)


def mapping(  # noqa: PLR0913 - each qualifier a parameter of its own
    term: str,
    *,
    terminology: str | None = 'GDC',
    code: str | None = None,
    version: str | None = None,
    relation: str | None = 'Has Synonym',
    term_type: str | None = 'PT',
) -> tuple[str, dict[str, str]]:
    """One `Maps_To` value with its qualifiers, those that are None left out."""
    stated = (relation, term_type, code, terminology, version)
    return term, {name: value for name, value in zip(_QUALIFIERS, stated, strict=True) if value is not None}


def icdo(term: str, code: str, *, version: str | None = '3.2', **other: str | None) -> tuple[str, dict[str, str]]:
    return mapping(term, terminology='ICDO3', code=code, version=version, **other)


def concept(code: str, name: str, *maps: tuple[str, dict[str, str]], status: str | None = None) -> str:
    """The class `code` named `name` with its `Maps_To` rows, each with the axiom that holds its qualifiers."""
    lines = [f'<P108>{name}</P108>']
    if status is not None:
        lines.append(f'<P310>{status}</P310>')
    terms = dict.fromkeys(term for term, _ in maps)  # the class asserts a value once, however many axioms it has
    lines += [f'<P375>{escape(term)}</P375>' for term in terms]
    axioms = ''.join(
        f'    <owl:Axiom><owl:annotatedSource rdf:resource="{NS}{code}"/>'
        + f'<owl:annotatedProperty rdf:resource="{NS}P375"/><owl:annotatedTarget>{escape(term)}</owl:annotatedTarget>'
        + ''.join(f'<{name}>{escape(value)}</{name}>' for name, value in qualifiers.items())
        + '</owl:Axiom>\n'
        for term, qualifiers in maps
    )
    return klass(code, *lines) + axioms


def release(*concepts: str, version: str = '26.09d') -> str:
    declared = ''.join(declaration('owl:AnnotationProperty', name, name) for name in _PROPERTIES)
    return document(declared + _STATUSES + ''.join(concepts), version=version)


def built_release(directory: Path, *concepts: str, version: str = '26.09d') -> Path:
    directory.mkdir()
    return build_document(directory, release(*concepts, version=version))


def load_maps(database: Database, state_dir: Path, *, version: str = '26.09d') -> list[str]:
    """Load the state and make it current; what the load said."""

    async def load(connection: asyncpg.Connection) -> list[str]:
        said: list[str] = []
        await store.load(connection, state_dir, say=said.append)
        await store.activate(connection, 'ncit', version)
        return said

    return database.run(load)
