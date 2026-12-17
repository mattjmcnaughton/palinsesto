# Palinsesto

Palinsesto plans sessions of whole albums and sends each to Spotify as a playlist. A session is one day's lineup: new releases, artists you've never played, five-star albums coming back, and more from your favourite artists. After you play a session you give its albums 1 to 5 stars, and those ratings shape what's offered next.

Albums and artists are Palinsesto's own, kept in your Library. Spotify supplies your saved albums, album search and the playlist through your own Spotify developer app, and is only a link on each album, so your history doesn't depend on it.

> **Try it in two minutes.** Run `.agents/setup` and then `just storybook-fe`, and open http://localhost:6006. You'll see every screen on synthetic demo data, with no database, sign-in or Spotify account needed. When you want your own, follow [Run it locally](#run-it-locally).

![The open session: its four steps, the lineup with each album's lane and reason, and the Library beside it](docs/screenshots/session.png)

## What it does

- **Session** takes one lineup through four steps. **Generate** fills it from Tune within its limits, each album with a reason built from your own history. **Refine** changes it in conversation with the Maestro. **Finalize** locks it. **Send** makes a private Spotify playlist with every track of each album in order.
- **Lanes** say why an album is offered: **New releases**, **First plays** (artists you've never played), **Five stars** (back after a cooldown), **Favourite artists** and **Picks** (albums you approved from a proposal).
- **History** keeps every closed session. Give each album 1 to 5 stars or mark it Missed (it comes back in the next session), and favourite or block its artist; Stats shows how the last twelve weeks went.
- **Library** is your own albums and artists. Each album page shows the services it's linked to.
- **Discover** shows new albums one at a time to mark Interested or Not for me.

| History | Album page |
| --- | --- |
| ![History with albums to rate above past sessions, and Stats beside them](docs/screenshots/history.png) | ![An album page with its links to Spotify and Bandcamp](docs/screenshots/album-page.png) |

<img src="docs/screenshots/spotify-setup.png" alt="The in-app Spotify setup guide in Settings" width="400" align="right">

**Spotify setup happens in the app.** Settings walks you through creating your own Spotify developer app, gives you the exact redirect URI to copy, and explains each error if something goes wrong. Your client secret and Spotify sign-in are stored encrypted and never shown again.

Screenshots come from Storybook and use synthetic data only.

<br clear="right">

## Run it locally

You need Linux or macOS, `curl`, and [uv](https://docs.astral.sh/uv/). Docker is optional: it's used for Postgres.

### 1. Install the toolchain

```sh
.agents/setup
```

This installs Node (from `.nvmrc`), pnpm, just, Python 3.12 and the locked backend and frontend dependencies. It doesn't start any services.

### 2. Look around in Storybook

```sh
just storybook-fe        # http://localhost:6006
```

Open `Screens` for each screen of the app, in light, dark and at phone width, and `Screens/Spotify setup` for each Spotify state and error. Storybook serves mocked API responses, so nothing else has to run.

### 3. Start Postgres and migrate

```sh
cp .env.example .env
docker compose up -d --wait postgres     # Postgres on 127.0.0.1:5433
uv run alembic upgrade head
```

Without Docker, install Postgres from your distribution, create a `palinsesto` database, and set `DATABASE_URL` in `.env` to point at it.

### 4. Sign in and connect a fake Spotify

You can run the whole app signed in without an Auth0 tenant or a Spotify account. A synthetic sign-in provider and a fake Spotify run next to the app on your machine. Use `127.0.0.1` throughout, because Spotify rejects `localhost`.

```sh
uv run uvicorn tests.oidc_fixture:app --port 55439          # synthetic sign-in, auto-approves
uv run uvicorn tests.fakes.spotify_server:app --port 55440   # fake Spotify
(cd src/palinsesto/web/frontend && pnpm build)
```

Then provision your User and Workspace once, and start the app with the variables listed in [Running signed in, without Auth0 or Spotify](docs/development.md#running-signed-in-without-auth0-or-spotify):

```sh
uv run python -m palinsesto.bootstrap --issuer http://127.0.0.1:55439 --subject synthetic-user
```

Open http://127.0.0.1:55438 and click **Sign in**. In **Settings**, enter the fake Spotify's client ID `0123456789abcdef0123456789abcdef` and secret `fedcba9876543210fedcba9876543210`, click **Save credentials** and then **Connect Spotify**. Settings then shows "Connected as Synthetic Listener".

Never expose the auto-approving sign-in fixture publicly.

### 5. Use real sign-in and Spotify

To run it for yourself, fill in `.env`:

- `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`: an Auth0 (or other OIDC) regular web application with the callback `<BROWSER_ORIGIN>/api/auth/callback`.
- `OIDC_ALLOWED_EMAILS`: a JSON list of the emails allowed to sign in.
- `BROWSER_CSRF_SECRET`: a random string of at least 32 characters.
- `CONNECTION_SECRET_KEY`: a Fernet key, generated with the command in `.env.example`.

Provision your identity with `palinsesto.bootstrap`, using your provider's issuer and your user ID as the subject. Sign-in never creates a User. Then run `just dev` (backend on port 8000, frontend on 5173) and follow the Spotify guide in Settings.

## Develop

```sh
just gate                # format, lint, typecheck and unit tests (backend + frontend)
just test-integration    # needs PALINSESTO_TEST_DATABASE_URL pointing at a database named *test*
just dev                 # backend and frontend dev servers
```

- `src/palinsesto/`: the FastAPI backend. `src/palinsesto/web/frontend/`: the React frontend and its Storybook.
- [CONTEXT.md](CONTEXT.md): the domain language. [docs/plan.md](docs/plan.md): decisions and delivery order. [docs/architecture.md](docs/architecture.md): read before adding modules.
- [docs/development.md](docs/development.md): the full development guide, including tests, Storybook fixtures and migrations.
- `prototype/`: the original frontend-only prototype ("Rotation") and design studies, kept for reference.

## Status

A working build: sign-in with Auth0, a single-owner Workspace, the Library, sessions, History and rules on Postgres, the Maestro, and the Spotify connection with an in-app setup guide. It runs at https://palinsesto.mattjmcnaughton.com on an Amp Box, and only Matt can sign in; see [box-operations.md](docs/technical/box-operations.md). Anyone else can leave their email with **Request access** on the signed-out page.

![The signed-out page: the tagline over the landscape print, Request access, and the Session, Discover and History screens on a phone and on a computer](docs/screenshots/signed-out.png)
