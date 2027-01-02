"""The examples of docs/ANSWERS.md hold (CRh-EVS-15, #233): on the committed excerpt of the release, and, through
`python -m scripts.search_examples`, on a service."""

from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer
import json
from threading import Thread
from typing import TYPE_CHECKING
from typing import Final
from typing import cast
from typing import override
from urllib.parse import parse_qs
from urllib.parse import urlsplit

import pytest

from oncospec.search import Index
from oncospec.search import build
from scripts import search_examples
from scripts.search_examples import Example
from scripts.search_examples import examples
from tests.store_support import build_state

if TYPE_CHECKING:
    from collections.abc import Iterator

    from oncospec.search import WordMatch

ROWS: Final = examples()


@pytest.fixture(scope='module')
def index(tmp_path_factory: pytest.TempPathFactory) -> Index:
    """The index of the committed excerpt, which holds every concept that the table names."""
    directory = tmp_path_factory.mktemp('examples')
    return Index(build(build_state(directory / 'state'), directory / 'index'))


def test_the_table_is_read_and_shows_both_ways_to_match_what_is_found_and_what_is_not() -> None:
    assert len(ROWS) == 8
    assert {row.match for row in ROWS} == {'any', 'all'}
    assert any(row.found for row in ROWS)
    assert any(row.absent for row in ROWS)


@pytest.mark.parametrize('row', ROWS, ids=[f'{row.text} ({row.match})' for row in ROWS])
def test_an_example_finds_ranks_and_leaves_out_what_the_table_says(index: Index, row: Example) -> None:
    """Given the excerpt, which holds fewer concepts than the release, then the first, the others and the absent are
    those of the table; the number of concepts is that of the full release, which only the script compares."""
    found = index.search(row.text, limit=100, offset=0, match=cast('WordMatch', row.match))

    assert row.differences(row.total, [hit.code for hit in found.hits]) == []


@pytest.fixture
def served() -> Iterator[tuple[str, dict[tuple[str, str], list[str]]]]:
    """A service that answers each text and way to match with the codes the test holds, 1,000 on a page."""
    answers = {(row.text, row.match): [row.first, *row.found, *['C1'] * 3000][: row.total] for row in ROWS}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked = {name: values[0] for name, values in parse_qs(urlsplit(self.path).query).items()}
            codes, start = answers[asked['q'], asked['match']], int(asked.get('from', 0))
            following = f'{self.path.split("&from=")[0]}&from={start + 1000}' if start + 1000 < len(codes) else None
            hits = [{'code': code} for code in codes[start : start + 1000]]
            body = json.dumps({'total': len(codes), 'hits': hits, 'next': following}).encode()
            self.send_response(200)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            _ = self.wfile.write(body)

        @override
        def log_message(self, format: str, *args: object) -> None: ...

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = Thread(target=server.serve_forever)
    thread.start()
    yield f'http://127.0.0.1:{server.server_port}', answers
    server.shutdown()
    thread.join()
    server.server_close()


def test_the_script_agrees_with_a_service_that_answers_as_the_table_says(
    served: tuple[str, dict[tuple[str, str], list[str]]], capsys: pytest.CaptureFixture[str]
) -> None:
    assert search_examples.main(['--base-url', served[0]]) == 0
    assert capsys.readouterr().out == '8 examples, 0 differences\n'


def test_the_script_names_every_difference(
    served: tuple[str, dict[tuple[str, str], list[str]]], capsys: pytest.CaptureFixture[str]
) -> None:
    served[1]['epithelial cells', 'all'] = ['C36779']

    assert search_examples.main(['--base-url', served[0]]) == 1
    assert capsys.readouterr().out.splitlines() == [
        "'epithelial cells' with all: 1 concepts, not 32",
        "'epithelial cells' with all: first ['C36779'], not C12578",
        "'epithelial cells' with all: C36779 is found",
        '8 examples, 3 differences',
    ]
