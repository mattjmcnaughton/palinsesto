# Architecture

Palinsesto is a FastAPI backend on Postgres with a React frontend served from the same origin. Read [CONTEXT.md](../CONTEXT.md) for domain meanings and [plan.md](plan.md) for decisions.

## Layering

```
routers (HTTP, auth dependencies, DTOs, redirects)
  -> services (authorization, transactions, orchestration, external calls)
    -> repositories (queries) and models (tables)
domains/ (pure rules, used by services)
integrations/ (provider transport and payload mapping, used by services)
```

| Location | Responsibility |
| --- | --- |
| `domains/candidates.py` | The candidate engine (lanes and reasons), the rules (`Rules`) and their checks, and session dates. Plain dataclasses in, plain results out; no HTTP, database or clock. |
| `services/access.py` | Browser sessions, `AuthenticatedActor`, and `owned_workspace`, which every Workspace operation goes through. It also resolves API keys, and records which interface (browser, producer, mcp, api) an actor came through. |
| `services/browser_auth.py` | Login transactions and admission: an allowlisted email whose issuer and subject an operator provisioned. `bootstrap.py` provisions a User and its Workspace. |
| `domains/order.py`, `services/sequence.py` | Order checks for a lineup (genre runs, opener and closer) and the order drafted without the Producer, with a factual line per segue. Sequence asks the Producer's model once, with no tools, checks its answer keeps every album and pin, and falls back to that draft. |
| `services/desk.py` | Reads and writes the desk. Each write locks the Workspace row, applies one change and returns the whole desk with candidates and checks. `rules_of` and `stored_rules` are the one place the `workspace.policy` column's stored keys (`min_currents`, `min_gold`, `gold_cooldown_weeks`, `current_window_days`) meet the names the code and API use. |
| `services/spotify.py` | The Workspace's Spotify connection: sealed credentials, Connect, token refresh, search, import and send, and the library sync job's step handler (saved albums, then the owner's own playlists, then their albums). Stores blocking failures as safe error codes on the connection. |
| `services/jobs.py`, `repositories/jobs.py` | Background jobs copied from Accanto: the lifespan starts one `JobRunner`, which claims queued `job_run` rows with a lease on the database clock and runs one bounded step each. A claim counter fences a superseded step; a step cancelled at shutdown releases its claim, and a crashed one reads as interrupted after `JOB_STALE_AFTER`. Steps resume from the run's `cursor` and must be safe to repeat. |
| `services/guided.py` | Generate with the guidance and brief: one Producer request plans the lineup outside the Workspace lock, outside albums are confirmed on MusicBrainz and linked to Spotify, and `domains/generate.follow` checks the plan before the locked write. Without guidance, a brief or a key it is the plain fill. |
| `services/schedules.py`, `domains/schedules.py`, `domains/generate.py` | Schedules after Accanto's tick: one lifespan loop sleeps until the next schedule time (read from `schedule` and recomputed after a save), so Neon can suspend between them; it claims each due local date with a conditional update on `schedule.last_run_on` (migration 0016), and starts a job run; the runner does the work. It also queues Monday's Prep. A scheduled sync, tagging or Discover run is the usual job, started as the owner with no credential; Discover's kind joined in migration 0030. New session claims two times: at `at`, the `scheduled_mix` job opens that day's spin session and Generates it (`domains/generate.py`); at `send_at`, claimed on `last_sent_on`, `scheduled_send` Sequences (`services/sequence.sequence`), finalizes and sends it with `desk.deliver` and `SpotifyConnection.send_for`. |
| `services/sources.py`, `domains/genres.py` | MusicBrainz, ListenBrainz and Wikidata: the genre tagging job's step handler (Unsorted albums, a bounded batch per step, resumed from the last album ID) and the lookups the source tools use. `domains/genres.py` folds MusicBrainz genre votes into one genre slug. |
| `integrations/pacing.py`, `integrations/musicbrainz.py`, `listenbrainz.py`, `wikidata.py` | One pacer per open database and process, shared by jobs and tools: one request at a time, a second apart, Retry-After honoured, Palinsesto's User-Agent. Failures are `<source>_busy` or `<source>_unavailable`. Wikidata queries take only validated IDs and years, never free text. |
| `integrations/spotify.py` | `SpotifyAccounts` (authorize URL, token endpoint) and `SpotifyApi` (the Web API endpoints used). Maps every failure to a code in `ERRORS`. |
| `domains/playlist.py` | What Send writes on a playlist: its description (`description`), fitted to Spotify's 300 characters, and the program clock rendered as a JPEG cover (Pillow, with the bundled DM Sans font in `assets/`, in the dark theme's colours). |
| `services/trails.py`, `domains/trails.py`, `routers/trails.py` | Trails from five-star albums: a job step per five-star album follows label, player, similar-artist and year trails through the paced MusicBrainz and ListenBrainz clients, finds each album in the Library or with one Spotify search, and drafts `propose_pick` proposals (interface `trails`, migration 0009). `domains/trails.py` picks the five-star albums and words the reasons. No model call. |
| `services/discover.py`, `agents/discover.py`, `routers/discover.py` | Discover: a job (kind `discover`) in four phases, one bounded step each: link Interested albums to Spotify (one search each, skipped on any Spotify failure), one model request with search-only Exa tools (`openrouter.DISCOVER_TOOLS`: three searches of five short results, no fetch) that returns leads with their pages, ListenBrainz neighbours of liked artists, then one lead a step confirmed on MusicBrainz (new, not in the Library, not by a passed artist, with genre and length). The run's counts carry its cost in millionths of a dollar. Interested and Undo are desk writes; cards live in `discovery` (migration 0021). |
| `domains/features.py` | Features: a block of two or three entries with the same `spin_entry.feature` title (migration 0011). Every reorder keeps a block together; `move` moves the whole block past its neighbour. Applied from a `propose_feature` proposal by `services/desk.add_feature`. |
| `domains/picks.py` | The Picks lane: a Pick beats the engine's lane until the album plays in a session closed on or after the pick day. |
| `domains/profile.py`, `services/profile.py`, `routers/profile.py` | The public profile: `domains/profile.page` renders the owner's chosen sections from desk records as one escaped HTML page with no script; `services/profile.publish` writes it to `PUBLIC_PROFILE_DIR/<handle>.html` after every desk read and write, a scheduled Send and once at start, and deletes it when it is turned off or moved. A cover the page shows is fetched once in the background, re-encoded as a 160-pixel JPEG under `covers/`, and the page is written again from the same records. `GET /p/{handle}` and `/p/covers/{name}.jpg` read only files, so visitors never open a database connection. The setting is `workspace.public_profile` (migration 0032). |
| `domains/stats.py` | Stats: what the last twelve weeks of stars say (stars by lane, how often each rule was met, artists and genres wearing out, five-star albums due back), Missed albums aside. |
| `services/tools.py` | The tool catalog: reads (the open session with `read_session`, the Library, the history with `read_history`, Spotify, and the sources: `match_albums`, `musicbrainz_album`, `albums_for_genre`, `similar_artists`, `awards`), and writes that only draft Proposals and Memories. Wraps third-party text as `untrusted` and the owner's own as `owner_text`. `RENAMED` maps `read_desk` and `read_log_book` to their new names until 15 January 2027. |
| `services/producer.py`, `producer_turns.py` | Owner-only actions (apply or dismiss Proposals, keep Memories, the 30-day conversation) and the streamed turn (SSE), one per User at a time with a daily cap. |
| `agents/producer.py`, `services/openrouter.py` | The pydantic-ai agent and its prompt, on the User's OpenRouter key with `zdr` and `data_collection: deny`. `PRODUCER_MODEL=stub` runs a deterministic model, refused on public origins. |
| `services/api_keys.py`, `services/model_keys.py` | `pal_` API keys stored as SHA-256 digests; the User's sealed OpenRouter key, provisioned by `python -m palinsesto.model_keys`. |
| `mcp_server.py` | FastMCP mounted at `/mcp`, after Koach. Refuses browser requests (any `Origin`). |
| `repositories/desk.py` | Loads a Workspace's records keyed by public UUIDs; finds or creates Library artists for Spotify artists. |
| `web/frontend/src/lib` | Same-origin transport with CSRF (`api.ts`), the desk types and formatting (`desk.ts`), and the desk store (`store.tsx`), which replaces the cached desk with each write's response. |
| `web/frontend/src/index.css` | The theme: colour, type and shape tokens, each colour a `light-dark()` pair that follows the system or the header's theme button, then the shell, shared buttons and fields, and the desk screens' styles. Feature folders add their own CSS on the same tokens. |
| `web/frontend/src/features` | The screens: the session (candidates, lineup, rules), history, Library and album page, settings with the Spotify setup guide, and the shell. |
| `web/frontend/src/stories` | Storybook: `screens/` for whole screens, the setup guide and the sync panel, `components/` for the clock, covers and session artwork; `mocks/` for MSW. |

## Data model

- `app_user` (issuer, subject) and `workspace` (unique `owner_id`, time zone, the rules as JSONB in `policy`, Tune as JSONB in `mix_settings`).
- `artist`, `album`, `album_artist` (ordered credits; tables in `models/library.py`) and `service_link` (a child of exactly one album or artist; one link per record and service; one record per Workspace, service and ref). `musicbrainz` links hold release group and artist MBIDs (migration 0005).
- `spin_session` (day `starts_on`, `name`, `closed_at`, `finalized_at`, last `sent` export, `skipped` album UUIDs, `brief`, pinned `opener_album_id` and `closer_album_id`) with a partial unique index allowing one open session per Workspace; `spin_entry` (position, lane, reason, `stars` 1 to 5 or `missed`, the retired `verdict` read as stars, note, feature). `artist.mark` (favourite or blocked) and `marked_at` (migration 0031). Models in `models/spin_sessions.py`, migration 0023. Migration 0024 (contract) dropped the older `week`, `log_entry` and `daily_mix`.
- `service_connection` (one per Workspace and service: client ID, Fernet-sealed secret JSON, state, error code, granted scopes) and `service_authorization` (single-use, browser-bound Connect state and PKCE verifier).
- `job_run` (Workspace, kind, state, lease `claimed_at`, `claims` fencing counter, summed `counts`, resume `cursor`, safe `error_code`) with a partial unique index allowing one queued or running run per Workspace and kind.
- `schedule` (Workspace, kind, `enabled`, `weekdays` bit mask, local `at`, `saved_at`, the claimed `last_run_on` and its outcome, New session's `send_at` and `last_sent_on`, safe error and counts), one per Workspace and kind (migration 0016).
- `pick`, `proposal`, `memory`, `producer_conversation` and `producer_message` (drafts per message), `api_key` and `model_key` (migration 0004). `spin_entry.lane` allows `pick`.
- `discovery` (Workspace, release group MBID unique per Workspace, card facts: title, artists with MBIDs, first release, genre, tracks, seconds, cover, reason, source and URL, `via` web or similar; `state` waiting, interested or passed; the Library `album_id` Interested made or reused, and `created_album`), migration 0021.
- Browser credentials as in Accanto: `browser_session` stores only token hashes; `oidc_login_transaction` is single-use and browser-bound.

## Testing boundaries

- `tests/unit`: the domain engine on hand-built desks, genre folding, the source pacer, OIDC token validation with the synthetic provider, and the Spotify client against the fake server.
- `tests/fakes/music_sources.py`: a fake MusicBrainz, ListenBrainz Labs and Wikidata, with a `busy` switch, used by `tests/integration/test_sources.py`.
- `tests/integration`: the HTTP API on real Postgres, signing in through the synthetic OIDC fixture and connecting to the fake Spotify, including every setup error.
- Storybook renders every screen without a backend. Its desk fixture is produced by the backend from the prototype's seed (`just storybook-fixture`), so stories show the engine's real candidates and checks.
