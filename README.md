# Playlist Creator

Webowe MVP w Pythonie do analizy playlist Spotify. Aplikacja potrafi:

- pobrać playlistę z konta Spotify po OAuth,
- przyjąć ręcznie podane seedy w postaci kilku utworów,
- zaproponować podobne piosenki na podstawie profilu audio,
- wskazać utwory, które najmniej pasują do playlisty,
- pokazać wizualizację średniego profilu playlisty i dystansów outlierów.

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

## Co już działa

- Spotify OAuth z cookie session po stronie backendu
- import playlist użytkownika
- wyszukiwanie utworów do ręcznego seedowania
- pobieranie audio features dla playlist i seedów
- scoring podobieństwa i wykrywanie outlierów lokalnie
- pobieranie kandydatów z endpointu Spotify recommendations i ich lokalny reranking

## Ograniczenia obecnej wersji

- wykrywanie utworów niepasujących jest heurystyczne i oparte na dystansie od centroidu playlisty,
- brak zapisu rekomendowanych utworów do nowej playlisty Spotify,
- brak trwałej bazy danych i cache na dysku,
- frontend jest celowo lekki, bez frameworka i bez testów UI.

## Następne sensowne kroki

1. Dodać zapis rekomendacji do nowej playlisty Spotify.
2. Dodać cache audio features i wyników analizy.
3. Rozszerzyć analizę o grupowanie playlisty na mikro-klastry i lepsze tłumaczenie outlierów.