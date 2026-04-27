from __future__ import annotations

import random
import statistics

from fastapi import APIRouter, HTTPException, Query, Request, Response, status

from backend.app.api.dependencies import require_user_access_token
from backend.app.schemas.playlist import PlaylistAnalysisResponse, PlaylistProfile
from backend.app.schemas.track import ScoredTrack, TrackSummary
from backend.app.services.analysis import analyze_tracks, build_recommendation_targets, rerank_candidates
from backend.app.services.spotify_client import spotify_client

router = APIRouter(prefix="/api/playlists", tags=["playlists"])

MIN_POPULARITY = 30  # ~10-15k+ streams
ARTIST_WEIGHT = 0.35
POPULARITY_WEIGHT = 0.65


def _attach_audio_features(tracks, features_by_id):
    enriched = []
    for track in tracks:
        if track.id in features_by_id:
            enriched.append(track.model_copy(update={"audio_features": features_by_id[track.id]}))
        else:
            enriched.append(track)
    return enriched


async def _get_audio_features_with_fallback(preferred_token: str, track_ids: list[str]) -> dict[str, dict]:
    try:
        return await spotify_client.get_audio_features(preferred_token, track_ids)
    except HTTPException as exc:
        if exc.status_code != status.HTTP_403_FORBIDDEN:
            raise
    app_token = await spotify_client.get_client_credentials_token()
    return await spotify_client.get_audio_features(app_token, track_ids)


async def _get_recommendations_with_fallback(
    preferred_token: str,
    *,
    seed_track_ids: list[str],
    limit: int,
    targets: dict[str, float],
):
    try:
        return await spotify_client.get_recommendations(
            preferred_token,
            seed_track_ids=seed_track_ids,
            limit=limit,
            targets=targets,
        )
    except HTTPException as exc:
        if exc.status_code != status.HTTP_403_FORBIDDEN:
            raise
    app_token = await spotify_client.get_client_credentials_token()
    return await spotify_client.get_recommendations(
        app_token,
        seed_track_ids=seed_track_ids,
        limit=limit,
        targets=targets,
    )


def _extract_unique_artist_ids(tracks: list[TrackSummary]) -> list[str]:
    artist_ids: list[str] = []
    for track in tracks:
        for artist in track.artists:
            if artist.id and artist.id not in artist_ids:
                artist_ids.append(artist.id)
    return artist_ids


def _genre_markers(genres: list[str]) -> set[str]:
    markers: set[str] = set()
    for raw_genre in genres:
        genre = raw_genre.lower()
        if any(token in genre for token in ("hip hop", "hip-hop", "rap", "trap", "drill", "grime", "boom bap")):
            markers.add("hiphop")
        if "pop" in genre:
            markers.add("pop")
        if any(token in genre for token in ("rock", "metal", "punk")):
            markers.add("rock")
        if any(token in genre for token in ("r&b", "rnb", "soul", "neo soul")):
            markers.add("rnb")
        if any(token in genre for token in ("electronic", "edm", "house", "techno", "trance")):
            markers.add("electronic")
    return markers


async def _get_artist_genres_with_fallback(access_token: str, artist_ids: list[str]) -> dict[str, list[str]]:
    try:
        return await spotify_client.get_artist_genres(access_token, artist_ids)
    except HTTPException as exc:
        if exc.status_code not in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN):
            return {}
    try:
        app_token = await spotify_client.get_client_credentials_token()
        return await spotify_client.get_artist_genres(app_token, artist_ids)
    except HTTPException:
        return {}


async def _filter_candidates_by_seed_genres(
    access_token: str,
    seed_tracks: list[TrackSummary],
    candidates: list[TrackSummary],
) -> list[TrackSummary]:
    if not seed_tracks or not candidates:
        return candidates

    seed_artist_ids = _extract_unique_artist_ids(seed_tracks)
    candidate_artist_ids = _extract_unique_artist_ids(candidates)
    if not seed_artist_ids or not candidate_artist_ids:
        return candidates

    seed_genres_by_artist = await _get_artist_genres_with_fallback(access_token, seed_artist_ids)
    seed_genres = [genre.lower() for genres in seed_genres_by_artist.values() for genre in genres]
    seed_markers = _genre_markers(seed_genres)
    if not seed_genres and not seed_markers:
        return candidates

    candidate_genres_by_artist = await _get_artist_genres_with_fallback(access_token, candidate_artist_ids)
    seed_genre_set = set(seed_genres)
    filtered: list[TrackSummary] = []
    for candidate in candidates:
        track_genres: list[str] = []
        for artist in candidate.artists:
            if artist.id:
                track_genres.extend(candidate_genres_by_artist.get(artist.id, []))
        track_genres = [genre.lower() for genre in track_genres]
        if not track_genres:
            continue
        track_markers = _genre_markers(track_genres)
        if seed_markers and track_markers.intersection(seed_markers):
            filtered.append(candidate)
            continue
        if seed_genre_set.intersection(track_genres):
            filtered.append(candidate)

    # Keep strict filtering unless it would collapse to near-empty recommendations.
    if len(filtered) >= max(3, min(8, len(candidates) // 3)):
        return filtered
    return filtered if filtered else candidates


async def _discover_candidates_by_genre(
    access_token: str,
    seed_tracks: list[TrackSummary],
    desired_count: int,
) -> list[TrackSummary]:
    # Extract artist IDs from seeds and get their genres
    artist_ids = _extract_unique_artist_ids(seed_tracks)
    
    # Fallback if no artist IDs
    if not artist_ids:
        generic_keywords = ["music", "song", "beat", "groove", "sound", "track", "audio", "pop", "dance", "rhythm"]
        random.shuffle(generic_keywords)
        search_keywords = generic_keywords[:3]
    else:
        # Get genres for seed artists
        try:
            genres_dict = await _get_artist_genres_with_fallback(access_token, artist_ids)
            all_genres: list[str] = []
            for genres_list in genres_dict.values():
                all_genres.extend(genres_list)
            all_genres = list(dict.fromkeys(all_genres))  # Remove duplicates while preserving order
            search_keywords = all_genres[:5] if all_genres else ["music", "beat", "song"]
        except HTTPException:
            search_keywords = ["music", "beat", "song"]
    
    candidates: dict[str, TrackSummary] = {}
    all_found: dict[str, TrackSummary] = {}  # Fallback without popularity filter
    
    for keyword in search_keywords:
        query = keyword
        try:
            found = await spotify_client.search_tracks(access_token, query, limit=min(10, max(6, desired_count // 2)))
        except HTTPException as exc:
            if exc.status_code != status.HTTP_403_FORBIDDEN:
                raise
            app_token = await spotify_client.get_client_credentials_token()
            found = await spotify_client.search_tracks(app_token, query, limit=min(10, max(6, desired_count // 2)))
        for track in found:
            all_found[track.id] = track
            if track.popularity is not None and track.popularity >= MIN_POPULARITY:
                candidates[track.id] = track
                if len(candidates) >= desired_count:
                    break
        if len(candidates) >= desired_count:
            break

    # Fallback: if insufficient candidates after filtering, use unfiltered results
    if len(candidates) < desired_count // 2:
        candidates = all_found

    genre_filtered = await _filter_candidates_by_seed_genres(access_token, seed_tracks, list(candidates.values()))
    return genre_filtered[:desired_count]


def _fallback_profile_from_tracks(tracks: list[TrackSummary]) -> PlaylistProfile:
    popularity_values = [track.popularity for track in tracks if track.popularity is not None]
    mean_popularity = statistics.fmean(popularity_values) if popularity_values else 50.0
    spread_popularity = statistics.pstdev(popularity_values) if len(popularity_values) > 1 else 15.0
    return PlaylistProfile(
        feature_means={"popularity": round(mean_popularity, 4)},
        feature_spread={"popularity": round(spread_popularity, 4)},
        cohesion_score=0.52,
    )


def _metadata_outliers(tracks: list[TrackSummary], limit: int) -> list[ScoredTrack]:
    artist_freq: dict[str, int] = {}
    for track in tracks:
        for artist in track.artists:
            key = artist.name.lower()
            artist_freq[key] = artist_freq.get(key, 0) + 1

    popularity_values = [track.popularity for track in tracks if track.popularity is not None]
    mean_popularity = statistics.fmean(popularity_values) if popularity_values else 50.0

    scored: list[ScoredTrack] = []
    for track in tracks:
        artists = [artist.name.lower() for artist in track.artists]
        rarity = 1.0 - max((artist_freq.get(name, 0) for name in artists), default=1) / max(1, len(tracks))
        popularity = track.popularity if track.popularity is not None else mean_popularity
        pop_delta = min(abs(popularity - mean_popularity) / 100.0, 1.0)
        distance = max(0.0, min(1.0, ARTIST_WEIGHT * rarity + POPULARITY_WEIGHT * pop_delta))
        scored.append(
            ScoredTrack(
                track=track,
                distance=round(distance, 4),
                fit_score=round(1.0 - distance, 4),
                deviations=[],
            )
        )

    scored.sort(key=lambda item: item.distance, reverse=True)
    return scored[: max(1, min(limit, len(scored)))]


def _metadata_recommendations(candidates: list[TrackSummary], seed_tracks: list[TrackSummary], limit: int) -> list[ScoredTrack]:
    seed_ids = {track.id for track in seed_tracks}
    popularity_values = [track.popularity for track in seed_tracks if track.popularity is not None]
    mean_popularity = statistics.fmean(popularity_values) if popularity_values else 50.0

    ranked: list[ScoredTrack] = []
    for candidate in candidates:
        if candidate.id in seed_ids:
            continue
        candidate_popularity = candidate.popularity if candidate.popularity is not None else mean_popularity
        pop_score = 1.0 - min(abs(candidate_popularity - mean_popularity) / 100.0, 1.0)
        fit_score = max(0.0, min(1.0, POPULARITY_WEIGHT * pop_score))
        ranked.append(
            ScoredTrack(
                track=candidate,
                distance=round(1.0 - fit_score, 4),
                fit_score=round(fit_score, 4),
                deviations=[],
            )
        )

    ranked.sort(key=lambda item: item.distance)
    return ranked[:limit]


@router.get("")
async def list_playlists(request: Request, response: Response):
    access_token = await require_user_access_token(request, response)
    return await spotify_client.get_current_user_playlists(access_token)


@router.get("/{playlist_id}/analysis", response_model=PlaylistAnalysisResponse)
async def analyze_playlist(
    playlist_id: str,
    request: Request,
    response: Response,
    limit: int = Query(default=20, ge=1, le=50),
) -> PlaylistAnalysisResponse:
    access_token = await require_user_access_token(request, response)
    try:
        playlist = await spotify_client.get_playlist(access_token, playlist_id)
    except HTTPException as exc:
        raise HTTPException(exc.status_code, detail=f"playlist_fetch_failed: {exc.detail}") from exc

    try:
        tracks = await spotify_client.get_playlist_tracks(access_token, playlist_id)
    except HTTPException as exc:
        raise HTTPException(exc.status_code, detail=f"playlist_tracks_failed: {exc.detail}") from exc

    if not tracks:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Ta playlista nie zawiera analitycznych utworow (np. lokalne pliki, usuniete pozycje lub brak dostepnych track_id)."
            ),
        )

    try:
        features = await _get_audio_features_with_fallback(access_token, [track.id for track in tracks])
    except HTTPException as exc:
        if exc.status_code != status.HTTP_403_FORBIDDEN:
            raise HTTPException(exc.status_code, detail=f"audio_features_failed: {exc.detail}") from exc
        fallback_candidates = await _discover_candidates_by_genre(
            access_token,
            tracks[:5],
            desired_count=min(limit * 3, 60),
        )
        return PlaylistAnalysisResponse(
            playlist=playlist,
            track_count=len(tracks),
            profile=_fallback_profile_from_tracks(tracks),
            outliers=_metadata_outliers(tracks, limit),
            recommended_tracks=_metadata_recommendations(fallback_candidates, tracks, limit),
        )
    enriched_tracks = _attach_audio_features(tracks, features)

    try:
        snapshot = analyze_tracks(enriched_tracks)
    except ValueError as exc:
        fallback_candidates = await _discover_candidates_by_genre(
            access_token,
            tracks[:5],
            desired_count=min(limit * 3, 60),
        )
        return PlaylistAnalysisResponse(
            playlist=playlist,
            track_count=len(tracks),
            profile=_fallback_profile_from_tracks(tracks),
            outliers=_metadata_outliers(tracks, limit),
            recommended_tracks=_metadata_recommendations(fallback_candidates, tracks, limit),
        )

    seeds = [track.id for track in snapshot.representative_tracks][:5]
    if not seeds:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Nie udalo sie wybrac seedow do rekomendacji dla tej playlisty.",
        )

    targets = build_recommendation_targets(snapshot.profile)
    try:
        recommendation_candidates = await _get_recommendations_with_fallback(
            access_token,
            seed_track_ids=seeds,
            limit=min(limit * 3, 60),
            targets=targets,
        )
    except HTTPException as exc:
        if exc.status_code != status.HTTP_403_FORBIDDEN:
            raise HTTPException(exc.status_code, detail=f"recommendations_failed: {exc.detail}") from exc
        try:
            recommendation_candidates = await _discover_candidates_by_genre(
                access_token,
                snapshot.representative_tracks,
                desired_count=min(limit * 3, 60),
            )
        except HTTPException as discover_exc:
            raise HTTPException(
                discover_exc.status_code,
                detail=f"recommendations_fallback_failed: {discover_exc.detail}",
            ) from discover_exc

    recommendation_candidates = await _filter_candidates_by_seed_genres(
        access_token,
        snapshot.representative_tracks,
        recommendation_candidates,
    )

    if not recommendation_candidates:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Nie znaleziono kandydatow do rekomendacji dla tej playlisty.",
        )
    try:
        recommendation_features = await _get_audio_features_with_fallback(
            access_token,
            [track.id for track in recommendation_candidates],
        )
    except HTTPException as exc:
        raise HTTPException(exc.status_code, detail=f"recommendation_features_failed: {exc.detail}") from exc
    recommendation_candidates = _attach_audio_features(recommendation_candidates, recommendation_features)
    reranked = rerank_candidates(
        recommendation_candidates,
        snapshot.profile,
        excluded_track_ids={track.id for track in tracks},
    )[:limit]

    return PlaylistAnalysisResponse(
        playlist=playlist,
        track_count=len(tracks),
        profile=snapshot.profile,
        outliers=snapshot.scored_tracks[: max(1, min(limit, len(snapshot.scored_tracks)))],
        recommended_tracks=reranked,
    )