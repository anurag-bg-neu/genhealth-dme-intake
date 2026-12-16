from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import Engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine


def make_engine(database_url: str) -> Engine:
    # hide_parameters: database errors otherwise quote the bound values (patient data)
    # in their message, which ends up in tracebacks and logs.
    if not database_url.startswith("sqlite"):
        return create_engine(database_url, hide_parameters=True)
    kwargs: dict = {"connect_args": {"check_same_thread": False}, "hide_parameters": True}
    if database_url in ("sqlite://", "sqlite:///:memory:"):
        kwargs["poolclass"] = StaticPool  # one shared in-memory DB
    return create_engine(database_url, **kwargs)


def get_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine) as session:
        yield session
