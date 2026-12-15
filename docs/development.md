# Development

## Toolchain

`.agents/setup` installs Node from `.nvmrc`, pnpm from the frontend's `packageManager`, just, Python 3.12 and both lockfiles' dependencies. It does not start Postgres or configure sign-in.

```sh
.agents/setup
cp .env.example .env
docker compose up -d --wait postgres      # Postgres on 127.0.0.1:5433
uv run alembic upgrade head
```

Without Docker (as in an Amp orb), install Postgres from the distribution and point `DATABASE_URL` at it.

## Checks

```sh
just gate                                 # fmt, lint, typecheck and unit tests, no database
createdb palinsesto_test && DATABASE_URL=…/palinsesto_test uv run alembic upgrade head
PALINSESTO_TEST_DATABASE_URL=postgresql+asyncpg://…/palinsesto_test just test-integration
```

Integration tests need a disposable database whose name contains `test`. They sign in through the synthetic OIDC provider (`tests/oidc_fixture.py`) and connect to the fake Spotify (`tests/fakes/spotify_server.py`), both in process.

## Storybook

```sh
just storybook-fe          # http://localhost:6006
just build-storybook-fe    # static build in the frontend's storybook-static/
```

- `Screens/Session`, `Discover`, `History`, `Library`, `Settings` and `Producer`: the whole app on the demo data, one file per screen, each in its main states. Stories ending in `Dark`, `Phone` and `PhoneDark` show the same state in the dark theme and at phone width (390 px); the toolbar's theme and viewport menus switch any other story.
- `Screens/App`: every screen clicked through on its real routes, plus signed out, loading and failed.
- `Screens/Spotify setup`: the setup guide not set up, with credentials entered, connected, and for each error (invalid client, localhost redirect, redirect mismatch, cancelled consent, not allowlisted, Premium lapsed, token revoked, rejected save).
- `Screens/Library sync`: the sync panel running, waiting for Spotify, finished, carried over, rate-limited and interrupted, with the albums it imported.
- `Components/Clock`, `Cover` and `Session artwork`: the clock (with a candidate preview and an overrun), drawn covers, and the poster's five prints.
- MSW serves every `/api` read from `src/stories/mocks/api.ts`. Writes answer with the same desk and are logged to the console.
- `src/stories/mocks/desk.json` comes from the prototype's synthetic seed loaded through the backend, so its candidates and checks are the engine's. Regenerate it with `PALINSESTO_TEST_DATABASE_URL=… just storybook-fixture` after changing the engine.

## Logo and icons

The mark is a shelf of albums with one lifted out, drawn in `src/components/Logo.tsx` with the genre tokens so it follows the theme. The favicon and the app icon cannot read CSS variables, so `public/favicon.svg` (four heavier spines for 16px) and `public/icon.svg` use the dark palette on `#111218`, as the playlist covers do. After changing either SVG, run `scripts/icons.sh` to redraw `favicon.ico`, `apple-touch-icon.png` and the manifest's PNGs.

## Running signed in, without Auth0 or Spotify

Three loopback processes stand in for production. Spotify only accepts `http://127.0.0.1` with a port, never `localhost`, so use 127.0.0.1 throughout.

```sh
uv run uvicorn tests.oidc_fixture:app --port 55439           # synthetic Auth0, auto-approves
uv run uvicorn tests.fakes.spotify_server:app --port 55440    # fake Spotify
cd src/palinsesto/web/frontend && pnpm build && cd -
BROWSER_ORIGIN=http://127.0.0.1:55438 \
BROWSER_CSRF_SECRET=synthetic-csrf-secret-at-least-32-characters \
OIDC_ISSUER=http://127.0.0.1:55439 OIDC_CLIENT_ID=synthetic-client \
OIDC_CLIENT_SECRET=synthetic-client-secret \
OIDC_ALLOWED_EMAILS='["synthetic@example.test"]' \
CONNECTION_SECRET_KEY=<Fernet key> \
SPOTIFY_ACCOUNTS_URL=http://127.0.0.1:55440 SPOTIFY_API_URL=http://127.0.0.1:55440/v1 \
uv run uvicorn palinsesto.app:app --port 55438
```

Provision the fixture's identity once, with `uv run python -m palinsesto.bootstrap --issuer http://127.0.0.1:55439 --subject synthetic-user`. Then open http://127.0.0.1:55438, sign in, and in Settings enter the fake's client ID `0123456789abcdef0123456789abcdef` and secret `fedcba9876543210fedcba9876543210`. Never expose the auto-approving OIDC fixture publicly. In an orb, run these with `amp orb service start`.

## Measure first

In production each SQL statement is a round trip from the Box to Neon, about 30 ms, so a request's statement count is most of its time. Python time and response size matter next, because the desk response carries the whole Library and history.

- `tests/integration/test_read_cost.py` pins the statements each request runs, in `BUDGET`, and checks that they stay the same on a desk with 30 closed weeks. Change a number there on purpose, never to make a test pass.
- `src/lib/coldLoad.test.tsx` pins the GETs each screen makes on a cold load: the session, then the desk.
- When a write changes the desk, its response is the new desk, so the browser applies it and doesn't read again.
- The browser reads the desk again when the app comes back to the screen or the network, but only once it is five minutes old or a read or write failed, so switching to Spotify and back costs nothing.
- Do work per record with dicts built once, never by scanning every row for each record.
- Responses over 1 KB are gzipped, and hashed `/assets/` files are cached for a year.

## Migrations

Import tables in `palinsesto.models` so Alembic sees them. Create a migration with `uv run alembic revision --autogenerate --rev-id 000N -m …`, review it, and bump `SCHEMA_REVISION` in `routers/health.py`.

Decide whether the migration is expand-only and set `expand` at its top. Set `expand = True` only when the build before it keeps working on the new schema: it adds tables, nullable or defaulted columns, or widens a CHECK, and drops or renames nothing. Leave `expand = False` for a contract migration (a drop, a rename, a tighter constraint), and say which in the docstring.

`/readyz` relies on it. After every upgrade, downgrade or stamp, `alembic/env.py` writes the revisions whose builds may run on the schema as the comment on the `alembic_version` table: the current revision, then each parent while the migration above it is expand-only (`palinsesto/schema.py`). A build is ready when its `SCHEMA_REVISION` is the database's revision or on that list, so the running release stays ready while an expand migration is applied ahead of its deploy. A database behind the code, at a revision the list does not cover, or past a contract migration fails readiness. Read the list with `SELECT obj_description('alembic_version'::regclass)`.

## Privacy

Fixtures, stories and screenshots use invented or public album data only. Never commit `.env`, a Spotify client secret, or exports of a real Workspace.
