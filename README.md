# Playlist Creator

Inteligentny asystent playlisty Spotify z analizą audio i rekomendacjami muzycznymi. Aplikacja pozwala na:

- 🎵 Import playlist z konta Spotify poprzez OAuth
- 🎯 Ręczne seedowanie kilkoma wybranymi utworami
- 🤖 Inteligentne rekomendacje oparte na profilu audio
- 📊 Identyfikacja utworów niepasujących do playlisty
- 📈 Wizualizacja profilu audio i dystansów outlierów
- ⚡ Lokalny reranking kandydatów z API Spotify

## Architektura

- `backend/app/main.py` uruchamia FastAPI i serwuje frontend statyczny.
- `backend/app/api` zawiera endpointy OAuth, playlist i ręcznych seedów.
- `backend/app/services/spotify_client.py` integruje się ze Spotify Web API.
- `backend/app/services/analysis.py` liczy profil playlisty, outliery i reranking rekomendacji.
- `frontend` zawiera prosty interfejs HTML/CSS/JS bez procesu builda.

## Wymagania

- Python 3.11+
- Konto Spotify Developer i zarejestrowana aplikacja

W panelu Spotify Developer ustaw redirect URI na:

`http://127.0.0.1:8000/api/auth/callback`

## Konfiguracja

1. Skopiuj `.env.example` do `.env`.
2. Uzupełnij `SPOTIFY_CLIENT_ID` i `SPOTIFY_CLIENT_SECRET`.
3. Zainstaluj zależności:

```bash
pip install -r backend/requirements.txt
```

4. Uruchom aplikację z katalogu projektu:

```bash
uvicorn backend.app.main:app --reload
```

5. Otwórz w przeglądarce:

```text
http://127.0.0.1:8000
```

## Funkcjonalności

- ✅ Spotify OAuth z sesją cookie
- ✅ Import i analiza playlist użytkownika
- ✅ Wyszukiwanie i seedowanie utworów
- ✅ Pobieranie i analiza audio features
- ✅ Scoring podobieństwa i detekcja outlierów
- ✅ Reranking rekomendacji Spotify w oparciu o profil playlisty

## Potencjalne ulepszenia

- Zapis rekomendowanych utworów bezpośrednio do nowej playlisty Spotify
- Cache audio features i wyników analizy
- Grupowanie playlisty na mikro-klastry dla lepszej analizy
- Rozszerzona heurystyka detekcji outlierów
- Dodanie testów jednostkowych i integracyjnych
