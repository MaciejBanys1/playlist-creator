from __future__ import annotations

import math
import statistics
from dataclasses import dataclass

from backend.app.schemas.playlist import PlaylistProfile
from backend.app.schemas.track import FeatureDeviation, ScoredTrack, TrackSummary

FEATURE_LABELS = {
    "danceability": "Danceability",
    "energy": "Energy",
    "acousticness": "Acousticness",
    "instrumentalness": "Instrumentalness",
    "liveness": "Liveness",
    "speechiness": "Speechiness",
    "valence": "Mood",
    "tempo": "Tempo",
    "loudness": "Loudness",
}

FEATURE_RANGES = {
    "danceability": (0.0, 1.0),
    "energy": (0.0, 1.0),
    "acousticness": (0.0, 1.0),
    "instrumentalness": (0.0, 1.0),
    "liveness": (0.0, 1.0),
    "speechiness": (0.0, 1.0),
    "valence": (0.0, 1.0),
    "tempo": (40.0, 220.0),
    "loudness": (-40.0, 0.0),
}

FEATURE_WEIGHTS = {
    "danceability": 1.1,
    "energy": 1.25,
    "acousticness": 1.0,
    "instrumentalness": 0.75,
    "liveness": 0.7,
    "speechiness": 0.7,
    "valence": 1.0,
    "tempo": 0.9,
    "loudness": 0.8,
}

DEFAULT_SPREAD = {
    "danceability": 0.08,
    "energy": 0.1,
    "acousticness": 0.1,
    "instrumentalness": 0.08,
    "liveness": 0.08,
    "speechiness": 0.05,
    "valence": 0.1,
    "tempo": 12.0,
    "loudness": 4.0,
}


@dataclass(frozen=True)
class AnalysisSnapshot:
    profile: PlaylistProfile
    scored_tracks: list[ScoredTrack]
    representative_tracks: list[TrackSummary]


def _clamp(value: float, bounds: tuple[float, float]) -> float:
    low, high = bounds
    return max(low, min(high, value))


def _feature_value(track: TrackSummary, feature: str) -> float | None:
    if track.audio_features is None:
        return None
    return getattr(track.audio_features, feature)


def _normalize(feature: str, value: float) -> float:
    low, high = FEATURE_RANGES[feature]
    if high == low:
        return 0.0
    return (_clamp(value, (low, high)) - low) / (high - low)


def _distance(track: TrackSummary, centroid: dict[str, float]) -> float:
    total = 0.0
    weight_sum = 0.0
    for feature, weight in FEATURE_WEIGHTS.items():
        value = _feature_value(track, feature)
        if value is None:
            continue
        normalized = _normalize(feature, value)
        delta = normalized - centroid[feature]
        total += weight * delta * delta
        weight_sum += weight
    if weight_sum == 0:
        return 1.0
    return math.sqrt(total / weight_sum)


def _fit_score(distance: float) -> float:
    return max(0.0, min(1.0, 1.0 - distance))


def _normalized_spread(profile: PlaylistProfile) -> float:
    spreads: list[float] = []
    for feature, (low, high) in FEATURE_RANGES.items():
        if high == low:
            continue
        spread = profile.feature_spread.get(feature)
        if spread is None:
            continue
        spreads.append(max(0.0, min(1.0, spread / (high - low))))
    if not spreads:
        return 0.0
    return statistics.fmean(spreads)


def _vibe_distance_limit(profile: PlaylistProfile) -> float:
    # More cohesive seeds should produce tighter recommendation boundaries.
    cohesion = max(0.0, min(1.0, profile.cohesion_score))
    spread = _normalized_spread(profile)
    limit = 0.22 + (1.0 - cohesion) * 0.16 + spread * 0.08
    return max(0.2, min(0.4, limit))


def _describe_deviations(track: TrackSummary, centroid: dict[str, float]) -> list[FeatureDeviation]:
    deviations: list[FeatureDeviation] = []
    for feature in FEATURE_WEIGHTS:
        value = _feature_value(track, feature)
        if value is None:
            continue
        delta = _normalize(feature, value) - centroid[feature]
        deviations.append(
            FeatureDeviation(
                feature=feature,
                label=FEATURE_LABELS[feature],
                delta=round(abs(delta), 3),
                direction="higher" if delta >= 0 else "lower",
            )
        )
    deviations.sort(key=lambda item: item.delta, reverse=True)
    return [item for item in deviations if item.delta > 0.04][:3]


def analyze_tracks(tracks: list[TrackSummary]) -> AnalysisSnapshot:
    eligible_tracks = [track for track in tracks if track.audio_features is not None]
    if not eligible_tracks:
        raise ValueError("No audio features available for analysis.")

    feature_means: dict[str, float] = {}
    feature_spread: dict[str, float] = {}
    centroid: dict[str, float] = {}

    for feature in FEATURE_WEIGHTS:
        raw_values = [value for value in (_feature_value(track, feature) for track in eligible_tracks) if value is not None]
        if not raw_values:
            continue
        mean_value = statistics.fmean(raw_values)
        spread_value = statistics.pstdev(raw_values) if len(raw_values) > 1 else 0.0
        feature_means[feature] = round(mean_value, 4)
        feature_spread[feature] = round(spread_value, 4)
        centroid[feature] = _normalize(feature, mean_value)

    scored_tracks: list[ScoredTrack] = []
    distances: list[float] = []
    for track in eligible_tracks:
        distance = _distance(track, centroid)
        distances.append(distance)
        scored_tracks.append(
            ScoredTrack(
                track=track,
                distance=round(distance, 4),
                fit_score=round(_fit_score(distance), 4),
                deviations=_describe_deviations(track, centroid),
            )
        )

    mean_distance = statistics.fmean(distances)
    distance_spread = statistics.pstdev(distances) if len(distances) > 1 else 0.0
    threshold = mean_distance + max(distance_spread * 0.75, 0.05)

    scored_tracks.sort(key=lambda item: item.distance, reverse=True)
    outliers = [track for track in scored_tracks if track.distance >= threshold]
    if len(outliers) > max(1, len(scored_tracks) // 3):
        outliers = outliers[: max(1, len(scored_tracks) // 4)]

    representative_tracks = [item.track for item in sorted(scored_tracks, key=lambda item: item.distance)[:5]]
    cohesion_score = max(0.0, min(1.0, 1.0 - mean_distance))
    profile = PlaylistProfile(
        feature_means=feature_means,
        feature_spread=feature_spread,
        cohesion_score=round(cohesion_score, 4),
    )
    return AnalysisSnapshot(profile=profile, scored_tracks=scored_tracks, representative_tracks=representative_tracks)


def build_recommendation_targets(profile: PlaylistProfile) -> dict[str, float]:
    targets: dict[str, float] = {}
    cohesion = max(0.0, min(1.0, profile.cohesion_score))
    spread_scale = 0.45 + (1.0 - cohesion) * 0.45
    for feature, mean_value in profile.feature_means.items():
        if feature not in FEATURE_RANGES:
            continue
        spread = profile.feature_spread.get(feature, 0.0) or DEFAULT_SPREAD[feature]
        bounds = FEATURE_RANGES[feature]
        targets[f"target_{feature}"] = round(_clamp(mean_value, bounds), 4)
        targets[f"min_{feature}"] = round(_clamp(mean_value - spread * spread_scale, bounds), 4)
        targets[f"max_{feature}"] = round(_clamp(mean_value + spread * spread_scale, bounds), 4)
    return targets


def rerank_candidates(
    candidates: list[TrackSummary],
    profile: PlaylistProfile,
    excluded_track_ids: set[str] | None = None,
) -> list[ScoredTrack]:
    excluded_track_ids = excluded_track_ids or set()
    centroid = {
        feature: _normalize(feature, mean_value)
        for feature, mean_value in profile.feature_means.items()
        if feature in FEATURE_RANGES
    }
    ranked: list[ScoredTrack] = []
    for candidate in candidates:
        if candidate.id in excluded_track_ids or candidate.audio_features is None:
            continue
        distance = _distance(candidate, centroid)
        ranked.append(
            ScoredTrack(
                track=candidate,
                distance=round(distance, 4),
                fit_score=round(_fit_score(distance), 4),
                deviations=_describe_deviations(candidate, centroid),
            )
        )
    ranked.sort(key=lambda item: item.distance)

    if not ranked:
        return ranked

    strict_limit = _vibe_distance_limit(profile)
    strict = [item for item in ranked if item.distance <= strict_limit]
    if len(strict) >= 3:
        return strict

    relaxed_limit = min(0.45, strict_limit + 0.06)
    relaxed = [item for item in ranked if item.distance <= relaxed_limit]
    if relaxed:
        return relaxed

    return ranked[: max(1, min(5, len(ranked)))]