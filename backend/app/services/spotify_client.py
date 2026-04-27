from __future__ import annotations

import asyncio
import base64
import html
import re
import time
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException, status

from backend.app.config import get_settings
from backend.app.schemas.playlist import PlaylistOption
from backend.app.schemas.track import AudioFeatures, TrackArtist, TrackSummary


class SpotifyClient:
    api_base_url = "https://api.spotify.com/v1"
    auth_base_url = "https://accounts.spotify.com"
    public_base_url = "https://open.spotify.com"

    def __init__(self) -> None:
        self._app_token: str | None = None
        self._app_token_expires_at = 0.0

    async def _request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        expected_status: int = 200,
    ) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=30.0) as client:
            for attempt in range(2):
                response = await client.request(method, url, headers=headers, params=params, data=data)
                if response.status_code == 429 and attempt == 0:
                    retry_after = int(response.headers.get("Retry-After", "1"))
                    await asyncio.sleep(retry_after)
                    continue
                if response.status_code != expected_status:
                    detail = response.text
                    raise HTTPException(
                        status_code=response.status_code,
                        detail=f"Spotify API error: {detail} [url={url}] [params={params}]",
                    )
                if response.content:
                    return response.json()
                return {}
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Spotify API request failed.")

    def _authorization_header(self) -> str:
        settings = get_settings()
        token = f"{settings.spotify_client_id}:{settings.spotify_client_secret}".encode("utf-8")
        return base64.b64encode(token).decode("utf-8")

    async def get_client_credentials_token(self) -> str:
        settings = get_settings()
        if not settings.spotify_configured:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Spotify credentials are not configured.",
            )
        if self._app_token and self._app_token_expires_at > time.time() + 30:
            return self._app_token

        payload = await self._request(
            "POST",
            f"{self.auth_base_url}/api/token",
            headers={"Authorization": f"Basic {self._authorization_header()}"},
            data={"grant_type": "client_credentials"},
        )
        self._app_token = payload["access_token"]
        self._app_token_expires_at = time.time() + int(payload.get("expires_in", 3600))
        return self._app_token

    async def exchange_code_for_tokens(self, code: str) -> dict[str, Any]:
        settings = get_settings()
        payload = await self._request(
            "POST",
            f"{self.auth_base_url}/api/token",
            headers={"Authorization": f"Basic {self._authorization_header()}"},
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": settings.spotify_redirect_uri,
            },
        )
        return payload

    async def refresh_access_token(self, refresh_token: str) -> dict[str, Any]:
        payload = await self._request(
            "POST",
            f"{self.auth_base_url}/api/token",
            headers={"Authorization": f"Basic {self._authorization_header()}"},
            data={"grant_type": "refresh_token", "refresh_token": refresh_token},
        )
        return payload

    def build_authorize_url(self, state: str) -> str:
        settings = get_settings()
        query = urlencode(
            {
                "client_id": settings.spotify_client_id,
                "response_type": "code",
                "redirect_uri": settings.spotify_redirect_uri,
                "scope": settings.spotify_scopes,
                "state": state,
                "show_dialog": "true",
            }
        )
        return f"{self.auth_base_url}/authorize?{query}"

    def _bearer_headers(self, access_token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {access_token}"}

    async def _fetch_public_playlist_tracks(self, playlist_id: str) -> list[TrackSummary]:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            response = await client.get(f"{self.public_base_url}/playlist/{playlist_id}")
            if response.status_code != 200:
                raise HTTPException(
                    status_code=response.status_code,
                    detail=f"Spotify public playlist page error: {response.text[:200]}",
                )

        pattern = re.compile(
            r'href="/track/(?P<id>[A-Za-z0-9]+)".*?'
            r'id="listrow-title-track-spotify:track:(?P=id)-\d+">.*?'
            r'<span class="ListRowTitle__LineClamp-sc-1xe2if1-0 jjpOuK">(?P<name>.*?)</span>.*?'
            r'<span class="e-91000-text encore-text-body-small encore-internal-color-text-subdued" data-encore-id="text">(?P<artists>.*?)</span>',
            re.S,
        )

        tracks: list[TrackSummary] = []
        seen_ids: set[str] = set()
        for match in pattern.finditer(response.text):
            track_id = match.group("id")
            if track_id in seen_ids:
                continue
            seen_ids.add(track_id)
            track_name = html.unescape(match.group("name")).strip()
            artist_blob = html.unescape(re.sub(r"<.*?>", "", match.group("artists"))).strip()
            artist_names = [name.strip() for name in artist_blob.split(",") if name.strip()]
            tracks.append(
                TrackSummary(
                    id=track_id,
                    name=track_name,
                    artists=[TrackArtist(name=name) for name in artist_names] or [TrackArtist(name="Unknown artist")],
                    album_name=None,
                    spotify_url=f"https://open.spotify.com/track/{track_id}",
                    preview_url=None,
                    popularity=None,
                    image_url=None,
                    audio_features=None,
                )
            )

        if not tracks:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Could not parse playlist tracks from public Spotify page.",
            )
        return tracks

    def _to_track_summary(self, item: dict[str, Any], audio_features: dict[str, Any] | None = None) -> TrackSummary:
        album = item.get("album") or {}
        images = album.get("images") or []
        return TrackSummary(
            id=item["id"],
            name=item["name"],
            artists=[TrackArtist(id=artist.get("id"), name=artist["name"]) for artist in item.get("artists", [])],
            album_name=album.get("name"),
            spotify_url=(item.get("external_urls") or {}).get("spotify"),
            preview_url=item.get("preview_url"),
            popularity=item.get("popularity"),
            image_url=images[0].get("url") if images else None,
            audio_features=AudioFeatures(**audio_features) if audio_features else None,
        )

    def _to_playlist_option(self, item: dict[str, Any]) -> PlaylistOption:
        images = item.get("images") or []
        owner = item.get("owner") or {}
        tracks = item.get("tracks") or {}
        return PlaylistOption(
            id=item["id"],
            name=item["name"],
            owner_name=owner.get("display_name") or owner.get("id"),
            track_total=tracks.get("total", 0),
            image_url=images[0].get("url") if images else None,
        )

    async def get_current_user_playlists(self, access_token: str) -> list[PlaylistOption]:
        items: list[PlaylistOption] = []
        next_url = f"{self.api_base_url}/me/playlists?limit=50"
        while next_url:
            payload = await self._request("GET", next_url, headers=self._bearer_headers(access_token))
            items.extend(self._to_playlist_option(item) for item in payload.get("items", []))
            next_url = payload.get("next")
        return items

    async def get_current_user_profile(self, access_token: str) -> dict[str, Any]:
        payload = await self._request(
            "GET",
            f"{self.api_base_url}/me",
            headers=self._bearer_headers(access_token),
        )
        return {
            "id": payload.get("id"),
            "display_name": payload.get("display_name"),
            "product": payload.get("product"),
            "country": payload.get("country"),
        }

    async def get_playlist(self, access_token: str, playlist_id: str) -> PlaylistOption:
        try:
            payload = await self._request(
                "GET",
                f"{self.api_base_url}/playlists/{playlist_id}",
                headers=self._bearer_headers(access_token),
                params={"fields": "id,name,images,owner(display_name,id),tracks(total)"},
            )
        except HTTPException as exc:
            if exc.status_code != status.HTTP_403_FORBIDDEN:
                raise
            # Fallback for public playlists when user token does not have enough scope.
            app_token = await self.get_client_credentials_token()
            payload = await self._request(
                "GET",
                f"{self.api_base_url}/playlists/{playlist_id}",
                headers=self._bearer_headers(app_token),
                params={"fields": "id,name,images,owner(display_name,id),tracks(total)"},
            )
        return self._to_playlist_option(payload)

    async def get_playlist_tracks(self, access_token: str, playlist_id: str) -> list[TrackSummary]:
        async def _fetch_with_token(token: str) -> list[TrackSummary]:
            tracks: list[TrackSummary] = []
            next_url = f"{self.api_base_url}/playlists/{playlist_id}/tracks?limit=100"
            while next_url:
                payload = await self._request("GET", next_url, headers=self._bearer_headers(token))
                for item in payload.get("items", []):
                    track = item.get("track")
                    if not track or not track.get("id"):
                        continue
                    tracks.append(self._to_track_summary(track))
                next_url = payload.get("next")
            return tracks

        async def _fetch_embedded_with_token(token: str) -> list[TrackSummary]:
            tracks: list[TrackSummary] = []
            payload = await self._request(
                "GET",
                f"{self.api_base_url}/playlists/{playlist_id}",
                headers=self._bearer_headers(token),
                params={
                    "fields": "tracks(items(track(id,name,artists(id,name),album(name,images),external_urls,preview_url,popularity)),next)",
                },
            )
            tracks_block = payload.get("tracks") or {}
            for item in tracks_block.get("items", []):
                track = item.get("track")
                if not track or not track.get("id"):
                    continue
                tracks.append(self._to_track_summary(track))

            next_url = tracks_block.get("next")
            while next_url:
                try:
                    page = await self._request("GET", next_url, headers=self._bearer_headers(token))
                except HTTPException as exc:
                    if exc.status_code == status.HTTP_403_FORBIDDEN:
                        break
                    raise
                for item in page.get("items", []):
                    track = item.get("track")
                    if not track or not track.get("id"):
                        continue
                    tracks.append(self._to_track_summary(track))
                next_url = page.get("next")

            return tracks

        try:
            return await _fetch_with_token(access_token)
        except HTTPException as user_exc:
            if user_exc.status_code != status.HTTP_403_FORBIDDEN:
                raise
            try:
                embedded_tracks = await _fetch_embedded_with_token(access_token)
                if embedded_tracks:
                    return embedded_tracks
            except HTTPException:
                pass

            # Fallback for public playlists when user token does not have enough scope.
            app_token = await self.get_client_credentials_token()
            try:
                return await _fetch_with_token(app_token)
            except HTTPException as app_exc:
                try:
                    public_tracks = await self._fetch_public_playlist_tracks(playlist_id)
                    if public_tracks:
                        return public_tracks
                except HTTPException:
                    pass
                try:
                    embedded_tracks = await _fetch_embedded_with_token(app_token)
                    if embedded_tracks:
                        return embedded_tracks
                except HTTPException:
                    pass
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=(
                        "Brak dostepu do tej playlisty. Wyloguj i zaloguj sie ponownie, "
                        "a jesli playlista jest prywatna upewnij sie, ze Twoje konto ma do niej dostep. "
                        "Jesli aplikacja Spotify jest w trybie Development, dodaj konto testowe w Dashboard -> Users and Access. "
                        f"Spotify user-token detail: {user_exc.detail} | Spotify app-token detail: {app_exc.detail}"
                    ),
                )

    async def get_tracks(self, access_token: str, track_ids: list[str]) -> list[TrackSummary]:
        payload = await self._request(
            "GET",
            f"{self.api_base_url}/tracks",
            headers=self._bearer_headers(access_token),
            params={"ids": ",".join(track_ids[:50])},
        )
        return [self._to_track_summary(item) for item in payload.get("tracks", []) if item and item.get("id")]

    async def search_tracks(self, access_token: str, query: str, limit: int = 10) -> list[TrackSummary]:
        safe_limit = max(1, min(int(limit), 10))
        payload = await self._request(
            "GET",
            f"{self.api_base_url}/search",
            headers=self._bearer_headers(access_token),
            params={"q": query, "type": "track", "limit": safe_limit},
        )
        items = ((payload.get("tracks") or {}).get("items")) or []
        return [self._to_track_summary(item) for item in items if item.get("id")]

    async def get_audio_features(self, access_token: str, track_ids: list[str]) -> dict[str, dict[str, Any]]:
        features_by_id: dict[str, dict[str, Any]] = {}
        for index in range(0, len(track_ids), 100):
            chunk = track_ids[index : index + 100]
            payload = await self._request(
                "GET",
                f"{self.api_base_url}/audio-features",
                headers=self._bearer_headers(access_token),
                params={"ids": ",".join(chunk)},
            )
            for feature in payload.get("audio_features", []):
                if feature and feature.get("id"):
                    features_by_id[feature["id"]] = feature
        return features_by_id

    async def get_recommendations(
        self,
        access_token: str,
        *,
        seed_track_ids: list[str],
        limit: int,
        targets: dict[str, float],
    ) -> list[TrackSummary]:
        # Keep recommendation limit conservative to avoid Spotify rejecting larger values in restricted apps.
        safe_limit = max(1, min(int(limit), 20))
        params: dict[str, Any] = {"limit": safe_limit, **targets}
        params["seed_tracks"] = ",".join(seed_track_ids[:5])
        payload = await self._request(
            "GET",
            f"{self.api_base_url}/recommendations",
            headers=self._bearer_headers(access_token),
            params=params,
        )
        return [self._to_track_summary(item) for item in payload.get("tracks", []) if item.get("id")]

    async def get_artist_genres(self, access_token: str, artist_ids: list[str]) -> dict[str, list[str]]:
        """Return dict mapping artist IDs to their genre lists."""
        genres_by_id: dict[str, list[str]] = {}
        for index in range(0, len(artist_ids), 50):
            chunk = artist_ids[index : index + 50]
            payload = await self._request(
                "GET",
                f"{self.api_base_url}/artists",
                headers=self._bearer_headers(access_token),
                params={"ids": ",".join(chunk)},
            )
            for artist in payload.get("artists", []):
                if artist and artist.get("id"):
                    genres_by_id[artist["id"]] = artist.get("genres", [])
        return genres_by_id


spotify_client = SpotifyClient()