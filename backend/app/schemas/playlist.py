from __future__ import annotations

from pydantic import BaseModel, Field

from backend.app.schemas.track import ScoredTrack, TrackSummary


class PlaylistOption(BaseModel):
    id: str
    name: str
    owner_name: str | None = None
    track_total: int = 0
    image_url: str | None = None


class PlaylistProfile(BaseModel):
    feature_means: dict[str, float]
    feature_spread: dict[str, float]
    cohesion_score: float = Field(..., ge=0, le=1)


class PlaylistAnalysisResponse(BaseModel):
    playlist: PlaylistOption
    track_count: int
    profile: PlaylistProfile
    outliers: list[ScoredTrack]
    recommended_tracks: list[ScoredTrack]


class ManualRecommendationRequest(BaseModel):
    track_ids: list[str] = Field(min_length=1, max_length=5)
    seed_tracks: list[TrackSummary] = Field(default_factory=list, max_length=5)
    limit: int = Field(default=20, ge=1, le=50)


class ManualRecommendationResponse(BaseModel):
    seed_tracks: list[TrackSummary]
    profile: PlaylistProfile
    recommended_tracks: list[ScoredTrack]


class SearchTracksResponse(BaseModel):
    results: list[TrackSummary]