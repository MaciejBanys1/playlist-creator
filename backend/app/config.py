from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv


ROOT_DIR = Path(__file__).resolve().parents[2]
load_dotenv(ROOT_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    spotify_client_id: str = os.getenv("SPOTIFY_CLIENT_ID", "")
    spotify_client_secret: str = os.getenv("SPOTIFY_CLIENT_SECRET", "")
    spotify_redirect_uri: str = os.getenv("SPOTIFY_REDIRECT_URI", "http://127.0.0.1:8000/api/auth/callback")
    spotify_scopes: str = os.getenv(
        "SPOTIFY_SCOPES",
        "playlist-read-private playlist-read-collaborative",
    )
    frontend_url: str = os.getenv("FRONTEND_URL", "http://127.0.0.1:8000")
    app_name: str = os.getenv("APP_NAME", "Playlist Creator")
    cookie_secure: bool = os.getenv("COOKIE_SECURE", "false").lower() == "true"

    @property
    def root_dir(self) -> Path:
        return ROOT_DIR

    @property
    def frontend_dir(self) -> Path:
        return self.root_dir / "frontend"

    @property
    def spotify_configured(self) -> bool:
        return bool(self.spotify_client_id and self.spotify_client_secret)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()