"""The words of a name: one rule for the builder, which stores them, and for a query, which is split by it.

NFKD, combining marks removed, NFKC, case-folded, then the maximal runs of letters and digits; anything else
separates. So `'Müllerian'` is `['mullerian']`, `'IL-2'` is `['il', '2']` and `'(+)'` has no word. The rule is part of
the read store's layout 4 (`oncospec.store`): a state built with one rule and queried with another would mismatch.
"""

import re
import unicodedata

_WORD = re.compile(r'[^\W_]+')


def words(text: str) -> list[str]:
    """The words of `text`, in order."""
    unmarked = ''.join(char for char in unicodedata.normalize('NFKD', text) if not unicodedata.combining(char))
    return _WORD.findall(unicodedata.normalize('NFKC', unmarked).casefold())
