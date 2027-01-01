"""The model of the search by meaning (S1): SapBERT, a language model trained on the names of biomedical concepts, run
by ONNX Runtime on the processor.

Its two files are one public conversion of the original weights, taken by commit and held to their SHA-256 here, so a
damaged file or another model is refused at the start. Nothing is downloaded: whoever runs the service puts the files
into a folder (README). The conversion was compared with the original once (docs/DECISIONS.md, D44).
"""

from concurrent.futures import ThreadPoolExecutor
import hashlib
from itertools import batched
from typing import TYPE_CHECKING
from typing import Final
from typing import final
from typing import override

import numpy as np
import onnxruntime
from terminology_semantic_index.embeddings import EmbeddingProvider
from tokenizers import Padding
from tokenizers import Tokenizer
from tokenizers import Truncation

from oncospec.search import SearchError

if TYPE_CHECKING:
    from collections.abc import Iterable
    from collections.abc import Sequence
    from pathlib import Path

    from numpy.typing import NDArray

_WEIGHTS: Final = '682313781e6bbab644d681e01ba0fafc2149046df276675f1ba7b121e1b6ebc7'
_VOCABULARY: Final = '9355eae89d401cee6b1f7c9acaf4791191e3b22c918e5f616b6baea13b66e748'
FILES: Final = {'model.onnx': _WEIGHTS, 'tokenizer.json': _VOCABULARY}
"""The files of a model's folder, with their SHA-256: from Xenova/SapBERT-from-PubMedBERT-fulltext, commit 84f14c64."""
_LONGEST: Final = 512
"""The tokens the model reads of a text; the rest of a longer one is not compared."""
_TOGETHER: Final = 8
"""The texts of a build that go through the model at once: the fastest number on a processor."""


@final
class Model(EmbeddingProvider):
    """The model from the files in `directory`, on one processor core, or on `cores` for the many
    texts of a build; SearchError where they are not its own."""

    def __init__(self, directory: Path, *, cores: int = 1) -> None:
        self.name: str = 'onnxruntime'
        self.model: str = 'cambridgeltl/SapBERT-from-PubMedBERT-fulltext'
        self.revision: str | None = f'090663c3, ONNX {_WEIGHTS[:8]}, mean of the tokens, length 1'
        self.longest_input: str | None = f'{_LONGEST} tokens'
        for name, digest in FILES.items():
            _check(directory / name, digest)
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 1  # many small groups side by side are faster than one shared by all cores
        options.inter_op_num_threads = 1
        self._session: Final = onnxruntime.InferenceSession(
            directory / 'model.onnx', options, providers=['CPUExecutionProvider']
        )
        tokenizer = Tokenizer.from_file(str(directory / 'tokenizer.json'))
        tokenizer.truncation = Truncation(_LONGEST)
        tokenizer.padding = Padding()
        self._tokenizer: Final = tokenizer.compile()
        self._cores: Final = ThreadPoolExecutor(cores, thread_name_prefix='model') if cores > 1 else None

    @override
    def embed(self, texts: Iterable[str]) -> Sequence[Sequence[float]]:
        """One vector of length 1 for each text. Texts of a like length go together, so that few tokens are padding."""
        given = list(texts)
        order = sorted(range(len(given)), key=lambda place: len(given[place]))
        groups = list(batched(order, _TOGETHER, strict=False))
        asked = [[given[place] for place in places] for places in groups]
        answered = map(self._vectors, asked) if self._cores is None else self._cores.map(self._vectors, asked)
        found: dict[int, Sequence[float]] = {}
        for places, vectors in zip(groups, answered, strict=True):
            found |= zip(places, vectors, strict=True)
        return [found[place] for place in range(len(given))]

    def _vectors(self, texts: list[str]) -> NDArray[np.float32]:
        read = self._tokenizer.encode_batch(texts)
        held = np.array([one.attention_mask for one in read], np.int64)
        ids = np.array([one.ids for one in read], np.int64)
        asked = {'input_ids': ids, 'attention_mask': held, 'token_type_ids': np.zeros_like(ids)}
        [states] = self._session.run(['last_hidden_state'], asked)
        return averaged(states, held)


def averaged(states: NDArray[np.float32], held: NDArray[np.int64]) -> NDArray[np.float32]:
    """The mean of each text's token vectors, without those that only fill it up (0 in `held`), at the length 1."""
    weights = held[..., None].astype(states.dtype)
    means = (states * weights).sum(axis=1) / weights.sum(axis=1)
    return means / np.linalg.norm(means, axis=1, keepdims=True)


def _check(path: Path, digest: str) -> None:
    try:
        with path.open('rb') as file:
            found = hashlib.file_digest(file, 'sha256').hexdigest()
    except OSError as error:
        raise SearchError(f'the model cannot be read: {path}: {error.strerror}') from error
    if found != digest:
        raise SearchError(f'{path} is not the file of the model this version uses: its SHA-256 is another one')
