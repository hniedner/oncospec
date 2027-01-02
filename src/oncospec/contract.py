"""The contract, `spec/openapi.yaml`, as the package ships it (`oncospec/openapi.yaml`): what the service serves at
`/openapi.json`, the lists that the builder holds a release to, and the parameters' patterns and lengths that the
routes and the builder both hold to."""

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


def pattern(parameter: str) -> str:
    """The contract's pattern for the parameter `parameter`, so the routes and the contract cannot differ."""
    return cast('str', _schema(parameter)['pattern'])


def max_length(parameter: str) -> int:
    """The contract's maximum length for the parameter `parameter`."""
    return cast('int', _schema(parameter)['maxLength'])


def _schema(parameter: str) -> dict[str, object]:
    components = cast('dict[str, dict[str, dict[str, object]]]', document()['components'])
    schema = cast('dict[str, object]', components['parameters'][parameter]['schema'])
    if '$ref' not in schema:
        return schema
    return components['schemas'][cast('str', schema['$ref']).rsplit('/', 1)[1]]
