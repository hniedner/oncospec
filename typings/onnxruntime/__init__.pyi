# What oncospec.model uses of onnxruntime, which ships no types.
from collections.abc import Mapping
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from numpy.typing import NDArray

class SessionOptions:
    intra_op_num_threads: int
    inter_op_num_threads: int

class InferenceSession:
    def __init__(self, path: Path, sess_options: SessionOptions, *, providers: Sequence[str]) -> None: ...
    def run(self, output_names: Sequence[str], input_feed: Mapping[str, NDArray[Any]]) -> list[NDArray[Any]]: ...
