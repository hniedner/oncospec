"""The service the web pages' browser tests run against (web/playwright.config.ts): two synthetic releases in a
database of its own, served with the built pages until it is stopped, then dropped.

Usage: python -m tests.web_service <built pages> <port>

It needs the PostgreSQL server and the environment the tests need. The releases hold only what is written here, small
enough to read, and none of it exists in NCIt: `99.02b`, current, with its history file, and `99.01a`, without one.
"""

import itertools
import os
from pathlib import Path
import signal
import sys
import tempfile
from typing import Final
from xml.sax.saxutils import escape

from oncospec import service
from oncospec import store
from tests.ncit_support import DEPRECATED
from tests.ncit_support import NS
from tests.ncit_support import build_document
from tests.ncit_support import declaration
from tests.ncit_support import defining
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import parent
from tests.ncit_support import write_history
from tests.service_support import made_role
from tests.store_support import made_database

CURRENT: Final = '99.02b'
EARLIER: Final = '99.01a'

_LABELS: Final = {
    'P90': 'FULL_SYN',
    'P97': 'DEFINITION',
    'P106': 'Semantic_Type',
    'P108': 'Preferred_Name',
    'P310': 'Concept_Status',
    'P325': 'ALT_DEFINITION',
    'P378': 'Definition Source',
}
_STATUSES: Final = ('Header_Concept', 'Obsolete_Concept', 'Provisional_Concept', 'Retired_Concept')
_LIST: Final = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'

HOSTILE: Final = '<img src=x onerror="document.documentElement.dataset.ran=1"> & <b>bold</b>'
"""A name and a definition that would run as page code if the page wrote them as code."""


def _statuses() -> str:
    """The release's own closed list of statuses, as the release nests it."""
    rest = f'<rdf:rest rdf:resource="{_LIST}nil"/>'
    for status in reversed(_STATUSES):
        held = f'<rdf:type rdf:resource="{_LIST}List"/><rdf:first>{status}</rdf:first>{rest}'
        rest = f'<rdf:rest><rdf:Description>{held}</rdf:Description></rdf:rest>'
    listed = rest.removeprefix('<rdf:rest>').removesuffix('</rdf:rest>')
    return (
        f'<rdfs:Datatype rdf:about="{NS}Concept_Status-enum"><owl:equivalentClass><rdfs:Datatype><owl:oneOf>{listed}'
        '</owl:oneOf></rdfs:Datatype></owl:equivalentClass></rdfs:Datatype>\n'
    )


def _concept(code: str, name: str | None, *edges: str, synonyms: tuple[str, ...] = (), extra: str = '') -> str:
    named = '' if name is None else f'<P108>{escape(name)}</P108><P90>{escape(name)}</P90>'
    held = ''.join(f'<P90>{escape(synonym)}</P90>' for synonym in synonyms)
    return klass(code, *edges, '<P106>Neoplastic Process</P106>', named, held, extra)


def _definition(code: str, prop: str, text: str, source: str) -> str:
    """The axiom that names the source of one of the concept's definitions."""
    return (
        f'<owl:Axiom><owl:annotatedSource rdf:resource="{NS}{code}"/><owl:annotatedProperty rdf:resource="{NS}{prop}"/>'
        f'<owl:annotatedTarget>{escape(text)}</owl:annotatedTarget><P378>{source}</P378></owl:Axiom>\n'
    )


def _status(status: str) -> str:
    return f'<P310>{status}</P310>'


_TEXTS: Final = (
    ('P97', 'A small round cell tumor of bone or soft tissue.', 'NCI'),
    ('P325', 'A type of cancer that forms in bone or soft tissue.', 'NCI-GLOSS'),
    ('P325', 'A malignant neoplasm of the bone.', 'NICHD'),
)
# C10 Disorder > C11 Neoplasm > C12 Neoplasm by Category > C13 Malignant Neoplasm > C14 Sarcoma > C15 Ewing Sarcoma.
# C14 is below C16 too, C15 below C17 too: C15 has two parents and three paths. C21 was merged into C14 and retired.
# C15 holds one synonym twice, as a release does where two sources give the same words.
_WALK: Final = ''.join(
    (
        _concept('C10', 'Disorder'),
        _concept('C9', 'Anatomy'),
        _concept('C20', 'Retired Concept', extra=_status('Header_Concept')),
        _concept('C11', 'Neoplasm', parent('C10')),
        _concept('C12', 'Neoplasm by Category', parent('C11'), extra=_status('Header_Concept')),
        _concept('C13', 'Malignant Neoplasm', parent('C12')),
        _concept('C14', 'Sarcoma', defining('C13'), defining('C16'), extra='<P97>A malignant connective tumor.</P97>'),
        _concept(
            *('C15', 'Ewing Sarcoma', defining('C14'), defining('C17')),
            synonyms=("Ewing's Tumor", 'Ewing Tumor', 'Ewing Tumor'),
            extra=''.join(f'<{prop}>{text}</{prop}>' for prop, text, _ in _TEXTS),
        ),
        *(_definition('C15', prop, text, source) for prop, text, source in _TEXTS),
        _concept('C16', 'Soft Tissue Neoplasm', parent('C11')),
        _concept('C17', 'Small Cell Tumor', parent('C12')),
        _concept('C18', 'Bone Ewing Sarcoma', defining('C15')),
        _concept('C19', 'Skin Ewing Sarcoma', defining('C15')),
    )
)
_SPECIAL: Final = ''.join(
    (
        _concept('C21', 'Old Sarcoma', parent('C20'), extra=_status('Retired_Concept') + DEPRECATED),
        _concept('C23', 'Obsolete Tumor', parent('C11'), extra=_status('Obsolete_Concept')),
        _concept('C24', 'Unmarked Old Tumor', parent('C20'), extra=DEPRECATED),
        _concept('C25', HOSTILE, parent('C11'), extra=f'<P97>{escape(HOSTILE)}</P97>'),
        _concept('C26', None, parent('C11')),
        _concept('C27', 'Two Marks', parent('C11'), extra=_status('Header_Concept') + _status('Provisional_Concept')),
        # Retired: merged into C14 twice, merged into the obsolete C23, and split into C18 and C19.
        *(
            _concept(code, name, parent('C26'), extra=_status('Retired_Concept') + DEPRECATED)
            for code, name in (('C28', 'Twice Merged'), ('C29', 'Merged Into Obsolete'), ('C30', 'Split Up'))
        ),
    )
)


def _many_paths() -> str:
    """C100 "Crossroads", with 128 paths: seven layers of two concepts, each below both of the layer above."""
    layers = [('C10',), *((f'C{101 + 2 * at}', f'C{102 + 2 * at}') for at in range(7))]
    crossing = [
        _concept(code, f'Way {code[1:]}', *map(parent, above))
        for above, layer in itertools.pairwise(layers)
        for code in layer
    ]
    return ''.join((*crossing, _concept('C100', 'Crossroads', *map(parent, layers[-1]))))


HISTORY: Final = (
    'C14|create|12-Aug-03|null',
    'C14|merge|31-Aug-26|C14',
    'C15|create|12-Aug-03|null',
    'C19|create|12-Aug-03|null',
    'C19|split|05-May-20|C18',
    'C21|create|12-Aug-03|null',
    'C21|merge|31-Aug-26|C14',
    'C21|retire|31-Aug-26|C13',
    'C24|create|12-Aug-03|null',
    'C24|retire|10-Jan-05|C13',
    'C28|merge|24-May-17|C14',
    'C28|merge|30-May-17|C14',
    'C28|retire|30-May-17|C13',
    'C29|merge|30-May-17|C23',
    'C30|split|05-May-20|C18',
    'C30|split|05-May-20|C19',
    'C30|retire|05-May-20|C13',
    'C22|create|10-Jan-05|null',
    'C22|merge|29-Jun-06|C15',
    'C22|merge|29-Jun-06|C14',
)
"""C22 is known to the history file alone, and merged into two concepts. C14 has the row of the concept that remains
after a merge. A retire names the old superconcept, which replaces nothing. C16 has no row."""


def release(version: str, body: str) -> str:
    declared = ''.join(declaration('owl:AnnotationProperty', code, label) for code, label in _LABELS.items())
    return document(_statuses() + declared + body, version=version)


def build_releases(directory: Path) -> tuple[Path, Path]:
    """The state directories of the earlier and of the current release."""
    earlier, current = directory / 'earlier', directory / 'current'
    earlier.mkdir()
    current.mkdir()
    history = write_history(current, *HISTORY, version=CURRENT)
    whole = _WALK + _SPECIAL + _many_paths()
    return (
        build_document(earlier, release(EARLIER, _WALK)),
        build_document(current, release(CURRENT, whole), history=history),
    )


def _stop(_signal: int, _frame: object) -> None:
    """Playwright's stop: the database is dropped on the way out."""
    sys.exit(0)


def main(pages: str, port: str) -> None:
    _ = signal.signal(signal.SIGTERM, _stop)
    with tempfile.TemporaryDirectory() as directory, made_database() as database:
        os.environ['PGDATABASE'] = database.name
        with made_role(database) as reader:
            os.environ['ONCOSPEC_READER_USER'], os.environ['ONCOSPEC_READER_PASSWORD'] = reader.user, reader.password
            states = build_releases(Path(directory))
            for state in states:
                database.run(lambda connection, state=state: store.load(connection, state))
            database.run(lambda connection: store.activate(connection, 'ncit', CURRENT))
            service.serve('127.0.0.1', int(port), Path(pages))


if __name__ == '__main__':
    main(*sys.argv[1:])
