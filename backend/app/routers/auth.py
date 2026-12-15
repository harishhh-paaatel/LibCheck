from fastapi import APIRouter, status

from app.deps import AppSettings, CurrentUser, WriteDb
from app.routers.responses import errors
from app.schemas.user import LoginRequest, RegisterRequest, TokenResponse, UserOut
from app.security import create_access_token
from app.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["Auth & Users"])


@router.post(
    "/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new member account",
    description=(
        "Public registration. The new account is ALWAYS a member; the role cannot be "
        "chosen here (sending a `role` field is rejected). Librarians are made by an "
        "admin, and the first admin is created with the command-line script."
    ),
    responses=errors(409, 422),
)
def register(body: RegisterRequest, db: WriteDb) -> UserOut:
    user = auth_service.register_member(db, body.email, body.name, body.password)
    return UserOut.model_validate(user)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Log in and get an access token",
    description=(
        "Returns a JWT valid for 30 minutes. Every failure (unknown email, wrong "
        "password, locked or disabled account) returns the same 401 message. After 5 "
        "wrong passwords the account is locked for 15 minutes."
    ),
    responses=errors(401, 422),
)
def login(body: LoginRequest, db: WriteDb, settings: AppSettings) -> TokenResponse:
    user = auth_service.login(db, settings, body.email, body.password)
    return TokenResponse(
        access_token=create_access_token(user, settings),
        expires_in=settings.access_token_minutes * 60,
        user=UserOut.model_validate(user),
    )


@router.get(
    "/me",
    response_model=UserOut,
    summary="Get the logged-in user",
    description="Returns the account that the access token belongs to.",
    responses=errors(401),
)
def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)
