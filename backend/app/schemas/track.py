from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class TrackArtist(BaseModel):
    id: str | None = None
    name: str


class AudioFeatures(BaseModel):
    acousticness: float | None = None
    danceability: float | None = None
    energy: float | None = None
    instrumentalness: float | None = None
    liveness: float | None = None
    loudness: float | None = None
    speechiness: float | None = None
    tempo: float | None = None
    valence: float | None = None
    duration_ms: int | None = None
    key: int | None = None
    mode: int | None = None
    time_signature: int | None = None


class TrackSummary(BaseModel):
    id: str
    name: str
    artists: list[TrackArtist]
    album_name: str | None = None
    spotify_url: str | None = None
    preview_url: str | None = None
    popularity: int | None = None
    image_url: str | None = None
    audio_features: AudioFeatures | None = None


class FeatureDeviation(BaseModel):
    feature: str
    label: str
    delta: float
    direction: Literal["higher", "lower"]


class ScoredTrack(BaseModel):
    track: TrackSummary
    distance: float = Field(..., ge=0)
    fit_score: float = Field(..., ge=0, le=1)
    deviations: list[FeatureDeviation] = Field(default_factory=list)