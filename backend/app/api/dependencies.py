from __future__ import annotations

import time

from fastapi import HTTPException, Request, Response, status

from backend.app.services.spotify_client import spotify_client


async def require_user_access_token(request: Request, response: Response) -> str:
    access_token = request.cookies.get("spotify_access_token")
    refresh_token = request.cookies.get("spotify_refresh_token")
    expires_at = float(request.cookies.get("spotify_token_expires_at", "0") or 0)

    if access_token and expires_at > time.time() + 30:
        return access_token

    if refresh_token:
        refreshed = await spotify_client.refresh_access_token(refresh_token)
        new_access_token = refreshed["access_token"]
        new_refresh_token = refreshed.get("refresh_token", refresh_token)
        new_expires_at = int(time.time() + int(refreshed.get("expires_in", 3600)))
        response.set_cookie("spotify_access_token", new_access_token, httponly=True, samesite="lax")
        response.set_cookie("spotify_refresh_token", new_refresh_token, httponly=True, samesite="lax")
        response.set_cookie("spotify_token_expires_at", str(new_expires_at), httponly=True, samesite="lax")
        return new_access_token

    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Spotify login required.")


async def require_app_access_token() -> str:
    return await spotify_client.get_client_credentials_token()


async def get_user_access_token_if_available(request: Request, response: Response) -> str | None:
    try:
        return await require_user_access_token(request, response)
    except HTTPException as exc:
        if exc.status_code == status.HTTP_401_UNAUTHORIZED:
            return None
        raise