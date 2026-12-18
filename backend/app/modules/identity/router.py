"""Owner accounts: /api/v1/auth/..."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Cookie, Request, Response, status

from app.api.deps import CurrentUserDep, DbDep
from app.core.config import get_settings
from app.modules.identity import service
from app.modules.identity.schemas import (
    AuthResponse,
    LoginRequest,
    MeResponse,
    RegisterRequest,
    TokenResponse,
    UserOut,
)

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE = "refresh_token"
# The browser sends the refresh cookie only to the auth endpoints, never to the rest of the API.
REFRESH_COOKIE_PATH = "/api/v1/auth"
RefreshCookie = Annotated[str | None, Cookie(alias=REFRESH_COOKIE)]


def _client(request: Request) -> service.ClientInfo:
    return service.ClientInfo(
        user_agent=request.headers.get("user-agent"),
        ip_address=request.client.host if request.client else None,
    )


def _set_refresh_cookie(response: Response, tokens: service.IssuedTokens) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        tokens.refresh_token,
        max_age=int((tokens.refresh_expires_at - datetime.now(UTC)).total_seconds()),
        path=REFRESH_COOKIE_PATH,
        httponly=True,  # page scripts can't read it, so XSS can't steal it
        secure=get_settings().refresh_cookie_secure,
        samesite="strict",  # other sites can't make the browser send it
    )


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterRequest, request: Request, response: Response, db: DbDep
) -> AuthResponse:
    """Creates a store owner account and logs it in."""
    user, tokens = await service.register(
        db,
        email=body.email,
        password=body.password,
        full_name=body.full_name,
        client=_client(request),
    )
    _set_refresh_cookie(response, tokens)
    return AuthResponse(
        access_token=tokens.access_token,
        expires_in=tokens.access_expires_in,
        user=UserOut.model_validate(user),
    )


@router.post("/login")
async def login(
    body: LoginRequest, request: Request, response: Response, db: DbDep
) -> AuthResponse:
    user, tokens = await service.login(
        db, email=body.email, password=body.password, client=_client(request)
    )
    _set_refresh_cookie(response, tokens)
    return AuthResponse(
        access_token=tokens.access_token,
        expires_in=tokens.access_expires_in,
        user=UserOut.model_validate(user),
    )


@router.post("/refresh")
async def refresh(
    response: Response, db: DbDep, refresh_token: RefreshCookie = None
) -> TokenResponse:
    """Uses the refresh cookie to get a new access token (and a new refresh cookie)."""
    tokens = await service.refresh(db, refresh_token)
    _set_refresh_cookie(response, tokens)
    return TokenResponse(access_token=tokens.access_token, expires_in=tokens.access_expires_in)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(response: Response, db: DbDep, refresh_token: RefreshCookie = None) -> None:
    await service.logout(db, refresh_token)
    response.delete_cookie(
        REFRESH_COOKIE,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=get_settings().refresh_cookie_secure,
        samesite="strict",
    )


@router.get("/me")
async def me(user: CurrentUserDep, db: DbDep) -> MeResponse:
    """The logged-in owner. `store_id` is null until they create their store."""
    account = await service.get_user(db, user.id)
    return MeResponse(user=UserOut.model_validate(account), store_id=user.store_id)
