# CLAUDE.md

Palinsesto is a radio programmer's desk for planning one weekly mix of whole albums, 4 to 8 hours long.

Read [CONTEXT.md](CONTEXT.md) before domain or product work. Use its language consistently in code, tests and UI copy, and update it when a meaning changes. [docs/plan.md](docs/plan.md) records the decisions made so far and the delivery order.

Python web application using FastAPI, SQLAlchemy, Alembic, uv, ruff, ty and pytest. The React frontend (TanStack Router and Query, Biome, Vitest, Storybook with MSW) lives in `src/palinsesto/web/frontend/`.

## Quick Reference

| Command | Purpose |
| ------- | ------- |
| `just fmt` / `just fmt-fix` | Check or fix formatting (backend + frontend) |
| `just lint` / `just lint-fix` | Check or fix linting (backend + frontend) |
| `just typecheck` | Run type checkers (backend + frontend) |
| `just test-unit` | Unit tests (backend + frontend) |
| `just test-integration` | Integration tests (need `PALINSESTO_TEST_DATABASE_URL`) |
| `just gate` | Fast pre-push check (fmt + lint + typecheck + test-unit) |
| `just gate-expensive` | Full check (gate + integration + e2e) |
| `just dev` | Start backend and frontend dev servers |
| `just storybook-fe` | Storybook on mocked API responses, no backend needed |
| `just storybook-fixture` | Regenerate Storybook's desk fixture through the backend |

All formatting, linting, typecheck, test-unit and gate targets have `-be` and `-fe` variants.

## Project Structure

```
src/palinsesto/
  app.py                 # FastAPI app factory
  config.py              # Settings from environment variables
  oidc.py                # Auth0 (OIDC) code flow, copied from Accanto
  domains/rotation.py    # Pure: candidate engine and weekly rules
  domains/genres.py      # Pure: MusicBrainz genre votes to one genre slug
  domains/show_sheet.py  # Pure: a sent playlist's description and clock cover
  integrations/spotify.py  # Spotify accounts and Web API client
  integrations/musicbrainz.py, listenbrainz.py, wikidata.py  # Open sources, paced by pacing.py
  models/                # SQLAlchemy tables: accounts, catalog, spin_sessions, connections
  repositories/desk.py   # Reads and catalog writes
  services/              # access (sessions, ownership), browser_auth, desk, spotify, sources
  routers/               # HTTP: browser_auth, desk, spotify, health
  dtos/                  # Pydantic request bodies
  web/frontend/          # React app; stories in src/stories
tests/
  unit/                  # Domain, OIDC and Spotify client (fake server)
  integration/           # Real Postgres with the OIDC fixture and fake Spotify
  fakes/spotify_server.py  # Fake Spotify accounts service and Web API
  fakes/music_sources.py   # Fake MusicBrainz, ListenBrainz and Wikidata
```

## Key Conventions

- **Layering:** routers → services → repositories. Pure rules live in `domains/` with no HTTP, database or clock access.
- **Ownership:** every musical record belongs to a Workspace, and every service call takes an `AuthenticatedActor` and checks `owned_workspace`. Another User's Workspace answers 404.
- **Catalog first:** albums and artists are Palinsesto's records; Spotify is a `service_link` child row. Weeks and log entries never store a service ID.
- **Secrets:** the Spotify client secret and refresh token are sealed with Fernet (`CONNECTION_SECRET_KEY`) and never returned or logged. Spotify failures become safe error codes (`integrations/spotify.ERRORS`).
- **Integrations** live in `integrations/<provider>.py` and are tested against a fake server in `tests/fakes/`. Mark tests that reach a real service `@pytest.mark.external`.
- **Open sources** (MusicBrainz, ListenBrainz, Wikidata) go through `integrations/pacing.py`: one request a second per service, Palinsesto's User-Agent, Retry-After honoured. Never call them in a loop outside it.
- **Producer, MCP and API keys:** one tool catalog (`services/tools.py`) serves the Producer, `/api/tools` and `/mcp`. Agent writes only draft Proposals; the owner applies them in the browser. The Producer runs on each User's own OpenRouter key with zero data retention.
- **DTOs** are Pydantic models for API I/O, separate from database tables.
- **One theme:** every screen uses the tokens at the top of `web/frontend/src/index.css` (`--paper`, `--surface`, `--well`, `--ink`, `--muted`, `--rule`, `--accent`, `--ok`, `--warn`, `--error`, `--g-<genre>`, `--sans`), each a `light-dark()` pair, plus the shared `.btn`, field and `.progress` styles. Feature CSS uses tokens, never colour values, so dark mode covers it. The accent is one of four logo spines, picked in Settings and kept on the device (`data-accent`); jazz is left out because amber means waiting on Matt. The playlist cover (`domains/show_sheet.py`) copies the dark values.
- **Copy:** screens never explain how the app works or show internals (model or provider names, IDs, request rates, rule explanations). Keep labels, errors, empty states that say what to do next, and what the owner needs to act, such as reconnecting Spotify or spending. A hint that still helps is a few words.
- Use synthetic data only in fixtures, stories and screenshots.

## More Information

- `docs/plan.md`: decisions and delivery order
- `docs/architecture.md`: read before adding modules
- `docs/development.md`: setup, local sign-in, Storybook, tests; read its "Measure first" section before changing a read, a write or the desk response
- `docs/api.md`: API reference
- `docs/technical/box-operations.md`: the planned Amp Box deployment (not deployed yet)
- `docs/technical/mcp-clients.md`: connecting outside agents with an API key
