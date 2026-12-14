# Palinsesto build plan

Build Palinsesto the way Accanto is built:

- Scaffold it from the `python-web` (Postgres) and `frontend-react` Copier templates.
- Design screens in Storybook against MSW mocks.
- Run on Neon Postgres behind Auth0.
- Deploy it as an Amp Box.

The design came out of [this thread](https://ampcode.com/threads/T-01a1f8c5-d7f3-75a1-8335-faa41c0b6ccb).

## Decided

- **Name:** Palinsesto, the Italian word for a broadcast schedule.
- **Visual direction:** "Rotation", a dark radio programmer's desk. See `prototype/app/` and `prototype/design-directions/rotation.html`.
- **Stack and conventions:** follow Accanto (`mattjmcnaughton/accanto`): FastAPI, SQLAlchemy, Alembic, uv, ruff, ty and pytest, plus a React frontend with TanStack Router and Query, Tailwind, Biome, Vitest, and Storybook with MSW.
  - Layers: routers, then services, then repositories.
  - Pure domain rules live in `domains/`, with no HTTP, database or clock access.
  - Provider-specific code lives in `integrations/<provider>.py`.
- **Accounts:** a User signs in with Auth0. A Workspace has a single owner (`workspace.owner_id`), like Accanto's Entity. Every musical record belongs to a Workspace. There are no multi-member workspaces for now.
- **Catalog:** artists and albums are the app's own records. Service links (`spotify:album:…`, Apple Music, Bandcamp) are child rows, and weeks and verdicts never point at a service ID directly.
- **Third-party credentials:** one encrypted service connection per Workspace and service. Use Fernet with a server key, as Accanto PR #39 does for YNAB. Never return secrets to the browser.
- **Sign-in admission (decided: Matt only for now):** as in Accanto, two gates. The verified email must be on `OIDC_ALLOWED_EMAILS`, and an operator must first provision the exact Auth0 issuer and subject with `python -m palinsesto.bootstrap`, which creates the User and its Workspace. Sign-in never creates accounts.
- **Where the engine runs:** the candidate engine and policy checks are Python (`domains/rotation.py`). The desk API returns candidates and checks with the records, and the browser only displays them.
- **Spin sessions (decided, built):** one concept replaces the weekly log and daily mixes. A spin session is one lineup for one day and one playlist; the owner picks how often new ones start with the New session schedule (any weekdays, a Generate time, and optionally a Send time). It moves through Generate (the rules from Tune, no model call), Refine (the Producer, with Why? on each row), Finalize and Send. Only the open session can be edited. The prep sheet stays weekly on Mondays. Migration 0023 adds `spin_session` and `spin_entry`; `python -m palinsesto.copy_sessions [--dry-run]` copies weeks (named "Week N") and sent or rated daily mixes into them, after the owner approves the counts. A later contract migration drops `week`, `log_entry` and `daily_mix`.
- **Agent, MCP and API (decided, built):** copied from Accanto's design (PRD 02 and TDD 03 on Accanto PR #39), with Koach's MCP mount.
  - One tool catalog (`services/tools.py`), exposed to the built-in Producer, as REST at `/api/tools` and as MCP at `/mcp`, both with API-key bearer tokens.
  - Writes are only drafted as Proposals; the owner applies them in the browser. Memory is per User, proposed by agents and kept by the owner.
  - Zero-data-retention providers only. Each User has their own OpenRouter key with a spending limit, as in Aleph; there is no shared key.
  - Web search and fetch would go through OpenRouter's server tools with `engine=exa`, so no separate Exa key. OpenRouter's ZDR setting covers model inference only; Exa calls follow OpenRouter's Exa account and Exa's terms, and Exa offers ZDR only on its own Growth plan. Matt accepted Exa's standard retention through OpenRouter on 2026-12-13, so production sets `PRODUCER_WEB_TOOLS=true`; it stays off by default elsewhere. Fetched pages are untrusted input.
  - Agent suggestions land in a Picks lane with no weekly minimum. Discogs and Last.fm stay out.

## Data sources (decided)

Spotify is the Library's source and the place Matt plays from. Matt later approved more sources for discovery (the Producer redesign notes): MusicBrainz, ListenBrainz, Wikidata and web page fetch. Last.fm is out, and Discogs stays out unless he approves its token.

- **Sources (decided, built).** MusicBrainz gives album and artist IDs and genres, ListenBrainz similar artists, and Wikidata awards and nominations. None has a key, and none can go through OpenRouter, so Palinsesto calls them directly: one request a second each, a User-Agent with a contact, and Retry-After honoured on 429 and 503 (`integrations/pacing.py`). Web search and page fetch go through OpenRouter's Exa engine on the User's own key. Everything a source returns is untrusted data.
- **The genre list grows (decided).** Genre tagging maps MusicBrainz genres into the broad genres where one fits and keeps any other as its own slug (`domains/genres.py`). It only sorts Unsorted albums; the owner's genres stand.
- **Trails from Heavy rotation (decided, built).** A job, not a Producer turn, so it costs no model tokens: from the albums marked Heavy it follows label, personnel, similar-artist and year trails and drafts Picks with reasons from the owner's own verdicts. Drafted Picks from Trails, the Producer and the Monday prep sheet share one path (`propose_pick` proposals) and wait under "Proposed" in the Picks lane.
- **Features (decided, built).** A Feature is a title on two or three adjacent log entries, not a new table, so it stays in the log book after the week closes. Trails' label trail drafts one; the Producer can on request (`propose_feature`). The owner applies it, which puts its albums on the log together.
- **MusicBrainz IDs are service links** on albums (release groups) and artists, so weeks still never store a service ID.

- **Bring your own app.** Each Workspace owner registers their own Spotify developer app. In Settings they enter its client ID and secret, then click "Connect Spotify", which runs the authorization code flow with PKCE.
- **Secrets.** The client secret and refresh token are encrypted together with Fernet (`CONNECTION_SECRET_KEY`) on the Workspace's Spotify service connection, as Accanto PR #39 does for YNAB. They are never returned to the browser or logged.
- **What Spotify provides:**
  - Library sync, a background job with no cap per sync: every saved album, and every album with 2 or more distinct tracks across the playlists the owner made (scopes `user-library-read` and `playlist-read-private`). Other people's playlists and Palinsesto's own are skipped. Listening signals are no longer read.
  - Show sheet: Send writes the week's or day's story as the playlist description and uploads the program clock as its cover (scope `ugc-image-upload`).
  - Album search, capped at 10 results in development mode.
  - The weekly playlist export (`POST /me/playlists`, then `/playlists/{id}/items`).
- **Development-mode limits.** The app's owner needs Premium; at most 5 users can be on the app's allowlist; batch album and artist reads are gone, and album objects have no label. Spotify supplies no album genres, so imported albums start Unsorted until genre tagging or the owner sorts them.
- **Setup guide.** Settings has a step-by-step guide: Premium, create the app with "Web API", the exact redirect URI with a copy button (HTTPS, or `http://127.0.0.1` with a port; never localhost), User Management, then the credentials and Connect. It also explains each error people hit, with its fix: INVALID_CLIENT, a redirect mismatch, a 403 for an account missing from the allowlist, lapsed Premium, a revoked or expired token, and cancelled consent.
- **Tests** use `tests/fakes/spotify_server.py`, a fake accounts service and Web API that reproduces each of those errors.
- **Later:** Spotify's extended streaming history export (a JSON upload) can back-fill old listening.

## Delivery order

1. Done. Scaffold with Copier. Move the prototype's domain (candidate engine, policy) and UI into the template structure. Set up Storybook stories for the clock, the program log, the inputs lanes, the meter bridge, the log book and the album record with its outputs.
2. Done. Backend: User, Workspace, Auth0 sign-in and sessions (follow Accanto's `services/access.py` and `oidc.py`). Then the catalog, weeks, log entries, verdicts and policy API, with the candidate engine as a pure domain module.
3. Integrations: the Spotify connection (signals, search, discographies and playlist export) with a fake server for tests. Done in the first pass, ahead of order, once the data source was decided.
4. Deploy as an Amp Box with Neon and Auth0, following `docs/technical/box-operations.md` in Accanto.
5. Done. The Producer, MCP and the tools API with keys, and the Picks lane.
