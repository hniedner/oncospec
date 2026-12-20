"""Behaviour of `oncospec.words.words`: the one rule that splits a name into words for the builder and for a query.

NFKD, combining marks removed, NFKC, case-folded, then the maximal runs of letters and digits; anything else separates.
The rule is part of table layout 2: a change to it is a new layout, so these examples are its contract.
"""

import pytest

from oncospec.words import words


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('Ewing Sarcoma/Peripheral', ['ewing', 'sarcoma', 'peripheral']),
        ('IL-2 alpha/beta 5-FU', ['il', '2', 'alpha', 'beta', '5', 'fu']),
        ('Müllerian', ['mullerian']),
        ('Mu\u0308llerian', ['mullerian']),
        ('Straße', ['strasse']),
        ('p.V617F', ['p', 'v617f']),
        ('β-catenin', ['β', 'catenin']),
        ("Crohn's", ['crohn', 's']),
        ('Concept_Status', ['concept', 'status']),
        ('(+)', []),
        ('%', []),
        ('\u1112\u1161\u11ab', ['\ud55c']),
        ('', []),
    ],
    ids=[
        'a slash separates',
        'hyphens and slashes separate, digits are words',
        'a mark is folded away',
        'a combining mark is folded away',
        'case folding of sharp s',
        'letters and digits stay together',
        'a Greek letter is a letter',
        'an apostrophe separates',
        'an underscore separates',
        'no letter or digit',
        'a percent sign',
        'Hangul jamo are composed into one syllable',
        'empty',
    ],
)
def test_the_words_of_a_name(text: str, expected: list[str]) -> None:
    assert words(text) == expected
