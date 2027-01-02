# pyright: reportUnknownMemberType=false
"""Imported by Python as it starts, in a process whose `PYTHONPATH` names this folder: the search processes of a test
that uses `tests.search_support.Probe`. There `Index.search` is the real one, watched: it says that it began and that it
ended, waits while the test holds it, and fails or hangs for a text that asks for it. Without the probe's variable this
does nothing.
"""

import os
from pathlib import Path
import time

_FOLDER = os.environ.get('ONCOSPEC_TEST_PROBE')

if _FOLDER is not None:
    from oncospec import search

    _real = search.Index.search
    _probe = Path(_FOLDER)

    def _said(folder: Path, word: str) -> None:
        with (folder / 'searches').open('a', encoding='ascii') as log:
            _ = log.write(f'{word}\n')

    def _watched(  # noqa: PLR0913 - the signature of the search it watches
        index: search.Index,
        text: str,
        *,
        limit: int,
        offset: int,
        filters: search.Filters | None = None,
        match: search.WordMatch = 'any',
    ) -> search.Found:
        folder = _probe
        _said(folder, 'began')
        try:
            if 'zzrefused' in text:
                raise search.QueryError('a reason of its own')
            if 'zzhang' in text:
                time.sleep(120)
            for _ in range(3000):  # a minute at most
                if not (folder / 'hold').exists():
                    break
                time.sleep(0.02)
            return _real(index, text, limit=limit, offset=offset, filters=filters, match=match)
        finally:
            _said(folder, 'ended')

    search.Index.search = _watched  # pyright: ignore[reportAttributeAccessIssue]
