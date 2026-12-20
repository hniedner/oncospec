"""Expected answers of the read store's queries on the committed fixture, worked out by hand from its names.

The codes below were read off `names.jsonl` of the built fixture (version 26.09d, 31 concepts), not computed by
`scripts/reference_queries.py`: `tests/test_queries.py` holds the store to them and `tests/test_reference_queries.py`
holds the reference to them, so the two readings of the definitions are tied to a third, written by a person.

The names the cases rely on (kind, position, text):

- C12578 P108 2 'Epithelial Cell'; also P90 'EPITHELIAL CELL', 'Epithelial Cell', 'Epithelial Cells'.
- C36779 P108 1 'Malignant Epithelial Cell'. C45714 P108 1 'Epithelial Tissue'. C3264 P108 1 'Embryonal Neoplasm'.
- C4835 P108 2 'Bone Ewing Sarcoma', P90 9 'Ewing Sarcoma of Bone', "Ewing's Sarcoma of Bone" (words ewing, s, sarcoma).
- C6621 P108 'Metastatic Bone Ewing Sarcoma', C6622 'Recurrent Bone Ewing Sarcoma' (4 words each).
- Ewing sarcoma P108s of 3 words: C172634 'Skin ...', C223537 'Pancreatic ...'; of 4: C8801 'Metastatic
  Extraskeletal ...', C213627 'Adamantinoma-Like ...'; C27291 P108 2, six words, 'Ewing Sarcoma/Peripheral
  Primitive Neuroectodermal Tumor';
  C165667 has no such P108 ('EWSR1 Gene Rearrangement'), its P90 9 'Ewing Sarcoma Breakpoint Region 1 Gene
  Rearrangement' has seven words and its P90 10 "Ewing's Sarcoma Gene Rearrangement" five.
- C9292 P108 'Solid Neoplasm', P90 13 'Solid Tumor', 14 'Solid Tumour', 16 'solid tumor'.
- C2991 P108 2 'Disease or Disorder' and P90 16 the same, P90 15 'Disease', 24 'disease'.
- C99211 P108 2 'EWSR1/ERG Fusion Gene', P90 6 'ERG-EWSR1 Fusion Gene', P90 12 'EWSR1-ERG'.
"""

from typing import TYPE_CHECKING
from typing import NamedTuple

from tests.service_support import load_fixture_state

if TYPE_CHECKING:
    from pathlib import Path

    from oncospec.queries import Hit
    from oncospec.queries import Match
    from oncospec.store import State
    from tests.store_support import Database


class Case(NamedTuple):
    """A search of `text` by `match` and the codes it returns, in order, with the reason for the answer."""

    text: str
    match: Match
    codes: list[str]
    why: str


EWING_SARC = ['C4835', 'C172634', 'C223537', 'C6621', 'C6622', 'C8801', 'C213627', 'C27291', 'C165667']
"""The concepts with a row whose words have a prefix 'ewing' and a prefix 'sarc', in search order: P108 rows by their
words (3, 3, 3, 4, 4, 4, 4, 6), then the P90-only concept."""

# Every concept that is the source of an A8 association, by code number.
SUBSET_SOURCES = [
    'C2991',
    'C3263',
    'C3264',
    'C3810',
    'C4835',
    'C8495',
    'C9292',
    'C12578',
    'C27291',
    'C99211',
    'C126659',
    'C138188',
    'C165258',
    'C165667',
    'C176985',
    'C179848',
    'C186676',
]

MALIGNANT = ['C4835', 'C6621', 'C6622', 'C8495', 'C8801', 'C27291', 'C172634', 'C200419', 'C213627', 'C223537']
"""The concepts with a P363 (Neoplastic_Status) annotation 'Malignant', by code number."""

CASES = [
    Case('epithelial cell', 'exact', ['C12578'], 'C36779 is "Malignant Epithelial Cell": a phrase, not exact'),
    Case('EPITHELIAL CELL', 'exact', ['C12578'], 'case is folded'),
    Case('épithélial cell', 'exact', ['C12578'], 'marks are folded'),
    Case('cell epithelial', 'exact', [], 'word order'),
    Case('bone ewing sarcoma', 'exact', ['C4835'], 'C6621 and C6622 only contain it'),
    Case('solid tumour', 'exact', ['C9292'], 'a P90-only match: its P108 is "Solid Neoplasm"'),
    Case('tumour', 'exact', [], 'no row is only this word'),
    Case('epithelial cell', 'phrase', ['C12578', 'C36779'], 'exact first; C45714 has no cell'),
    Case('bone ewing sarcoma', 'phrase', ['C4835', 'C6621', 'C6622'], 'exact C4835 first, then by number'),
    Case('ewing sarcoma bone', 'phrase', [], 'the words are in the rows but never in this order'),
    Case('cell epithelial', 'phrase', [], 'word order'),
    Case('ewing sarcoma bone', 'words', ['C4835', 'C6621', 'C6622'], 'the same rows as the phrase, any order'),
    Case('cell epithelial', 'words', ['C12578', 'C36779'], 'any order'),
    Case('ewing sarc', 'words', [], '"sarc" is a prefix, not a word'),
    Case('tumour', 'words', ['C9292'], 'C27291 has "Tumours", which is another word'),
    Case('tumor', 'words', ['C27291', 'C3264', 'C9292', 'C4835', 'C3810', 'C156952'], 'by words of the best row'),
    Case('cell epith', 'prefix', ['C12578', 'C36779'], 'any order, prefixes'),
    Case('epithelial cell', 'prefix', ['C12578', 'C36779'], 'exact C12578 before phrase C36779'),
    Case('tumou', 'prefix', ['C9292', 'C27291'], '"Solid Tumour", then "Ewing\'s Family of Tumours"'),
    Case('ewing sarc', 'prefix', EWING_SARC, 'P108 before P90, then fewer words, then number'),
    Case('%', 'prefix', [], 'a text with no word matches nothing'),
]
"""Search by text: each answer is the whole result (limit above the total)."""

COMPLETIONS: list[tuple[str, list[str]]] = [
    ('ewing sarc', ['C27291', 'C4835', 'C165667', 'C172634', 'C223537', 'C6621', 'C6622', 'C8801', 'C213627']),
    ('éwing SARC', ['C27291', 'C4835', 'C165667', 'C172634', 'C223537', 'C6621', 'C6622', 'C8801', 'C213627']),
    ('sarc ewing', EWING_SARC),
    ('tumor', ['C3810', 'C27291', 'C3264', 'C9292', 'C4835', 'C156952']),
    ('(+)', []),
]
"""Completion by text: the codes in order. 'ewing sarc': C27291 (P108 begins with the words), C4835 and C165667 (only a
P90 does, 4 and 7 words), then the rows that have them in another place, by P108 and words."""


def codes_of(hits: list[Hit]) -> list[str]:
    return [hit.code for hit in hits]


def loaded_fixture(database: Database, directory: Path) -> tuple[State, Path]:
    """The fixture built into `directory / 'state'` and loaded: its `State` and its state directory."""
    return load_fixture_state(database, directory), directory / 'state'
