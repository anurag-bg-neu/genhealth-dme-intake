"""ASGI entrypoint: `uv run uvicorn app.main:app`. Tests use `app.factory.create_app` instead."""

from app.config import get_settings
from app.factory import create_app

app = create_app(get_settings())
