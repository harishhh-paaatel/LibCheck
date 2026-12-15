"""Reusable OpenAPI `responses=` entries, so every endpoint lists its errors the same way."""

from app.errors import ErrorResponse

_DESCRIPTIONS = {
    400: "Bad request",
    401: "Not logged in, or the token is invalid or expired",
    403: "Logged in, but your role is not allowed to do this",
    404: "Not found",
    409: "Conflict with the current state of the data",
    422: "Validation error",
}


def errors(*codes: int) -> dict[int | str, dict]:
    return {code: {"model": ErrorResponse, "description": _DESCRIPTIONS[code]} for code in codes}
