const state = {
    auth: null,
    playlists: [],
    selectedSeeds: [],
    charts: {
        profile: null,
        outliers: null,
    },
};

const featureScale = {
    danceability: [0, 1],
    energy: [0, 1],
    acousticness: [0, 1],
    instrumentalness: [0, 1],
    liveness: [0, 1],
    speechiness: [0, 1],
    valence: [0, 1],
    tempo: [40, 220],
    loudness: [-40, 0],
};

const elements = {
    authStatus: document.querySelector("#auth-status"),
    playlistSelect: document.querySelector("#playlist-select"),
    playlistSummary: document.querySelector("#playlist-summary"),
    outlierList: document.querySelector("#outlier-list"),
    playlistRecommendations: document.querySelector("#playlist-recommendations"),
    searchResults: document.querySelector("#search-results"),
    selectedSeeds: document.querySelector("#selected-seeds"),
    manualSummary: document.querySelector("#manual-summary"),
    manualRecommendations: document.querySelector("#manual-recommendations"),
    profileChart: document.querySelector("#profile-chart"),
    outlierChart: document.querySelector("#outlier-chart"),
    connectSpotify: document.querySelector("#connect-spotify"),
    refreshPlaylists: document.querySelector("#refresh-playlists"),
    searchButton: document.querySelector("#search-tracks"),
};

function normalizeFeature(feature, value) {
    const [min, max] = featureScale[feature] || [0, 1];
    return Math.max(0, Math.min(1, (value - min) / (max - min || 1)));
}

function queryParam(name) {
    return new URLSearchParams(window.location.search).get(name);
}

async function api(path, options = {}) {
    const response = await fetch(path, {
        credentials: "include",
        headers: {
            "Content-Type": "application/json",
            ...(options.headers || {}),
        },
        ...options,
    });

    if (response.status === 204) {
        return null;
    }

    if (!response.ok) {
        let message = response.statusText;
        try {
            const payload = await response.json();
            message = payload.detail || message;
        } catch {
            message = await response.text();
        }
        throw new Error(message);
    }

    return response.json();
}

function showMessage(element, message) {
    element.innerHTML = `<span class="empty-state">${message}</span>`;
}

function renderAuthStatus(auth) {
    if (!auth.spotify_configured) {
        elements.authStatus.textContent = "Spotify nie jest skonfigurowane. Uzupełnij .env (client id/secret), potem uruchom ponownie serwer.";
        elements.connectSpotify.disabled = true;
        elements.refreshPlaylists.disabled = true;
        elements.searchButton.disabled = true;
        return;
    }
    elements.connectSpotify.disabled = false;
    elements.refreshPlaylists.disabled = false;
    elements.searchButton.disabled = false;
    if (auth.authenticated) {
        elements.authStatus.textContent = "Połączenie ze Spotify aktywne. Możesz pobierać playlisty z konta.";
        return;
    }
    elements.authStatus.textContent = "Nie jesteś zalogowany. Ręczne seedowanie działa bez logowania, ale import playlist wymaga OAuth.";
}

function renderPlaylists() {
    elements.playlistSelect.innerHTML = "";
    if (!state.playlists.length) {
        const option = document.createElement("option");
        option.textContent = "Brak playlist do wyświetlenia";
        option.value = "";
        elements.playlistSelect.append(option);
        return;
    }

    for (const playlist of state.playlists) {
        const trackTotal =
            playlist.track_total ??
            playlist.trackTotal ??
            playlist?.tracks?.total ??
            0;
        const option = document.createElement("option");
        option.value = playlist.id;
        option.textContent = `${playlist.name} (${trackTotal} utworow)`;
        elements.playlistSelect.append(option);
    }
}

function renderSeedChips() {
    elements.selectedSeeds.innerHTML = "";
    if (!state.selectedSeeds.length) {
        elements.selectedSeeds.innerHTML = '<span class="empty-state">Jeszcze nic nie wybrano.</span>';
        return;
    }

    for (const seed of state.selectedSeeds) {
        const chip = document.createElement("div");
        chip.className = "seed-chip";
        chip.innerHTML = `
            <span>${seed.name} • ${seed.artists.map((artist) => artist.name).join(", ")}</span>
            <button type="button" data-track-id="${seed.id}">Usuń</button>
        `;
        chip.querySelector("button").addEventListener("click", () => {
            state.selectedSeeds = state.selectedSeeds.filter((item) => item.id !== seed.id);
            renderSeedChips();
        });
        elements.selectedSeeds.append(chip);
    }
}

function renderTrackList(element, tracks, { emptyMessage, actionLabel, action } = {}) {
    element.innerHTML = "";
    if (!tracks.length) {
        showMessage(element, emptyMessage);
        return;
    }

    for (const item of tracks) {
        const track = item.track || item;
        const deviations = (item.deviations || [])
            .map((deviation) => `${deviation.label} ${deviation.direction === "higher" ? "↑" : "↓"}`)
            .join(" • ");
        const li = document.createElement("li");
        li.innerHTML = `
            <div class="item-title">
                <strong>${track.name}</strong>
                ${item.fit_score !== undefined ? `<span class="pill ${item.distance > 0.35 ? "pill-danger" : ""}">fit ${(item.fit_score * 100).toFixed(0)}%</span>` : ""}
            </div>
            <div class="item-subtitle">${track.artists.map((artist) => artist.name).join(", ")} ${track.album_name ? `• ${track.album_name}` : ""}</div>
            ${item.distance !== undefined ? `<div class="metric-row"><span>Dystans: ${item.distance.toFixed(3)}</span></div>` : ""}
            ${deviations ? `<div class="deviation-row">${deviations}</div>` : ""}
            <div class="metric-row">
                ${track.spotify_url ? `<a class="link-button" href="${track.spotify_url}" target="_blank" rel="noreferrer">Otwórz w Spotify</a>` : ""}
                ${actionLabel ? `<button class="button button-ghost" data-track-id="${track.id}">${actionLabel}</button>` : ""}
            </div>
        `;

        if (actionLabel && action) {
            li.querySelector("button")?.addEventListener("click", () => action(track));
        }
        element.append(li);
    }
}

function renderSummary(element, html) {
    element.innerHTML = html;
}

function destroyChart(chart) {
    if (chart) {
        chart.destroy();
    }
}

function renderProfileChart(profile) {
    destroyChart(state.charts.profile);
    const features = Object.keys(profile.feature_means);
    state.charts.profile = new Chart(elements.profileChart, {
        type: "radar",
        data: {
            labels: features,
            datasets: [{
                label: "Profil playlisty",
                data: features.map((feature) => normalizeFeature(feature, profile.feature_means[feature])),
                backgroundColor: "rgba(13, 122, 87, 0.18)",
                borderColor: "rgba(13, 122, 87, 1)",
                pointBackgroundColor: "rgba(13, 122, 87, 1)",
                borderWidth: 2,
            }],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: { r: { min: 0, max: 1, ticks: { display: false } } },
            plugins: { legend: { display: false } },
        },
    });
}

function renderOutlierChart(outliers) {
    destroyChart(state.charts.outliers);
    state.charts.outliers = new Chart(elements.outlierChart, {
        type: "bar",
        data: {
            labels: outliers.map((item) => item.track.name),
            datasets: [{
                label: "Dystans od profilu playlisty",
                data: outliers.map((item) => item.distance),
                backgroundColor: outliers.map(() => "rgba(169, 60, 50, 0.65)"),
                borderRadius: 8,
            }],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { display: false } },
            scales: { y: { beginAtZero: true } },
        },
    });
}

async function loadAuthStatus() {
    state.auth = await api("/api/auth/status");
    renderAuthStatus(state.auth);
}

async function loadPlaylists() {
    if (!state.auth?.spotify_configured) {
        showMessage(elements.playlistSummary, "Brak konfiguracji Spotify w .env.");
        return;
    }
    try {
        state.playlists = await api("/api/playlists");
        renderPlaylists();
    } catch (error) {
        state.playlists = [];
        renderPlaylists();
        showMessage(elements.playlistSummary, error.message);
    }
}

async function analyzeSelectedPlaylist() {
    const playlistId = elements.playlistSelect.value;
    if (!playlistId) {
        showMessage(elements.playlistSummary, "Wybierz playlistę do analizy.");
        return;
    }

    renderSummary(elements.playlistSummary, "Analiza trwa…");
    try {
        const analysis = await api(`/api/playlists/${playlistId}/analysis?limit=12`);
        renderSummary(
            elements.playlistSummary,
            `
                <strong>${analysis.playlist.name}</strong><br>
                ${analysis.track_count} utworów • spójność ${(analysis.profile.cohesion_score * 100).toFixed(0)}%<br>
                Średni klimat playlisty został użyty do wskazania podobnych utworów i utworów odstających.
            `,
        );
        renderTrackList(elements.outlierList, analysis.outliers, { emptyMessage: "Brak mocnych outlierów dla tej playlisty." });
        renderTrackList(elements.playlistRecommendations, analysis.recommended_tracks, { emptyMessage: "Brak rekomendacji do wyświetlenia." });
        renderProfileChart(analysis.profile);
        renderOutlierChart(analysis.outliers.slice(0, 8));
    } catch (error) {
        showMessage(elements.playlistSummary, error.message);
    }
}

async function searchTracks() {
    if (!state.auth?.spotify_configured) {
        showMessage(elements.searchResults, "Wyszukiwanie wymaga skonfigurowanych danych Spotify w .env.");
        return;
    }
    const query = document.querySelector("#track-query").value.trim();
    if (query.length < 2) {
        showMessage(elements.searchResults, "Podaj co najmniej 2 znaki.");
        return;
    }

    showMessage(elements.searchResults, "Szukam utworów…");
    try {
        const payload = await api(`/api/tracks/search?q=${encodeURIComponent(query)}&limit=8`);
        renderTrackList(elements.searchResults, payload.results, {
            emptyMessage: "Brak wyników wyszukiwania.",
            actionLabel: "Dodaj",
            action: (track) => {
                if (state.selectedSeeds.some((item) => item.id === track.id) || state.selectedSeeds.length >= 5) {
                    return;
                }
                state.selectedSeeds = [...state.selectedSeeds, track];
                renderSeedChips();
            },
        });
    } catch (error) {
        showMessage(elements.searchResults, error.message);
    }
}

async function generateRecommendations() {
    if (!state.auth?.spotify_configured) {
        renderSummary(elements.manualSummary, "Najpierw skonfiguruj Spotify (SPOTIFY_CLIENT_ID i SPOTIFY_CLIENT_SECRET). ");
        return;
    }
    if (!state.selectedSeeds.length) {
        renderSummary(elements.manualSummary, "Dodaj przynajmniej jeden seed.");
        return;
    }

    renderSummary(elements.manualSummary, "Buduję profil seedów i pobieram kandydatów ze Spotify…");
    try {
        const payload = await api("/api/tracks/recommendations", {
            method: "POST",
            body: JSON.stringify({
                track_ids: state.selectedSeeds.map((item) => item.id),
                seed_tracks: state.selectedSeeds,
                limit: 12,
            }),
        });
        renderSummary(
            elements.manualSummary,
            `
                Profil seedów gotowy. Spójność zestawu: ${(payload.profile.cohesion_score * 100).toFixed(0)}%<br>
                Seedy: ${payload.seed_tracks.map((track) => track.name).join(", ")}
            `,
        );
        renderTrackList(elements.manualRecommendations, payload.recommended_tracks, { emptyMessage: "Brak rekomendacji dla podanych seedów." });
    } catch (error) {
        renderSummary(elements.manualSummary, error.message);
    }
}

async function logout() {
    await api("/api/auth/logout", { method: "POST" });
    await loadAuthStatus();
    state.playlists = [];
    renderPlaylists();
}

function attachListeners() {
    document.querySelector("#connect-spotify").addEventListener("click", () => {
        if (!state.auth?.spotify_configured) {
            elements.authStatus.textContent = "Skonfiguruj .env i zrestartuj serwer, żeby połączyć konto Spotify.";
            return;
        }
        window.location.href = state.auth?.login_url || "/api/auth/login";
    });
    document.querySelector("#logout-spotify").addEventListener("click", logout);
    document.querySelector("#refresh-playlists").addEventListener("click", loadPlaylists);
    document.querySelector("#analyze-playlist").addEventListener("click", analyzeSelectedPlaylist);
    document.querySelector("#search-tracks").addEventListener("click", searchTracks);
    document.querySelector("#generate-recommendations").addEventListener("click", generateRecommendations);
    document.querySelector("#track-query").addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
            searchTracks();
        }
    });
}

async function boot() {
    attachListeners();
    renderSeedChips();
    await loadAuthStatus();

    if (queryParam("auth") === "connected") {
        window.history.replaceState({}, document.title, "/");
    }

    if (state.auth.spotify_configured && state.auth.authenticated) {
        await loadPlaylists();
    } else {
        renderPlaylists();
    }
}

boot();