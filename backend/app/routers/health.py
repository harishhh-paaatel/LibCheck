"""Health check. HTTP only: the actual check is one tiny query."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.deps import ReadDb
from app.errors import ErrorResponse, ServiceUnavailable

router = APIRouter(tags=["Health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]
    database: Literal["ok"]


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Check that the API and database are up",
    description=(
        "Runs a trivial query against the database. Returns 200 when the API can reach "
        "the database, and 503 when it cannot. Needs no login."
    ),
    responses={503: {"model": ErrorResponse, "description": "Database not reachable"}},
)
def health(db: ReadDb) -> HealthResponse:
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise ServiceUnavailable("The database is not reachable.", "database_unavailable") from exc
    return HealthResponse(status="ok", database="ok")
