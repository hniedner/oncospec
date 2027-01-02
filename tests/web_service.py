"""The service the web pages' browser tests run against (web/playwright.config.ts): two synthetic releases and a
registry export in a database of its own, served with the built pages until it is stopped, then dropped.

Usage: python -m tests.web_service <built pages> <port>

It needs the PostgreSQL server and the environment the tests need. The releases hold only what is written here, small
enough to read, and none of it exists in NCIt: `99.02b`, current, with its history file and a search index, and
`99.01a`, without either, which alone is searched by meaning, with the tests' own model (tests/meaning_support.py). Both
declare the same roles and associations; only `99.02b` states any.

Beside them, as the current registry export, the committed caDSR fixture of 1 July 2026 (tests/store_support.py). Its
concepts are NCIt's, which the two releases here do not hold: the registry's routes answer them as absent.
"""

import itertools
import os
from pathlib import Path
import signal
import sys
import tempfile
from typing import Final
from xml.sax.saxutils import escape

from oncospec import search
from oncospec import service
from oncospec import store
from tests.meaning_support import WordModel
from tests.meaning_support import make_index
from tests.ncit_support import DEPRECATED
from tests.ncit_support import NS
from tests.ncit_support import association
from tests.ncit_support import build_document
from tests.ncit_support import declaration
from tests.ncit_support import defining
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import link
from tests.ncit_support import parent
from tests.ncit_support import restriction
from tests.ncit_support import role
from tests.ncit_support import write_history
from tests.service_support import load_registry_state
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
_STATUSES: Final = (
    'Deprecated_Concept',
    'Header_Concept',
    'Obsolete_Concept',
    'Provisional_Concept',
    'Retired_Concept',
)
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


def _concept(
    code: str,
    name: str | None,
    *edges: str,
    synonyms: tuple[str, ...] = (),
    extra: str = '',
    types: tuple[str, ...] = ('Neoplastic Process',),
) -> str:
    named = '' if name is None else f'<P108>{escape(name)}</P108><P90>{escape(name)}</P90>'
    held = ''.join(f'<P90>{escape(synonym)}</P90>' for synonym in synonyms)
    typed = ''.join(f'<P106>{escape(kind)}</P106>' for kind in types)
    return klass(code, *edges, typed, named, held, extra)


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


def _listed() -> str:
    """Task 3 (docs/CONCEPT-PAGE.md): C300's children are filtered by "recurrent", the one found, C301, is opened, and
    its children are filtered again, to C302."""
    return ''.join(
        (
            _concept('C300', 'Listed Sarcoma', parent('C11')),
            _concept('C301', 'Recurrent Listed Sarcoma', parent('C300')),
            _concept('C302', 'Recurrent Soft Tissue Listed Sarcoma', parent('C301')),
            _concept('C303', 'Metastatic Listed Sarcoma', parent('C300')),
            _concept('C304', 'Recurrent Bone Listed Sarcoma', parent('C301')),
            _concept('C305', 'Localized Listed Sarcoma', parent('C300')),
        )
    )


def _large_family() -> str:
    """C400, with two parents and 105 children. C4001 has no name, C4002 no semantic type, C4003 is obsolete and C4004
    retired; C4005 to C4105 are "Member 005" to "Member 105". C4005 has two semantic types; C4101 and C4102, on the
    third page of a table, have the first and the last type by name. C4104, on that page too, has 12 children."""
    family = parent('C400')
    special = {
        'C4005': ('Finding', 'Neoplastic Process'),
        'C4101': ('Anatomical Abnormality',),
        'C4102': ('Virus',),
    }
    return ''.join(
        (
            _concept('C400', 'Large Family', parent('C11'), parent('C16')),
            _concept('C4001', None, family),
            _concept('C4002', 'Typeless Case', family, types=()),
            _concept('C4003', 'Obsolete Case', family, extra=_status('Obsolete_Concept')),
            _concept('C4004', 'Retired Case', family, extra=_status('Retired_Concept') + DEPRECATED),
            *(
                _concept(
                    f'C{4000 + at}',
                    f'Member {at:03}',
                    family,
                    types=special.get(f'C{4000 + at}', ('Neoplastic Process',)),
                )
                for at in range(5, 106)
            ),
            *(_concept(f'C{4200 + at}', f'Grandchild {at:02}', parent('C4104')) for at in range(1, 13)),
        )
    )


def _very_large_family() -> str:
    """C500, with 1,005 children, C5001 to C6005: more than a table holds. C700 has 101 of them as its parents: more
    than a page of the API."""
    return ''.join(
        (
            _concept('C500', 'Very Large Family', parent('C11')),
            *(_concept(f'C{at}', f'Kin {at}', parent('C500')) for at in range(5001, 6006)),
            _concept('C700', 'Many Parents', *(parent(f'C{at}') for at in range(5001, 5102))),
        )
    )


def _searched() -> str:
    """What the search page needs beyond the concepts above, below C6000, a child no table of the tests reaches: C850
    and C851 have names that begin like codes the release does not hold; C852 has a synonym and no preferred name; and
    "shelf" finds 43 concepts, C901 to C943, more than two pages. C901 has the long semantic types."""
    place = parent('C6000')
    long_types = ('Amino Acid, Peptide, or Protein', 'Immunologic Factor', 'Pharmacologic Substance')
    return ''.join(
        (
            _concept('C850', 'C3', place),
            _concept('C851', 'C1 Esterase Inhibitor', place),
            _concept('C852', None, place, synonyms=('Nameless Wonder',)),
            _concept('C901', 'Shelf Item 01', place, types=long_types),
            *(_concept(f'C{900 + at}', f'Shelf Item {at:02}', place) for at in range(2, 44)),
        )
    )


def _lanterns(place: str) -> str:
    """The stages of D45, in both releases: "lantern" finds two active concepts, two deprecated, three obsolete and
    four retired, C861 to C871. The numbers differ, so that one stage's is not taken for another's."""
    retired = _status('Retired_Concept') + DEPRECATED
    stages = (
        ('', ('Amber Lantern', 'Dim Lantern')),
        (_status('Deprecated_Concept'), ('Faded Lantern', 'Fading Lantern')),
        (_status('Obsolete_Concept'), ('Stale Lantern', 'Stale Bent Lantern', 'Stale Cracked Lantern')),
        (retired, ('Lost Lantern', 'Broken Lantern', 'Burnt Lantern', 'Sunken Lantern')),
    )
    named = ((name, extra) for extra, names in stages for name in names)
    return ''.join(
        _concept(f'C{code}', name, parent(place), extra=extra) for code, (name, extra) in enumerate(named, 861)
    )


_ROLES: Final = {
    'R100': 'Disease_Has_Finding',
    'R101': 'Disease_Has_Associated_Anatomic_Site',
    'R102': None,
    'R103': 'Gene_Product_Has_Biochemical_Function',
    'R104': 'Disease_May_Have_Finding',
    'R142': 'Disease_Excludes_Finding',
    'R156': 'Allele_Absent_From_Wild-type_Chromosomal_Location',
}
"""R102 has no label. R142 and R156 are excluding by this project's classification (D22); R156's label does not say
Excludes."""
_ASSOCIATIONS: Final = {'A8': 'Concept_In_Subset', 'A10': 'Has_CDRH_Parent'}


def _kinds() -> str:
    roles = (role(code, *([label] if label else [])) for code, label in _ROLES.items())
    associations = (association(code, label) for code, label in _ASSOCIATIONS.items())
    return ''.join((*roles, *associations))


def _states(*roles: str) -> str:
    return ''.join(f'<rdfs:subClassOf>{one}</rdfs:subClassOf>' for one in roles)


def _union(*members: str) -> str:
    return f'<owl:Class><owl:unionOf rdf:parseType="Collection">{"".join(members)}</owl:unionOf></owl:Class>'


def _related() -> str:
    """What the relations table needs, below C6000 too.

    C620 states eight roles (two in one union, one to C699, which the release does not hold, one to the retired C626)
    and two associations, one of them hierarchical; C631 to C633 state something of it. C627 has no role and no
    association of its own. C650 states one role twice, once in its definition. C640 is named by the 120 concepts
    C7001 to C7120.
    """
    place = parent('C6000')
    defined = (
        '<owl:equivalentClass><owl:Class><owl:intersectionOf rdf:parseType="Collection">'
        f'<rdf:Description rdf:about="{NS}C6000"/>{restriction("R100", "C621")}'
        '</owl:intersectionOf></owl:Class></owl:equivalentClass>'
    )
    stated = _states(
        restriction('R100', 'C621'),
        restriction('R142', 'C622'),
        restriction('R156', 'C623'),
        _union(restriction('R101', 'C624'), restriction('R101', 'C625')),
        restriction('R102', 'C621'),
        restriction('R103', 'C699'),
        restriction('R104', 'C626'),
    )
    targets = {
        'C621': 'Linked Finding',
        'C622': 'Unwanted Finding',
        'C623': 'Wild Location',
        'C624': 'Upper Site',
        'C625': 'Lower Site',
        'C627': 'Linked Subset',
        'C628': 'Device Term',
        'C640': 'Often Named',
    }
    return ''.join(
        (
            _concept('C620', 'Linked Lesion', place, stated, extra=link('A8', 'C627') + link('A10', 'C628')),
            *(_concept(code, name, place) for code, name in targets.items()),
            _concept('C626', 'Former Finding', place, extra=_status('Retired_Concept') + DEPRECATED),
            _concept('C631', 'Pointing Disease', place, _states(restriction('R100', 'C620'))),
            _concept('C632', 'Pointing Value', place, extra=link('A8', 'C620')),
            _concept('C633', 'Excluding Entity', place, _states(restriction('R142', 'C620'))),
            _concept(
                *('C650', 'Twice Linked', defined),
                _states(restriction('R100', 'C621'), restriction('R104', 'C621')),
            ),
            *(_concept(f'C{at}', f'Citing {at}', place, extra=link('A8', 'C640')) for at in range(7001, 7121)),
        )
    )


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
    return document(_statuses() + declared + _kinds() + body, version=version)


def build_releases(directory: Path) -> tuple[Path, Path]:
    """The state directories of the earlier and of the current release."""
    earlier, current = directory / 'earlier', directory / 'current'
    earlier.mkdir()
    current.mkdir()
    history = write_history(current, *HISTORY, version=CURRENT)
    whole = _WALK + _SPECIAL + _many_paths() + _listed() + _large_family() + _very_large_family()
    whole += _searched() + _related() + _lanterns('C6000')
    return (
        build_document(earlier, release(EARLIER, _WALK + _lanterns('C9'))),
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
            _ = load_registry_state(database, Path(directory))
            indexes = Path(directory) / 'search'
            _ = search.build(states[1], indexes)  # the current release alone: the earlier one has no index
            model = WordModel()
            make_index(database, states[0], model)
            service.serve('127.0.0.1', int(port), Path(pages), indexes, model=model)


if __name__ == '__main__':
    main(*sys.argv[1:])
