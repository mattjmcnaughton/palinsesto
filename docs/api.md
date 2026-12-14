# API reference

Every `/api` route answers JSON with `Cache-Control: no-store`. Errors are `{"detail": {"code", "message"}}`. Writes from the browser need the session cookie, `Origin` equal to `BROWSER_ORIGIN`, and `X-CSRF-Token` from `/api/auth/session`.

## Health

| Method | Path | Description |
| --- | --- | --- |
| GET | `/healthz` | Liveness |
| GET | `/readyz` | Database reachable and at the pinned Alembic revision (`routers/health.SCHEMA_REVISION`), or ahead of it by expand-only migrations |

## Sign-in

| Method | Path | Description |
| --- | --- | --- |
| GET | `/api/auth/login` | Redirect to Auth0 (code flow with PKCE and nonce) |
| GET | `/api/auth/callback` | Finish sign-in. 403 `identity_not_admitted` for an email not on the allowlist, 403 `identity_setup_required` for an identity nobody provisioned |
| GET | `/api/auth/session` | `{user, workspace, csrf_token}`, or 401 |
| POST | `/api/auth/logout` | Revoke the session |

## Desk

Under `/api/workspaces/{workspace_id}`. Every route here returns the whole desk (`GET /desk`'s shape): `artists`, `albums`, `weeks` (oldest first, the last open), `policy`, `current_week_id`, `week_numbers`, `candidates`, `checks`, `flow` (the open week's flow checks: genre runs, opener and closer), `ratings` (the 12-week ratings book: `lanes` and `daily` with plays, heavy, keep, neutral, pulled and unrated; `policy`, each rule's weeks held and its lane's weekly average; `worn_artists`; `worn_genres`; `gold_due`, with `due_in` weeks, 0 or less meaning due now), `picks` (the Producer Picks the owner approved: `album_id`, `reason`, `picked_on`), `spotify` (connection status without secrets, with `needs_reconnect` when the grant predates library sync) and `sync` (the latest library sync run: `id`, `state`, `phase`, `steps`, `counts`, `error_code`, `created_at`, `updated_at`, `finished_at`, or null) and `tagging` (the latest MusicBrainz genre tagging run, in the same shape, with counts `checked`, `matched` and `sorted`), `trails` (the latest Trails from Heavy rotation run, in the same shape, with counts `followed` and `drafted`) and `proposals` (pending Pick and Feature proposals from any agent or Trails, newest first, in the Producer's proposal shape plus `trail`: `label`, `player`, `similar`, `year` or null, and for a Feature `albums`: each `album_id` or `spotify_ref` with `title`, `artists`, `year`, `image_url`). Log entries carry `feature`: the title of the Feature they air in, or null.

A sync's `phase` is `saved`, `playlists`, `tracks`, `albums` or `done`. Its counts include totals (`saved_total`, `pending_albums`), what was imported, why albums or playlists were left out (`already_in_library`, `one_track`, `not_your_playlists`, `palinsesto_playlists`, `local_or_episode`), and `rate_limited` waits. A step Spotify rate-limits waits 30 seconds and runs again, up to 5 times in a row, before the run fails with `spotify_rate_limited`.

| Method | Path | Body | Description |
| --- | --- | --- | --- |
| GET | `/desk` | | The desk; opens this week if none is open |
| PUT | `/mix-settings` | `{guidance, discovery, era, variety, album_length, track_length, hours}` | Workspace guidance (up to 8,000 characters), familiar to experimental, old to new, focused to diverse genres, short to long albums and average tracks (0–100, neutral at 50), daily target (1–12 hours). |
| PUT | `/daily/{day}` | `{album_ids, opener?, closer?}` | Save up to 100 distinct Library albums in order for a YYYY-MM-DD date. An empty list clears the draft only. Leave out both `opener` and `closer` to keep the stored pins (dropped when their album leaves); a pin outside the order, or one album as both, answers 422 `invalid_slots`. The desk returns `daily[day]` with `opener`, `closer` and `flow`. |
| POST | `/log/entries` | `{album_id}` | Add to the open week, with the engine's lane and reason |
| DELETE | `/log/entries/{album_id}` | | Pull from the open week |
| POST | `/log/move` | `{album_id, to}` | Reorder |
| PUT | `/log/order` | `{album_ids, opener?, closer?}` | The open week's whole log in a new order, with its pins (null unpins). 409 `stale_order` when the albums differ from the log's; 422 `invalid_slots` as for daily mixes. Each week returns `opener` and `closer`. |
| POST | `/sequence` | `{album_ids, opener?, closer?, log?}` | Draft an air order for 2 to 40 Library albums; writes nothing. With `log: true` the albums are the open week's, and each Feature stays together in its order. Returns `{source: "producer" or "rules", note, steps: [{album_id, segue, energy}], opener, closer, flow}`. The Producer makes one request on the User's model key, with no tools or web search; `note` says why the rules drafted it instead. Browser only. |
| POST | `/refine` | `{album_ids, opener?, closer?, history?: [{role: "owner" or "producer", text}], message}` | One turn of Refine on a lineup of 1 to 40 Library albums: the owner's message (up to 300 characters) after the earlier turns. Writes nothing. Returns `{reply, album_ids, opener, closer, changes: [{album_id, change: "added", "removed" or "moved", why}], seconds, cost_usd}`; a turn that only answers leaves `album_ids` as sent with no changes. PUT the daily mix to apply. The Producer makes one request on the User's model key, with no tools or web search, reading the Tune settings and guidance, the last 8 turns, each album's lane and reason, and up to 36 other Spotify albums from the Library (candidates first). 409 without a model key, 502 when the answer doesn't hold up. Browser only. |
| PUT | `/log/brief` | `{brief}` | The open week's brief: one line of mood, up to 200 characters, folded to one line; `""` clears it. The Producer reads it each turn, and `read_desk` returns it. |
| POST | `/log/skip` | `{album_id}` or `{}` | Skip for this week, or bring every skipped album back |
| POST | `/log/close` | | Close the open week (409 if empty) and open the next |
| PATCH | `/weeks/{week_id}/entries/{album_id}` | `{verdict?, clear_verdict?, note?}` | `verdict` is `heavy`, `keep`, `neutral` or `pulled`. Verdicts only on closed weeks (409 otherwise) |
| PATCH | `/daily/{day}/entries/{album_id}` | `{verdict?, clear_verdict?, note?}` | The aircheck for a daily mix: a verdict or note on one of that day's albums. Verdicts only once the day is over in the Workspace time zone (409 `not_aired`); an album not in the mix answers 404. The desk returns them in `daily[day].marks`. |
| PATCH | `/albums/{album_id}` | `{note?, genre?}` | Edit a catalog album |
| PUT | `/albums/{album_id}/kick` | `{weeks?}` (1 to 104; leave out for good) | Kick an album out of the crate |
| DELETE | `/albums/{album_id}/kick` | | Bring a kicked album back |
| DELETE | `/albums/{album_id}/links/{service}` | | Unpatch a service link |
| PUT | `/policy` | full policy | Replace the rotation policy (422 if minimum ≥ maximum) |
| PUT | `/playlist-names` | `{weekly, daily}` | Name templates for sent playlists; each needs a date token such as `YYYY` or `DD` (422 otherwise). The desk returns them as `playlist_names` |
| DELETE | `/picks/{album_id}` | | Remove a Pick |

## Spotify

Also under `/api/workspaces/{workspace_id}`. Failures answer `spotify_<code>` with the fix in `message`; codes are in `integrations/spotify.ERRORS`.

| Method | Path | Description |
| --- | --- | --- |
| GET | `/spotify/setup` | `{redirect_uri, redirect_problem}` for the setup guide |
| PUT | `/spotify/credentials` | `{client_id, client_secret}`: verified with Spotify, then sealed; returns the desk |
| GET | `/spotify/connect` | Redirect to Spotify's consent page (PKCE) |
| GET | `/api/spotify/callback` | Spotify's redirect target; stores the token or the error, then returns to `/#/settings` |
| POST | `/spotify/sync` | 202: queue a library sync, or return the active one; `{job: {id, created}, desk}`. 409 `spotify_reconnect_required` until the owner connects again with every scope in `SCOPES` |
| DELETE | `/spotify/sync` | Stop the active sync; albums it imported stay |
| POST | `/spotify/search` | `{q}`: up to 10 albums, each with `in_catalog` |
| POST | `/spotify/import` | `{ref, add}`: catalog the album, and add it to the open week |
| POST | `/spotify/daily/{day}` | Send a nonempty daily mix in order. Only updates that date’s private playlist. The desk returns `daily[day]` with `album_ids` and `sent`. |
| POST | `/spotify/send` | Create or replace the open week's private playlist; records `sent`. Both sends rewrite the playlist's description with the show sheet's story |
| DELETE | `/spotify` | Forget the credentials and token; the catalog and links stay |

## Sources

Also under `/api/workspaces/{workspace_id}`. MusicBrainz, ListenBrainz and Wikidata need no key and no setup.

| Method | Path | Description |
| --- | --- | --- |
| POST | `/sources/tags` | 202: queue genre tagging of Unsorted albums from MusicBrainz, or return the active run; `{job: {id, created}, desk}`. It links each album and its artists to their MusicBrainz IDs and sets the genre only on albums still Unsorted. A run that finds MusicBrainz busy for six steps in a row stops with `musicbrainz_busy` |
| DELETE | `/sources/tags` | Stop tagging; genres already set stay |
| POST | `/log/features/clear` | `{title}`: break a Feature up; its albums stay on the log. Moving (`/log/move`) or ordering (`PUT /log/order`) keeps a Feature's albums together |
| POST | `/trails` | 202: queue Trails from Heavy rotation, or return the active run; `{job: {id, created}, desk}`. Drafts Pick proposals with interface `trails`; apply or dismiss them with the Producer's proposal routes |
| DELETE | `/trails` | Stop following trails; drafted Picks stay |

## Discover

Also under `/api/workspaces/{workspace_id}`, browser session only. A card is `{id, title, artists, year, first_release, genre, minutes, image_url, reason, source, source_url, state}`.

| Method | Path | Description |
| --- | --- | --- |
| GET | `/discover` | `{waiting, run, guidance}`: the waiting cards, oldest first; the latest Discover run (the job shape, with counts `searched`, `found`, `dropped`, `linked`, `search_failed` and `cost_microusd`); and what the owner is looking for |
| PUT | `/discover/guidance` | `{guidance}`, up to 300 characters, whitespace collapsed; later batches follow it. Answers like `GET` |
| POST | `/discover` | 202: queue a batch until 12 albums wait, or return the active run; answers like `GET`. One web search request (at most three Exa searches) when the owner has a model key, then ListenBrainz and MusicBrainz |
| DELETE | `/discover` | Stop the batch; albums already found stay |
| POST | `/discover/{id}` | `{decision: "interested" \| "passed"}`. Interested makes the album a catalog record linked to MusicBrainz (and Spotify when one search finds it) and a Pick with the card's reason, puts it Up next, and returns the desk; Passed returns the card. 409 `discovery_settled` once decided |
| POST | `/discover/{id}/undo` | Back to waiting, and returns the desk. Undoing Interested removes its Pick, and the album when Discover made it and it is on no log or daily mix |
| DELETE | `/discover/up-next/{album_id}` | Take an album off Up next; it stays a Pick. Returns the desk, whose `up_next` lists the album IDs Auto-fill places first, oldest first |

## Schedules

Also under `/api/workspaces/{workspace_id}`, browser sessions only.

| Method | Path | Description |
| --- | --- | --- |
| GET | `/schedules` | `{time_zone, schedules}`: one entry per kind (`daily_mix`, `library_sync`, `genre_tagging`) with `enabled`, `days` (Monday 0 to Sunday 6), `time` (`HH:MM`, local), `next_run` (ISO, or null when off) and `last` (`on`, `outcome` queued, started, sent, kept, skipped or failed, a safe `error` code, and counts in `detail`). A kind never saved is off |
| PUT | `/schedules/{kind}` | `{enabled, days, time}`; returns the same shape as GET. 422 `invalid_schedule` when enabled with no days. A time already past today starts on the next scheduled day |

## Producer

Under `/api/workspaces/{workspace_id}/producer`, browser sessions only. A turn without the User's model key answers 403 `model_key_required`.

| Method | Path | Description |
| --- | --- | --- |
| GET | `` | `{proposals, memories, model_key, provider, web_tools}` |
| GET | `/usage` | Spend this month and the key's limit |
| GET, DELETE | `/conversation` | The current conversation (kept 30 days), or clear it |
| POST | `/messages` | `{text}`: a streamed turn (SSE events `delta`, `tool`, `proposal`, `memory`, `done`, `error`) |
| POST | `/proposals/{id}/apply`, `/proposals/{id}/dismiss` | Apply a Proposal (returns the desk) or dismiss it |
| POST | `/memories/{id}/keep`, `/memories/{id}/dismiss` | Keep or dismiss a Memory |
| GET | `/prep` | `{sheet, run, prep_hour}`: the latest Monday prep sheet (`state` preparing, ready or failed; `note`, `picks` with their Proposal state, `currents`, `gold`, `anniversaries`, `cost_usd`, `error`) and its job run |
| POST | `/prep` | Prepare this week now (202); replaces this week's sheet. Drafted Picks are pending Proposals |

## API keys and tools

| Method | Path | Description |
| --- | --- | --- |
| GET, POST | `/api/api-keys` | List keys, or `{name}` to make one; the token is returned once |
| DELETE | `/api/api-keys/{id}` | Revoke |
| GET | `/api/tools` | The tool catalog with JSON schemas (`Authorization: Bearer pal_…`) |
| POST | `/api/tools/{name}` | Run a tool with its arguments as the body. The source tools (`match_albums`, `musicbrainz_album`, `albums_for_genre`, `similar_artists`, `awards`) answer `musicbrainz_busy` (503), `<source>_unavailable` (502) or `<source>_not_found` (404) when a source fails |
| POST | `/mcp` | The same catalog over MCP (streamable HTTP); see `technical/mcp-clients.md` |
