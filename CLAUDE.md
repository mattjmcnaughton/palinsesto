# CLAUDE.md

Palinsesto plans sessions of whole albums and sends each to Spotify as a playlist.

Read [CONTEXT.md](CONTEXT.md) before domain or product work. Use its language consistently in code, tests, docs and UI copy, never a word from its Avoid column or its retired list, and update it when a meaning changes. [docs/plan.md](docs/plan.md) records the decisions made so far and the delivery order. [CONSTITUTION.md](CONSTITUTION.md) holds the lasting commitments every change must keep; raise a conflict with it instead of working around it.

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
  domains/candidates.py  # Pure: candidate engine (lanes and reasons) and the rules
  domains/generate.py, order.py, stats.py  # Pure: Generate, order checks, History's Stats
  domains/genres.py      # Pure: MusicBrainz genre votes to one genre slug
  domains/playlist.py    # Pure: a sent playlist's description and clock cover
  integrations/spotify.py  # Spotify accounts and Web API client
  integrations/musicbrainz.py, listenbrainz.py, wikidata.py  # Open sources, paced by pacing.py
  models/                # SQLAlchemy tables: accounts, library, spin_sessions, connections
  repositories/desk.py   # Reads and Library writes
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
- **Ownership:** every album, artist and session belongs to a Workspace, and every service call takes an `AuthenticatedActor` and checks `owned_workspace`. Another User's Workspace answers 404.
- **Library first:** albums and artists are Palinsesto's own; Spotify is a `service_link` child row. Sessions and entries never store a service ID.
- **Stored names:** a few database names differ from the vocabulary (CONTEXT.md, "Stored names that differ"). Translate them where they are read and written, and never rename one without a decision in `docs/plan.md`.
- **`desk`** is the code name of the one response carrying a Workspace's whole state (`GET /desk`, `services/desk.py`, `lib/desk.ts`). It is not a product word and never appears on a screen.
- **Secrets:** the Spotify client secret and refresh token are sealed with Fernet (`CONNECTION_SECRET_KEY`) and never returned or logged. Spotify failures become safe error codes (`integrations/spotify.ERRORS`).
- **Integrations** live in `integrations/<provider>.py` and are tested against a fake server in `tests/fakes/`. Mark tests that reach a real service `@pytest.mark.external`.
- **Open sources** (MusicBrainz, ListenBrainz, Wikidata) go through `integrations/pacing.py`: one request a second per service, Palinsesto's User-Agent, Retry-After honoured. Never call them in a loop outside it.
- **Maestro, MCP and API keys:** one tool catalog (`services/tools.py`) serves the Maestro, `/api/tools` and `/mcp`. Agent writes only create Proposals; the owner applies them in the browser. The Maestro runs on each User's own OpenRouter key with zero data retention.
- **DTOs** are Pydantic models for API I/O, separate from database tables.
- **One theme:** every screen uses the tokens at the top of `web/frontend/src/index.css` (`--paper`, `--surface`, `--well`, `--ink`, `--muted`, `--rule`, `--accent`, `--ok`, `--warn`, `--error`, `--g-<genre>`, `--sans`), each a `light-dark()` pair, plus the shared `.btn`, field and `.progress` styles. Feature CSS uses tokens, never colour values, so dark mode covers it. The accent is one of four logo spines, picked in Settings and kept on the device (`data-accent`); jazz is left out because amber means waiting on Matt. The playlist cover (`domains/playlist.py`) copies the dark values.
- **Copy:** screens use CONTEXT.md's words (`lib/vocabulary.test.ts` fails on a retired one) and never explain how the app works or show internals (model or provider names, IDs, request rates, rule explanations) or costs (spend, limits, the price of a run). Keep labels, errors, empty states that say what to do next, and what the owner needs to act, such as reconnecting Spotify. A hint that still helps is a few words.
- Use synthetic data only in fixtures, stories and screenshots.
- **Performance:** keep budgets as numbers in tests, not prose (`test_read_cost.py` `BUDGET`, `coldLoad.test.tsx`). A request's SQL statements stay flat as the Library and history grow, and a lineup write does not grow with the lineup. Follow running jobs through the small `GET /jobs` response, never by re-reading the desk. Measure response size compressed and interaction time on realistic synthetic data (thousands of albums, dozens of closed sessions), but never pin a machine timing in a test.
- **Browser tests:** the main owner flows (Generate, Refine, Finalize, Send, rating in History) need browser tests in `tests/e2e`, including slow and failing responses, beside the API tests. `tests/e2e` is empty today, so add the flow's test when you change one.

## More Information

- `docs/plan.md`: decisions and delivery order
- `docs/architecture.md`: read before adding modules
- `docs/development.md`: setup, local sign-in, Storybook, tests; read its "Measure first" section before changing a read, a write or the desk response
- `docs/api.md`: API reference
- `docs/technical/box-operations.md`: the live Amp Box deployment (palinsesto.mattjmcnaughton.com): deploying, health checks and debugging
- `docs/technical/mcp-clients.md`: connecting outside agents with an API key
