from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import text
from sqlmodel import Session, SQLModel

from app.config import Settings
from app.db import get_session, make_engine
from app.errors import install_error_handlers
from app.extraction import PdfReader
from app.routers import auth, orders
from app.upload import UploadSizeLimit


def create_app(settings: Settings, reader: PdfReader | None = None) -> FastAPI:
    """Build the app. `reader` replaces the Gemini reader (tests pass a fake)."""
    engine = make_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        SQLModel.metadata.create_all(engine)
        yield
        engine.dispose()

    app = FastAPI(title="DME Order Intake", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.reader = reader
    install_error_handlers(app)
    app.add_middleware(UploadSizeLimit)
    app.include_router(auth.router)
    app.include_router(orders.router)

    @app.get("/health", tags=["health"])
    def health(session: Session = Depends(get_session)) -> dict:
        try:
            session.execute(text("SELECT 1"))
        except Exception:
            raise HTTPException(503, "Database unavailable") from None
        return {"status": "ok"}

    return app
