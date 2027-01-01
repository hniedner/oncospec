# pyright: reportAny=false, reportExplicitAny=false
# (PyTorch and the original model are no part of this project, so nothing here knows their types)
"""The comparison of the search's model with its original (D44, #42): whether SapBERT in the converted file, run by ONNX
Runtime, gives the vectors that the original weights give with PyTorch. Done once for each converted file; both parts
take about a minute.

Usage, from the repository's root:

    uv run --no-project --with torch==2.16.0 --with transformers==5.27.1 \\
        python scripts/compare_model.py original <state-dir> <original.npz>
    uv run python -m scripts.compare_model compare <original.npz> <model-dir> <report.json>

The first part runs without this project, since PyTorch wants other versions of its packages. It draws 2,000 of the
searched texts of the state in `<state-dir>` by a seed, loads the original by its commit (the library downloads it if it
is not there) and writes the texts and their vectors: the mean of the tokens' vectors, at the length 1. The second gives
the same texts to `oncospec.model` and reports the largest difference of one number of a vector, the least cosine of a
text's two vectors, and for how many of the first 200 texts the 20 nearest of all are the same, in the same order.

Exit 1 if a cosine is below 0.99999, or if the nearest text of any is another and not as near within 0.00001.
"""

from collections.abc import Sequence  # noqa: TC003 (the first part may run on an older Python, which reads these)
import importlib
import json
from pathlib import Path
import random
import sys
from typing import Any
from typing import Final

import numpy as np
from numpy.typing import NDArray  # noqa: TC002

ORIGINAL: Final = 'cambridgeltl/SapBERT-from-PubMedBERT-fulltext'
REVISION: Final = '090663c3ae57bf35ffe4d0d468a2a88d03051a4d'
TEXTS: Final = 2000
ASKED: Final = 200
NEAREST: Final = 20
CLOSE: Final = 0.00001
_SEARCHED: Final = {'P108', 'P90', 'P97', 'P325'}


def drawn(state_dir: Path) -> list[str]:
    """`TEXTS` different searched texts of the state, by a seed."""
    with (state_dir / 'concepts.jsonl').open(encoding='utf-8') as lines:
        found = {one['value'] for line in lines for one in json.loads(line)['annotations'] if one['code'] in _SEARCHED}
    return random.Random(42).sample(sorted(found), TEXTS)  # noqa: S311 (a sample, no secret)


def write_original(state_dir: Path, target: Path) -> None:
    torch: Any = importlib.import_module('torch')
    transformers: Any = importlib.import_module('transformers')
    tokenizer = transformers.AutoTokenizer.from_pretrained(ORIGINAL, revision=REVISION)
    network = transformers.AutoModel.from_pretrained(ORIGINAL, revision=REVISION, dtype=torch.float32).eval()
    texts = drawn(state_dir)
    vectors: list[Any] = []
    with torch.inference_mode():
        for text in texts:
            read = tokenizer([text], truncation=True, max_length=512, return_tensors='pt')
            mean = network(**read).last_hidden_state.mean(dim=1)
            vectors.append(torch.nn.functional.normalize(mean, dim=1).numpy())
    np.savez(target, texts=np.array(texts), vectors=np.concatenate(vectors))


def compared(original: NDArray[np.float32], ours: NDArray[np.float32]) -> dict[str, object]:
    """What the report says of the two vectors of each text, and its `failures`."""
    cosines = (original * ours).sum(axis=1)
    there, here = (_nearest(vectors) for vectors in (original, ours))
    first = [(int(a), int(b)) for a, b in zip(there[:, 0], here[:, 0], strict=True)]
    other = [
        place
        for place, (a, b) in enumerate(first)
        if a != b and abs(original[place] @ (original[a] - original[b])) > CLOSE
    ]
    failures = [f'text {place}: the nearest text is another' for place in other]
    failures += [f'text {place}: cosine {cosines[place]:.7f}' for place in np.flatnonzero(cosines < 1 - CLOSE)]
    return {
        'texts': len(original),
        'largest_difference': float(abs(original - ours).max()),
        'least_cosine': float(cosines.min()),
        'asked': len(there),
        'same_nearest_in_order': int((there == here).all(axis=1).sum()),
        'same_nearest_as_a_set': sum(set(a) == set(b) for a, b in zip(there.tolist(), here.tolist(), strict=True)),
        'failures': failures,
    }


def _nearest(vectors: NDArray[np.float32]) -> NDArray[np.int64]:
    """For each of the first `ASKED` texts, the places of the `NEAREST` others, nearest first."""
    near = vectors[:ASKED] @ vectors.T
    np.fill_diagonal(near, -np.inf)
    return np.argsort(-near, axis=1, kind='stable')[:, :NEAREST]


def main(argv: Sequence[str]) -> int:
    match argv:
        case ['original', state_dir, target]:
            write_original(Path(state_dir), Path(target))
            return 0
        case ['compare', source, model_dir, report]:
            from oncospec.model import SETTINGS  # noqa: PLC0415 (the first part runs without this project)
            from oncospec.model import Model  # noqa: PLC0415

            held = np.load(source)
            ours = np.array(Model(Path(model_dir)).embed(held['texts'].tolist()), np.float32)
            result = {
                'original': f'{ORIGINAL}@{REVISION}',
                'files': dict(SETTINGS.files),
                **compared(held['vectors'], ours),
            }
            _ = Path(report).write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
            return 1 if result['failures'] else 0
        case _:
            _ = sys.stderr.write(__doc__ or '')
            return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
