"""Application factory. Start with:  uvicorn --factory app.main:create_app"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi

from app.db import Database
from app.errors import register_error_handlers
from app.routers import (
    audit,
    auth,
    books,
    catalogue,
    copies,
    fines,
    health,
    loans,
    reservations,
    users,
)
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
    for router in (
        health.router,
        auth.router,
        users.router,
        catalogue.router,
        books.router,
        copies.router,
        loans.router,
        fines.router,
        reservations.router,
        audit.router,
    ):
        app.include_router(router, prefix=settings.api_prefix)

    app.openapi = lambda: _build_openapi(app)
    return app


def _build_openapi(app: FastAPI) -> dict:
    """FastAPI documents 422 with its own default shape. Our handler returns the standard
    error format instead, so point the docs at that to keep docs and reality identical."""
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title, version=app.version, description=app.description, routes=app.routes
    )
    error_ref = {"$ref": "#/components/schemas/ErrorResponse"}
    for path_item in schema["paths"].values():
        for operation in path_item.values():
            if "422" in operation["responses"]:
                operation["responses"]["422"] = {
                    "description": "Validation error",
                    "content": {"application/json": {"schema": error_ref}},
                }
    for unused in ("HTTPValidationError", "ValidationError"):
        schema["components"]["schemas"].pop(unused, None)
    app.openapi_schema = schema
    return schema
