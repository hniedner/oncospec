"""The contract, `spec/openapi.yaml`, as the package ships it (`oncospec/openapi.yaml`): what the service serves at
`/openapi.json` and the lists that the builder holds a release to."""

from functools import cache
from importlib import resources
from typing import cast

import yaml


@cache
def document() -> dict[str, object]:
    """The contract as YAML reads it."""
    text = resources.files('oncospec').joinpath('openapi.yaml').read_text(encoding='utf-8')
    return cast('dict[str, object]', yaml.safe_load(text))


def enum(schema: str) -> list[str]:
    """The values of the contract's enum schema `schema`."""
    schemas = cast('dict[str, dict[str, object]]', cast('dict[str, object]', document()['components'])['schemas'])
    return cast('list[str]', schemas[schema]['enum'])
