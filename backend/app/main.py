"""Application factory. Start with:  uvicorn --factory app.main:create_app"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.db import Database
from app.errors import register_error_handlers
from app.routers import health
from app.settings import Settings, get_settings

API_DESCRIPTION = (
    "REST API for LibCheck, a library management system: catalogue and inventory, "
    "loans, returns, fines, reservations, search, analytics and email notifications."
)


def create_app(settings: Settings | None = None) -> FastAPI:
    # Building Settings validates them. In production with a default JWT secret this
    # raises, so the app refuses to start.
    settings = settings or get_settings()
    database = Database(settings.database_url, settings.sqlite_busy_timeout_ms)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        database.dispose()

    app = FastAPI(
        title="LibCheck API",
        version="0.1.0",
        description=API_DESCRIPTION,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db = database

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,  # only the frontend, never "*"
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    register_error_handlers(app)
    app.include_router(health.router, prefix=settings.api_prefix)
    return app
