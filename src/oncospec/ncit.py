"""Build an NCIt content state from a published NCIt OWL release file (RDF/XML as the OWL API writes it).

`build(source, state_dir)` writes into a new directory:

- `concepts.jsonl`: one JSON object per top-level `owl:Class`, in code order;
- `release.json`: the release's version, date, annotation properties and its list of concept statuses;
- `manifest.json`: the terminology and version, the source file's name, size and SHA-256, and the SHA-256 of each
  file above.

It fails with `BuildError` rather than drop or invent content.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


class BuildError(Exception):
    """The source cannot be built faithfully; the message says why and where."""


def build(source: Path, state_dir: Path) -> None:
    raise NotImplementedError(source, state_dir)
