# Running and debugging the deployment on an Amp Box

Palinsesto runs as the `palinsesto` deployment on the shared Amp Box
`mattjmcnaughton/apps`, at https://palinsesto.mattjmcnaughton.com (the `onamp.dev`
URL redirects there), with Neon PostgreSQL and Auth0 sign-in. It follows Accanto's
and Shelfmark's runbooks. Sign-in is restricted to Matt: his email is the only one
allowlisted, and only his Auth0 identity is provisioned.

The deployment will hold a real listening history and Spotify credentials. Debug it
from logs, health endpoints, schema state and provider metadata; none of them needs
to read catalog rows or connection secrets, and none should.

## What runs where

| Piece | Where | Notes |
| --- | --- | --- |
| Build | The orb running `amp boxes deploy` | `scripts/box-build.sh` builds a relocatable CPython 3.12, the locked dependencies and the palinsesto wheel with the SPA into `box-release/`. No source, tests or fakes ship. |
| Web service | Box `mattjmcnaughton/apps`, deployment `palinsesto`, service `web` | Defined in `.amp/box.yaml`. Uvicorn access logs are off, because Spotify's OAuth callback carries a one-time code in its query string. |
| Database | Neon project `palinsesto` (`icy-hat-58270909`, Postgres 16, 7-day restore window) | `palinsesto_owner` runs migrations and never reaches the Box. `palinsesto_app` is the restricted runtime login in the Box's `DATABASE_URL`. |
| Sign-in | Auth0 application `palinsesto` | Regular web app, authorization code only. Callbacks for the custom domain and the `onamp.dev` URL. |
| Deploy target | `.amp/box-deploy.json` | Box, deployment name, branch `main` and the custom domain. |
| Spotify | Each Workspace owner's own Spotify developer app | Redirect URI `<deployment URL>/api/spotify/callback`, shown with a copy button in Settings. Palinsesto holds no Spotify app of its own. |

Runtime configuration lives on the deployment, never in Git:

- Secrets: `DATABASE_URL` (asyncpg URL with `?ssl=verify-full`), `OIDC_CLIENT_ID`,
  `OIDC_CLIENT_SECRET`, `OIDC_ALLOWED_EMAILS` (a JSON list, such as
  `["me@example.com"]`), `BROWSER_CSRF_SECRET`, and `CONNECTION_SECRET_KEY`, the
  Fernet key that encrypts each Workspace's Spotify client secret and refresh token.
- Environment variable: `OIDC_ISSUER`, exactly as the provider's discovery document
  reports it. Auth0 issuers end with `/`.
- Set by Amp: `PORT` and `AMP_DEPLOYMENT_URL`, which becomes `BROWSER_ORIGIN`.
- Public profile pages are files in `$AMP_DEPLOYMENT_DATA_DIRECTORY/public-profiles/`
  (`PUBLIC_PROFILE_DIR`, set in `.amp/box.yaml`). The release folder is mounted read-only,
  so they can't live there. The data folder outlives deploys, and each start rewrites
  every page that is on. A `public_profile_unwritten` warning in the log means the folder
  isn't writable.
- Request access emails wait in `$AMP_DEPLOYMENT_DATA_DIRECTORY/access-requests.jsonl`
  (`ACCESS_REQUEST_INBOX`, set in `.amp/box.yaml`) until the app saves them to
  `access_request`, as it starts and as it stops and when the operator lists them.
  The data folder outlives deploys and crashes, so a waiting email is kept. An
  `access_requests_unsaved` warning means the file or the database couldn't be
  reached; the emails stay in the file for the next try.

Losing or rotating `CONNECTION_SECRET_KEY` makes stored Spotify secrets unreadable;
each owner then re-enters their client secret and reconnects. Back it up outside
the Box.

List what is stored, without values, with `manage_amp` (topics `secrets` and
`environment_variables`, operation `list`, scope `box`). Set values with the same
tool, which asks for them in a masked dialog.

## Deploying

Deploys use pushed code only. Migrate first, from an orb with the owner credential:

```sh
PGSSLROOTCERT=/etc/ssl/certs/ca-certificates.crt \
DATABASE_URL="<owner asyncpg URL with ?ssl=verify-full>" \
uv run alembic upgrade head
amp boxes deploy
```

Grant `palinsesto_app` `SELECT, INSERT, UPDATE, DELETE` on the tables a migration
adds, and `USAGE` on their identity sequences. Migration 0004 does this itself when
the role exists. `/readyz` returns 503 until the database is at `SCHEMA_REVISION` or
ahead of it by expand-only migrations, so the running release stays ready between an
expand migration and the deploy. After a contract migration (`expand = False`) the
old release fails readiness until the new one is deployed, so deploy right after it.

### Startup must stay under the Box's 10-second wait

After it restarts the service, the Box runner waits about 10 seconds for the port.
If nothing listens by then, it switches back to the previous release, which gets
the same wait, and the deploy fails. Neither wait can be set: `.amp/box.yaml` has
no option for it. Uvicorn listens only after the app is imported and the lifespan
startup has finished, so both must fit well inside 10 seconds.

- The release folder is read-only, so Python can't write bytecode there.
  `scripts/box-build.sh` compiles the interpreter's standard library and `site`
  with unchecked hashes. Without that step, every start compiled about 6,500
  modules from source: 8 to 17 seconds on the Box, which caused the first-try
  failures before 2026-12-29.
- Startup imports nothing heavy it doesn't need. The Maestro's `pydantic_ai`
  loads on first use (`test_app.py` fails if `palinsesto.app` loads it).
- The lifespan doesn't wait for the database. It starts the job runner and
  schedule loop, then writes the public pages and saves waiting access requests
  in the background, while the runner's first pass wakes Neon anyway. `/readyz`
  still checks the database and schema on every call.

To check a release's startup time, compare the journal's `Started` line from
systemd with uvicorn's `Uvicorn running on` line. From `amp boxes exec` the import
alone can be timed as the app:
`cd box-release && PYTHONPATH=site python/bin/python3 -X importtime -c 'import palinsesto.app'`.

## Debugging with Amp

```sh
amp boxes deployments mattjmcnaughton/apps    # status, ID, port, commit
amp boxes exec mattjmcnaughton/apps --deployment palinsesto \
  'curl -s localhost:<port>/healthz; echo; curl -s localhost:<port>/readyz'
amp boxes exec mattjmcnaughton/apps \
  'sudo journalctl -u amp-box-deploy-<deployment-id>-svc-web.service -n 200 --no-pager -o cat'
```

- `/healthz` failing: the process is not running; read the log.
- `/readyz` `"database": "unreachable"`: check `DATABASE_URL`, Neon and TLS.
- `/readyz` `"schema incompatible"`: the database is behind the build (run the
  migration) or past a contract migration the build predates (deploy the newer
  build). `SELECT obj_description('alembic_version'::regclass)` lists the revisions
  that may run.
- Settings validation errors can echo configuration values. Redact emails and
  connection URLs before pasting logs anywhere.

### Sign-in problems

- A 503 from `/api/auth/login`: issuer, origin, client ID or CSRF secret missing.
- `identity_not_admitted`: wrong issuer, unverified email, or an email not in
  `OIDC_ALLOWED_EMAILS`.
- `identity_setup_required`: no User exists for that exact issuer and subject.
  Provision it from an orb with the owner credential (the subject is the user's
  `user_id` in Auth0, such as `auth0|…`):

  ```sh
  PGSSLROOTCERT=/etc/ssl/certs/ca-certificates.crt DATABASE_URL="<owner asyncpg URL>" \
  uv run python -m palinsesto.bootstrap --issuer "<OIDC_ISSUER>" --subject "<user_id>"
  ```

### Adding a new person

People ask with Request access on the signed-out page. List the requests as the
deployment's own account, which has its database secret and runs in the live
release (one JSON line each, oldest first; it first saves the ones still waiting
in the inbox file, and the emails stay out of logs):

```sh
amp boxes exec mattjmcnaughton/apps --deployment palinsesto --as-app \
  'cd box-release && ACCESS_REQUEST_INBOX="$AMP_DEPLOYMENT_DATA_DIRECTORY/access-requests.jsonl" PYTHONPATH=site PGSSLROOTCERT=site/certifi/cacert.pem python/bin/python3 -m palinsesto.access_requests'
```

To let someone in:

1. Add their email to the `OIDC_ALLOWED_EMAILS` secret (keep it a JSON list) and
   redeploy.
2. Find their Auth0 `user_id` (Auth0 dashboard, User Management, Users) and
   provision their identity with `palinsesto.bootstrap`, as under
   `identity_setup_required` above. Sign-in never creates a User.

Until both are done, their sign-in returns to the signed-out page with "Not on
the list yet" and the Request access form. `palinsesto_app` may delete requests
(`DELETE FROM access_request WHERE ...`) to clear junk.

### Spotify problems

These are per Workspace and are explained to the owner in Settings; the operator
usually has nothing to fix. The connection stores a safe error code only, never a
token, code or secret: `invalid_client`, `redirect_mismatch`, `access_denied`,
`not_allowlisted`, `premium_required`, `token_revoked`. If owners see
`secret_unreadable` after a deploy, `CONNECTION_SECRET_KEY` changed.

### Albums held more than once

Imports no longer make copies (`repositories/desk.twin`), but copies made before
stay until merged. `palinsesto.library_twins` runs as the deployment's own account,
like the access request list:

```sh
amp boxes exec mattjmcnaughton/apps --deployment palinsesto --as-app \
  'cd box-release && PYTHONPATH=site PGSSLROOTCERT=site/certifi/cacert.pem python/bin/python3 -m palinsesto.library_twins --counts'
```

`--counts` prints only numbers per Workspace: copies, causes, singles and EPs left
alone, and session entries that would move. With no flag it also lists each album,
its copies and the copy kept. That reads the owner's Library, so run it only with
the owner's go-ahead and keep its output out of the repository and logs. `--apply`
merges everything the dry run lists, in one transaction per Workspace. It is a
write to production data, so run it only after the owner approves that list
(CONSTITUTION §7). Neon's 7-day restore window is the way back.

## Privacy rules for agents

- Do not start Amp threads on the Box against the `palinsesto` deployment, and do
  not enable the Box review widget on it.
- Do not read `service_connection` or `service_authorization` rows, and never decrypt
  a stored secret.
- Integration tests and `just storybook-fixture` only target a database whose name
  contains `test`. Never point them at Neon.
