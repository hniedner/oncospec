"""The trace context of a request (X13, D17: W3C Trace Context, Level 1) and the service's logger, whose lines name it.
`middleware` sets the trace for each request; any part of the service logs with it."""

from contextvars import ContextVar
from dataclasses import dataclass
import logging
import re
import secrets
from typing import Final
from typing import override

LOG: Final = logging.getLogger('oncospec.service')
"""The service's one logger: its warnings and errors, each with the request's trace."""

# X13 (D17): W3C Trace Context, Level 1, section 3.2.
_TRACEPARENT: Final = re.compile(r'([0-9a-f]{2})-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})(-.*)?')


@dataclass(frozen=True)
class Trace:
    """The trace context of one request: the trace-id kept or started, this request's span-id, the flags."""

    trace_id: str
    span_id: str
    flags: str

    @classmethod
    def of(cls, values: list[str]) -> Trace:
        """The trace of a request whose `traceparent` headers are `values`: a single valid one keeps its trace-id and
        flags; anything else starts a new trace, never refused (Trace Context, 3.2 and 4.3)."""
        span = secrets.token_hex(8)
        if len(values) == 1 and (match := _TRACEPARENT.fullmatch(values[0])):
            version, trace_id, parent_id, flags, rest = match.groups()
            if version != 'ff' and not (version == '00' and rest) and int(trace_id, 16) and int(parent_id, 16):
                return cls(trace_id, span, f'{int(flags, 16) & 1:02x}')  # 3.2.2.5.2: other flags to zero
        return cls(secrets.token_hex(16), span, '00')

    def header(self) -> str:
        return f'00-{self.trace_id}-{self.span_id}-{self.flags}'

    @override
    def __str__(self) -> str:
        return f'trace {self.trace_id}, span {self.span_id}'


TRACE: Final[ContextVar[Trace]] = ContextVar('trace')
"""The trace of the request being answered, for the log lines."""
