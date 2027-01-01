# pyright: reportAny=false, reportExplicitAny=false
# (the files and the report are JSON)
"""Does the search by meaning find what words cannot (S1, #42)? A concept is asked for by one of its synonyms after that
synonym was taken out of the index, so that no text of the concept shares a word with the question.

Usage: python -m scripts.check_s1_meaning <state-dir> <report.json> --model <model-dir> [--others N]
[--sample trial|check]

Drawn by the seed of A8: concepts in use (A8) with a synonym (`P90`) of two words or more and at least 8 letters that
shares no word with any other searched text of the concept (`P108`, `P90`, `P97`, `P325`; words as in A8). The first 200
drawn are the sample `trial`, the next 200 the sample `check`. An index is made of all 400, each without its drawn
synonym, and `--others` further concepts (default 30,000) drawn by the seed, with `oncospec.meaning` and the model in
`--model`, in a schema of its own in the database the libpq variables name; the schema is dropped at the end, also after
a failure. So both samples are asked of the same index.

Each synonym of the sample asked (`--sample`, default `trial`) is searched by words and meaning, as S1 does, and by the
package's mode `lexical`, which shows what words alone find: of the concept asked for, by construction, nothing. The
report counts for both ways where the concept came: `first`, `in_ten` (first included) or `neither`.

The result of `trial` is only reported. `check` is held to `FLOORS`; while they are not filled in it is refused, so that
it is not looked at before. Exit 1 if there is a failure.

The ranking among some 30,000 concepts is easier than in a whole release, where many more concepts stand near each
question: these figures are higher than the service's.
"""

import argparse
import asyncio
import getpass
import hashlib
import json
import os
from pathlib import Path
import random
import secrets
import sys
import tempfile
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast

import asyncpg
from terminology_semantic_index.engine import SemanticIndex

from oncospec import meaning
from oncospec import store
from oncospec.connections import Connections
from oncospec.model import Model
from scripts import check_a8
from scripts.check_s1 import TEXTS
from scripts.check_s1 import texts_of
from scripts.reports import finish

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Sequence

    from terminology_semantic_index.embeddings import EmbeddingProvider

FLOORS: Final[tuple[int, int]] = (0, 28)
"""The percent of the sample `check` whose concept must be first, and among the first ten. The rule, fixed before the
check sample is looked at: the percents of the trial, each less five points, none below 0. The trial gave 3 and 33
percent on 26.09d on 31 December 2026; by words alone none is found. (0, 0) means: not filled in yet."""
SAMPLE: int = 200
"""The concepts of each sample."""
_OTHERS: Final = 30_000
_TEN: Final = 10
_LETTERS: Final = 8

type _Drawn = list[tuple[str, str]]
"""Concepts asked for: the code and the synonym taken away."""


def _fits(synonym: str, texts: list[tuple[str, str]]) -> bool:
    """Whether the synonym is one to ask by: long enough, and no other text of the concept shares a word with it."""
    words = check_a8.words_of(synonym)
    others = [text for kind, text in texts if (kind, text) != ('P90', synonym)]
    return (
        len(synonym.split()) > 1
        and sum(map(str.isalpha, synonym)) >= _LETTERS
        and bool(others)
        and not any(check_a8.words_of(text) & words for text in others)
    )


def _drawn(state: check_a8.State, concepts: dict[str, dict[str, Any]], draw: random.Random) -> _Drawn:
    """The concepts of both samples, the trial's first."""
    codes = state.in_use()
    draw.shuffle(codes)
    texts = texts_of(concepts[code] for code in codes)
    found: _Drawn = []
    for code in codes:
        fitting = list(dict.fromkeys(text for kind, text in texts[code] if kind == 'P90' and _fits(text, texts[code])))
        if fitting and len(found) < 2 * SAMPLE:
            found.append((code, draw.choice(fitting)))
    return found


def _without(concept: dict[str, Any], synonym: str) -> dict[str, Any]:
    kept = [one for one in concept['annotations'] if (one['code'], one['value']) != ('P90', synonym)]
    return {**concept, 'annotations': kept}


def _sampled(
    concepts: dict[str, dict[str, Any]], drawn: _Drawn, others: int, draw: random.Random
) -> list[dict[str, Any]]:
    """The concepts of the index: those drawn, without their synonyms, and `others` more that have a text."""
    withheld = dict(drawn)
    rest = sorted(
        code
        for code, concept in concepts.items()
        if code not in withheld and any(one['code'] in TEXTS for one in concept['annotations'])
    )
    more = draw.sample(rest, min(others, len(rest)))
    return [_without(concepts[code], synonym) for code, synonym in drawn] + [concepts[code] for code in more]


def _write_state(directory: Path, state_dir: Path, concepts: list[dict[str, Any]]) -> str:
    """A state directory that holds `concepts` alone, as `meaning.build` reads one; its manifest's SHA-256."""
    manifest = json.loads((state_dir / 'manifest.json').read_text(encoding='utf-8'))
    written = {'concepts.jsonl': ''.join(f'{json.dumps(concept)}\n' for concept in concepts).encode()}
    for name in manifest['files']:
        content = written.get(name, b'')
        _ = (directory / name).write_bytes(content)
        manifest['files'][name] = hashlib.sha256(content).hexdigest()
    data = json.dumps(manifest).encode()
    _ = (directory / 'manifest.json').write_bytes(data)
    return hashlib.sha256(data).hexdigest()


async def _administer(statement: str) -> None:
    connection = await asyncpg.connect()
    try:
        _ = await connection.execute(statement)
    finally:
        await connection.close()


def _place(code: str, codes: list[str]) -> int | None:
    return codes.index(code) + 1 if code in codes else None


def _asked(index: meaning.MeaningIndex, words: SemanticIndex, drawn: _Drawn) -> list[dict[str, Any]]:
    """Each synonym asked both ways: the concept's place among the first ten, and what came first."""
    answers: list[dict[str, Any]] = []
    for code, text in drawn:
        by_meaning = [hit.code for hit in index.search(text, limit=_TEN, offset=0).hits]
        by_words = [hit.record.key for hit in words.search_page(text, mode='lexical', limit=_TEN).hits]
        entry: dict[str, Any] = {'code': code, 'q': text}
        for way, codes in (('meaning', by_meaning), ('words', by_words)):
            entry[way] = {'place': _place(code, codes), 'first': codes[0] if codes else None}
        answers.append(entry)
    return answers


def _counted(answers: list[dict[str, Any]], way: str) -> dict[str, Any]:
    places = [answer[way]['place'] for answer in answers]
    counts = {
        'first': places.count(1),
        'in_ten': sum(place is not None for place in places),
        'neither': places.count(None),
    }
    percents = {
        f'{name}_percent': round(100 * count / len(places), 1) if places else 0.0 for name, count in counts.items()
    }
    return {**counts, **percents}


def _searched(
    state_dir: Path, model: EmbeddingProvider, concepts: list[dict[str, Any]], drawn: _Drawn
) -> tuple[str, list[dict[str, Any]]]:
    """The ranking and the answers of an index of `concepts`, made for this run and dropped after it."""
    manifest = json.loads((state_dir / 'manifest.json').read_text(encoding='utf-8'))
    name = f'check_s1_{os.getpid()}_{secrets.token_hex(4)}'
    state = store.State('terminology', manifest['terminology'], manifest['version'], 0, f'state_{name}')
    user = os.environ.get('PGUSER', getpass.getuser())
    connections = Connections(user, os.environ.get('PGPASSWORD'), {})
    asyncio.run(_administer('create extension if not exists vector schema public'))
    try:
        with tempfile.TemporaryDirectory() as directory:
            digest = _write_state(Path(directory), state_dir, concepts)
            loaded = store.Loaded(state, current=False, manifest_sha256=digest)
            tables = meaning.tables_of(state, connections, user)
            meaning.build(Path(directory), loaded, model, tables, lambda done: _tell(done, len(concepts)))
        index = meaning.MeaningIndex(loaded, model, tables)
        return index.ranking, _asked(index, SemanticIndex(tables, model), drawn)
    finally:
        connections.close()
        asyncio.run(_administer(f'drop schema if exists meaning_{name} cascade'))


def _tell(done: int, of: int) -> None:
    _ = sys.stderr.write(f'{done} of {of} concepts done\n')


def _failures(sample: str, asked: int, found: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    if asked < SAMPLE:
        failures.append(f'{sample}: {asked} concepts to ask for, the rule asks {SAMPLE}')
    if sample == 'check':
        for name, floor in zip(('first', 'in_ten'), FLOORS, strict=True):
            if found[name] * 100 < floor * asked:
                failures.append(f'{sample}: {name} {found[name]} of {asked}, under the floor of {floor} %')
    return failures


def _run(options: argparse.Namespace, model: EmbeddingProvider) -> dict[str, Any]:
    state_dir = cast('Path', options.state_dir)
    sample = cast('str', options.sample)
    manifest = json.loads((state_dir / 'manifest.json').read_text(encoding='utf-8'))
    concepts = {concept['code']: concept for concept in check_a8.lines_of(state_dir / 'concepts.jsonl')}
    draw = random.Random(check_a8.SEED)  # noqa: S311 - a fixed order, no secret
    drawn = _drawn(check_a8.State(state_dir), concepts, draw)
    indexed = _sampled(concepts, drawn, cast('int', options.others), draw)
    some = drawn[:SAMPLE] if sample == 'trial' else drawn[SAMPLE : 2 * SAMPLE]
    ranking, answers = _searched(state_dir, model, indexed, some)
    found = _counted(answers, 'meaning')
    return {
        'state': {'terminology': manifest['terminology'], 'version': manifest['version']},
        'model': {'name': model.model, 'revision': model.revision},
        'ranking': ranking,
        'seed': check_a8.SEED,
        'sample': sample,
        'others': options.others,
        'concepts': len(indexed),
        'n': len(answers),
        'meaning': found,
        'words': _counted(answers, 'words'),
        'floors': dict(zip(('first_percent', 'in_ten_percent'), FLOORS, strict=True)),
        'answers': answers,
        'failures': _failures(sample, len(answers), found),
    }


def _model(directory: Path) -> EmbeddingProvider:
    return Model(directory, cores=max(1, (os.cpu_count() or 1) - 2))


def main(argv: Sequence[str], model: Callable[[Path], EmbeddingProvider] = _model) -> int:
    parser = argparse.ArgumentParser(description='Does the search by meaning find what words cannot (S1, #42)?')
    _ = parser.add_argument('state_dir', type=Path, metavar='state-dir')
    _ = parser.add_argument('report', type=Path)
    _ = parser.add_argument('--model', type=Path, required=True, dest='model_dir')
    _ = parser.add_argument('--others', type=int, default=_OTHERS)
    _ = parser.add_argument('--sample', choices=('trial', 'check'), default='trial')
    options = parser.parse_args(argv)
    if options.sample == 'check' and FLOORS == (0, 0):
        parser.error('FLOORS are not filled in: the sample check is not looked at before they are')
    return finish(cast('Path', options.report), _run(options, model(cast('Path', options.model_dir))))


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
