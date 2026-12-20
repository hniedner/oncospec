"""The HTTP service: A2, a concept by code, from a loaded content state (`spec/openapi.yaml`).

Stub: the route answers nothing of the contract yet; the tests are written against the contract first.
"""

from fastapi import FastAPI


class ServiceError(Exception):
    """The service refuses to start; the message says why."""


def create_app() -> FastAPI:
    """The service as an ASGI app. Its lifespan connects to PostgreSQL as the reader (`ONCOSPEC_READER_USER`,
    `ONCOSPEC_READER_PASSWORD`; host, port and database from the libpq variables)."""
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)

    @app.get('/terminology/{t}@{v}/concepts/{code}')
    def get_concept(t: str, v: str, code: str) -> dict[str, object]:
        del t, v, code
        return {}

    return app


def serve(host: str, port: int) -> None:
    """Run the service with uvicorn until it is stopped."""
    del host, port
    raise NotImplementedError
