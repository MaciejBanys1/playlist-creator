from __future__ import annotations

import secrets
import time

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse

from backend.app.api.dependencies import require_user_access_token
from backend.app.config import get_settings
from backend.app.services.spotify_client import spotify_client

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.get("/login")
async def login() -> RedirectResponse:
    settings = get_settings()
    if not settings.spotify_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Spotify credentials are not configured.",
        )

    state = secrets.token_urlsafe(24)
    response = RedirectResponse(spotify_client.build_authorize_url(state), status_code=status.HTTP_307_TEMPORARY_REDIRECT)
    response.set_cookie(
        "spotify_oauth_state",
        state,
        max_age=600,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )
    return response


@router.get("/callback")
async def callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None) -> RedirectResponse:
    settings = get_settings()
    if error:
        return RedirectResponse(f"{settings.frontend_url}/?auth=error&reason={error}", status_code=status.HTTP_302_FOUND)

    saved_state = request.cookies.get("spotify_oauth_state")
    if not code or not state or state != saved_state:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid Spotify OAuth callback.")

    tokens = await spotify_client.exchange_code_for_tokens(code)
    expires_at = int(time.time() + int(tokens.get("expires_in", 3600)))

    response = RedirectResponse(f"{settings.frontend_url}/?auth=connected", status_code=status.HTTP_302_FOUND)
    response.set_cookie(
        "spotify_access_token",
        tokens["access_token"],
        max_age=int(tokens.get("expires_in", 3600)),
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )
    response.set_cookie(
        "spotify_refresh_token",
        tokens.get("refresh_token", ""),
        max_age=60 * 60 * 24 * 30,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )
    response.set_cookie(
        "spotify_token_expires_at",
        str(expires_at),
        max_age=60 * 60 * 24 * 30,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )
    response.delete_cookie("spotify_oauth_state")
    return response


@router.get("/status")
async def auth_status(request: Request) -> dict[str, object]:
    settings = get_settings()
    expires_at = request.cookies.get("spotify_token_expires_at")
    refresh_token = request.cookies.get("spotify_refresh_token")
    access_token = request.cookies.get("spotify_access_token")
    return {
        "authenticated": bool(access_token or refresh_token),
        "expires_at": int(float(expires_at)) if expires_at else None,
        "has_refresh_token": bool(refresh_token),
        "spotify_configured": settings.spotify_configured,
        "login_url": "/api/auth/login",
        "redirect_uri": settings.spotify_redirect_uri,
    }


@router.post("/logout")
async def logout() -> Response:
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie("spotify_access_token")
    response.delete_cookie("spotify_refresh_token")
    response.delete_cookie("spotify_token_expires_at")
    response.delete_cookie("spotify_oauth_state")
    return response


@router.get("/me")
async def me(request: Request, response: Response) -> dict[str, object]:
    access_token = await require_user_access_token(request, response)
    return await spotify_client.get_current_user_profile(access_token)