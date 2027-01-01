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
| GET | `/api/auth/callback` | Finish sign-in. An email not on the allowlist, or an identity nobody provisioned, goes back to `/?refused=not_invited`, the signed-out page with Request access |
| GET | `/api/auth/session` | `{user, workspace, csrf_token}`, or 401 |
| POST | `/api/auth/logout` | Revoke the session |

## Request access

`POST /api/access-requests` with `{email, website}` is the one write that needs no sign-in, as in Accanto and Koach. It always answers 202 `{"requested": true}`, whether the email is new, already asked or allowlisted, so it reveals nothing about who uses Palinsesto. A filled `website` (a field hidden from people) is answered but not stored. The email is lowercased and kept once; past `ACCESS_REQUESTS_PER_HOUR` (100) new emails an hour from everyone it answers 429 `too_many_requests`, and a malformed email 422. It opens no database connection: requests wait in `ACCESS_REQUEST_INBOX`, a file the app moves into the `access_request` table as it starts and stops and when the operator lists them. Not in the tool catalog or MCP: requests belong to no Workspace.

## Desk

Under `/api/workspaces/{workspace_id}`. Every route here returns the whole desk (`GET /desk`'s shape): `artists` (each with `mark`, `favourite`, `blocked` or null, and `marked_on`), `albums`, `spin_sessions` (oldest first, the last open; each with `id`, `starts_on`, `name`, `closed`, `played` (closed after a Send, or rated: only these are History, played albums and Stats), `finalized`, `sent`, `skipped`, `brief`, `pinned` (album IDs in lineup order) and `entries`, each with `stars` and `missed`), `rules` (`min_hours`, `max_hours`, `min_new_releases`, `min_first_plays`, `min_favourites`, `max_genre_share`, `no_repeat_artist`, `favourite_cooldown_weeks`, `new_release_window_days`), `tune` (the Tune settings, in `PUT /tune`'s shape), `open_spin_session_id`, `candidates`, `checks`, `order_checks` (the open session's order checks: genre runs), `stats` (the last 12 weeks: `closed_sessions`, `played`, `rated`; `lanes` with plays, `stars` (counts of 1 to 5 stars) and unrated; `rules`, each rule's `met` of `sessions` and its lane's average a session; `worn_artists` with their `stars`; `worn_genres`; `five_stars_due`, each with `rated_on` and `due_in` weeks, 0 or less meaning due now), `picks` (the Maestro Picks the owner approved: `album_id`, `reason`, `picked_on`), `spotify` (connection status without secrets, with `needs_reconnect` when the grant predates library sync) and `sync` (the latest library sync run: `id`, `state`, `phase`, `steps`, `counts`, `error_code`, `created_at`, `updated_at`, `finished_at`, or null) and `tagging` (the latest MusicBrainz genre tagging run, in the same shape, with counts `checked`, `matched` and `sorted`), `trails` (the latest Trails from Favourites run, in the same shape, with counts `followed` and `drafted`) and `proposals` (pending Pick and Feature proposals from any agent or Trails, newest first, in the Maestro's proposal shape plus `trail`: `label`, `player`, `similar`, `year` or null, and for a Feature `albums`: each `album_id` or `spotify_ref` with `title`, `artists`, `year`, `image_url`). Entries carry `feature`: the title of the Feature they play in, or null.

A sync's `phase` is `saved`, `playlists`, `tracks`, `albums` or `done`. Its counts include totals (`saved_total`, `pending_albums`), what was imported, why albums or playlists were left out (`already_in_library`, `one_track`, `not_your_playlists`, `palinsesto_playlists`, `local_or_episode`), and `rate_limited` waits. A step Spotify rate-limits waits 30 seconds and runs again, up to 5 times in a row, before the run fails with `spotify_rate_limited`.

| Method | Path | Body | Description |
| --- | --- | --- | --- |
| GET | `/desk` | | The desk; opens a session if none is open, dated by the next New session day, else today. `discover_waiting` counts the albums waiting on Discover |
| GET | `/jobs` | | `{sync, tagging, trails, sending}`: the desk's latest job runs alone, in the same shape, and whether a Send is under way. The browser reads it every few seconds while one is queued or running or a Send is under way, then reads the desk once it ends |
| PUT | `/tune` | `{guidance, discovery, era, variety, album_length, track_length, hours, rules?}` | Workspace guidance (up to 8,000 characters), familiar to experimental, old to new, focused to diverse genres, short to long albums and average tracks (0–100, neutral at 50), target length (1–12 hours). Generate reads them. With `rules` (every key of `rules`), Tune's limits are saved in the same write. |
| PUT | `/spin-session/lineup` | `{album_ids, pinned?}` | Save the open session's lineup: up to 100 distinct Library albums in order, with the albums pinned in their places. Leave out `pinned` to keep the pins of the albums that stay; a pin outside the order answers 422 `invalid_pins`. `opener` and `closer`, from before row pins, are accepted as extra pins. 409 `finalized` once finalized; Refine applies through it. |
| POST | `/spin-session/generate` | | Fill the lineup from Tune within its limits, keeping albums already on it. With guidance or a brief and a model key, one Maestro request plans it in play order and may add albums from outside the Library (confirmed on MusicBrainz, linked to Spotify); otherwise no model call |
| PUT | `/spin-session/finalize` | `{final}` | Lock the lineup for Send (`true`) or reopen it (`false`) |
| POST | `/spin-session/entries` | `{album_id}` | Add to the open session, with the engine's lane and reason |
| DELETE | `/spin-session/entries/{album_id}` | | Remove from the open session |
| POST | `/spin-session/move` | `{album_id, to}` | Reorder |
| PUT | `/spin-session/order` | `{album_ids, pinned?}` | The open session's whole lineup in a new order, with its pins (`[]` unpins all). 409 `stale_order` when the albums differ from the lineup's; 422 `invalid_pins` as above. |
| POST | `/sequence` | `{album_ids, pinned?}` | Draft an order for 2 to 40 Library albums; writes nothing. Each pinned album keeps its place (a pin on the last album stays last), and each Feature on the open session stays together in its order. Returns `{source: "maestro" or "rules", note, steps: [{album_id, segue, energy}], pinned, order_checks}`. The Maestro makes one request on the User's model key, with no tools or web search; when it can't, `source` is `rules` and `note` is "Drafted without the Maestro." Browser only. |
| GET | `/spin-session/refine` | | The open session's Refine conversation, kept on the server: `{turns}`, oldest first. Each turn has `id`, `role` (`owner` or `maestro`), `text`, `state` (`pending`, `done` or `failed`) and `error`; an answered Maestro turn adds `base` (the lineup it worked on, `{album_ids, pinned}`), `album_ids`, `pinned`, `changes: [{album_id, change, why}]` and `seconds`. A reply left pending by a restart is started again here. Browser only. |
| POST | `/spin-session/refine` | `{message}` | 202: the owner's next message (up to 300 characters). Writes it and a pending Maestro turn, and starts a `refine` job run that answers it, so the reply finishes without the browser. The Maestro reads Tune and guidance, the last 8 turns with what they changed, each album's lane and reason, and up to 36 other Library albums, in one request with no tools. It talks about the latest unused revision of the lineup. Applying is PUT `/spin-session/lineup`. 409 without a model key, while a reply is pending, or once finalized |
| DELETE | `/spin-session/refine` | | Start over: delete the open session's conversation |
| PUT | `/spin-session/brief` | `{brief}` | The open session's brief: one line of mood, up to 200 characters, folded to one line; `""` clears it. The Maestro reads it each turn, and `read_session` returns it. |
| PUT | `/spin-session/tune` | `{tune}` | The open session's own Tune sliders (`discovery`, `era`, `variety`, `album_length`, `track_length`, `hours`), or `null` for the standing ones. The desk's `tune` is the standing Tune with these over it; `usual_tune` is the standing Tune alone |
| PUT | `/upcoming-sessions/{day}` | `{brief?, tune?}` | Write ahead for a day after the open session's, up to 60 days from today (409 `not_upcoming` otherwise). Only the fields sent change; a day left with no brief and a `null` Tune is dropped. The desk lists them as `upcoming_sessions`, and the session that opens on that day takes them |
| POST | `/spin-session/skip` | `{album_id}` or `{}` | Skip for the open session, or bring every skipped album back |
| POST | `/spin-session/next` | | Close the open session and open the next, dated by the next New session day |
| PATCH | `/spin-sessions/{id}/entries/{album_id}` | `{stars?, missed?, clear_rating?, note?}` | `stars` is 1 to 5; `missed: true` marks an album the owner didn't get to; `clear_rating` clears either. Stars and Missed only on closed sessions (409 otherwise) |
| PUT | `/artists/{artist_id}/mark` | `{mark}` | `favourite`, `blocked`, or `null` to clear |
| PATCH | `/albums/{album_id}` | `{note?, genre?}` | Edit a Library album |
| POST | `/albums/find` | `{title, artist?}` | Find an album by title and artist, from MusicBrainz first and from one Spotify search only when MusicBrainz lacks it. Adds nothing. `{album}`: `musicbrainz_id` or `spotify_ref`, `title`, `artists`, `year`, `image_url` and `album_id` when the Library holds it; null when neither source has it |
| POST | `/albums` | `{musicbrainz_id` or `spotify_ref, again?}` | Add an album from Find to the Library (a MusicBrainz album with no Spotify call; its Spotify link follows at the next sync or Send) and mark it; returns the desk |
| PUT | `/albums/{album_id}/again` | `{again}` (`soon`, `must`, `week` or null) | Mark an album Play again soon, Must include or Keep all week, or clear it. A desk album carries `again`, `again_on` and, for Keep all week, `again_until`, its last day |
| PUT | `/albums/{album_id}/kick` | `{weeks?}` (1 to 104; leave out for good) | Kick an album out |
| DELETE | `/albums/{album_id}/kick` | | Bring a kicked album back |
| DELETE | `/albums/{album_id}/links/{service}` | | Remove a service link |
| PUT | `/rules` | every key of `rules` | Replace Tune's limits alone (422 `invalid_rules` if minimum ≥ maximum) |
| PUT | `/playlist-names` | `{session}` | The name template for sent playlists; it needs a date token such as `YYYY` or `DD` (422 otherwise). Older `weekly` and `daily` templates are kept for library sync. The desk returns them as `playlist_names` |
| PUT | `/public-profile` | `{on, handle, name, sections}` | The public profile at `/p/{handle}`. `sections` is any of `session`, `five_stars`, `most_played`; `on` needs a `handle` of 2 to 30 lowercase letters, digits or hyphens (422 otherwise), and another Workspace's handle answers 409 `handle_taken`. The desk returns it as `public_profile` |
| DELETE | `/picks/{album_id}` | | Remove a Pick |

## Public profile

`GET /p/{handle}` serves the page as a file written on the last desk read or write, and on each start. It opens no database connection, reads no cookie and sets none. An unknown handle and a profile that is off both answer the same 404; more than 300 requests a minute from one address, pages and covers together, answer 429. Covers are small JPEG copies at `/p/covers/{name}.jpg`, saved once from the album's cover (Spotify's image server or the Cover Art Archive, never Spotify's API) the first time a page shows it; until then the album shows its genre colour. The page has no script, a policy that allows only its own style block and images from Palinsesto, `noindex`, and a 5-minute public cache with an ETag.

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
| POST | `/spotify/search` | `{q}`: up to 10 albums, each with `in_library` |
| POST | `/spotify/import` | `{ref, add}`: put the album in the Library, and add it to the open session |
| POST | `/spotify/send` | Finalize the open session and create or replace its private playlist; records `sent` and writes the playlist's description and cover. A failure after the playlist exists records no `sent`; the next send fills that playlist. Until it answers, every desk and `/jobs` response says `sending: true` |
| DELETE | `/spotify` | Forget the credentials and token; the Library and links stay |

## Sources

Also under `/api/workspaces/{workspace_id}`. MusicBrainz, ListenBrainz and Wikidata need no key and no setup.

| Method | Path | Description |
| --- | --- | --- |
| POST | `/sources/tags` | 202: queue genre tagging of Unsorted albums from MusicBrainz, or return the active run; `{job: {id, created}, desk}`. It links each album and its artists to their MusicBrainz IDs and sets the genre only on albums still Unsorted. A run that finds MusicBrainz busy for six steps in a row stops with `musicbrainz_busy` |
| DELETE | `/sources/tags` | Stop tagging; genres already set stay |
| POST | `/spin-session/features/clear` | `{title}`: break a Feature up; its albums stay on the lineup. Moving or ordering keeps a Feature's albums together |
| POST | `/trails` | 202: queue Trails from five-star albums, or return the active run; `{job: {id, created}, desk}`. Drafts Pick proposals with interface `trails`; apply or dismiss them with the Maestro's proposal routes |
| DELETE | `/trails` | Stop following trails; drafted Picks stay |

## Discover

Also under `/api/workspaces/{workspace_id}`, browser session only. A card is `{id, title, artists, year, first_release, genre, minutes, image_url, spotify_ref, reason, source, source_url, state}`; `spotify_ref` is the Spotify album MusicBrainz links it to. Only albums with one are listed or counted in `discover_waiting`.

| Method | Path | Description |
| --- | --- | --- |
| GET | `/discover` | `{waiting, run, guidance}`: the waiting cards, oldest first; the latest Discover run (the job shape, with counts `searched`, `found`, `dropped`, `linked`, `search_failed` and `cost_microusd`); and what the owner is looking for |
| PUT | `/discover/guidance` | `{guidance}`, up to 300 characters, whitespace collapsed; later batches follow it. Answers like `GET` |
| POST | `/discover` | 202: queue a batch until 6 albums wait in each section, or return the active run; answers like `GET`. One web search request (the model's own search, else at most three Exa searches) when the owner has a model key, then ListenBrainz (Fresh Releases and similar artists) and MusicBrainz |
| DELETE | `/discover` | Stop the batch; albums already found stay |
| POST | `/discover/{id}` | `{decision: "interested" \| "passed"}`. Interested makes the album a Library album linked to MusicBrainz and to the Spotify album its card plays, with no Spotify request, and a Pick with the card's reason, puts it Up next, and returns the desk; Passed returns the card. 409 `discovery_settled` once decided |
| POST | `/discover/{id}/undo` | Back to waiting, and returns the desk. Undoing Interested removes its Pick, and the album when Discover made it and it is on no lineup |
| DELETE | `/discover/up-next/{album_id}` | Take an album off Up next; it stays a Pick. Returns the desk, whose `up_next` lists the album IDs Generate places first, oldest first |

## Schedules

Also under `/api/workspaces/{workspace_id}`, browser sessions only.

| Method | Path | Description |
| --- | --- | --- |
| GET | `/schedules` | `{time_zone, schedules}`: one entry per kind (`daily_mix` for New session, `discover`, `library_sync`, `genre_tagging`) with `enabled`, `days` (Monday 0 to Sunday 6), `time` (`HH:MM`, local; Generate for New session), `next_run` (ISO, or null when off), `send_time` and `next_send` (New session's Send, or null) and `last` (`on`, `outcome` queued, started, generated, sent, kept, skipped or failed, a safe `error` code, and counts in `detail`). A kind never saved is off |
| PUT | `/schedules/{kind}` | `{enabled, days, time, send_time?}` (`send_time` for New session only, `HH:MM` or null); returns the same shape as GET. 422 `invalid_schedule` when enabled with no days. A time already past today starts on the next scheduled day |

## Maestro

Under `/api/workspaces/{workspace_id}/maestro`, browser sessions only. A turn without the User's model key answers 403 `model_key_required`.

| Method | Path | Description |
| --- | --- | --- |
| GET | `` | `{proposals, memories, model_key, provider, web_tools}` |
| GET | `/usage` | Spend this month and the key's limit |
| GET, DELETE | `/conversation` | The current conversation (kept 30 days), or clear it |
| POST | `/messages` | `{text}`: a streamed turn (SSE events `delta`, `tool`, `proposal`, `memory`, `done`, `error`) |
| POST | `/proposals/{id}/apply`, `/proposals/{id}/dismiss`, `/proposals/{id}/undo` | Apply a Proposal (returns the desk) or dismiss it. Undo puts back what an applied Tune change set, unless the owner changed that part since, and proposes it again (returns the desk; 409 for anything else) |
| POST | `/memories/{id}/keep`, `/memories/{id}/dismiss` | Keep or dismiss a Memory |
| GET | `/prep` | `{sheet, run, prep_hour}`: the latest Monday Prep (`state` preparing, ready or failed; `note`, `picks` with their Proposal state, `new_releases`, `favourites`, `anniversaries`, `cost_usd`, `error`) and its job run |
| POST | `/prep` | Prepare this week now (202); replaces this week's Prep. Drafted Picks are pending Proposals |

## API keys and tools

| Method | Path | Description |
| --- | --- | --- |
| GET, POST | `/api/api-keys` | List keys, or `{name}` to make one; the token is returned once |
| DELETE | `/api/api-keys/{id}` | Revoke |
| GET | `/api/tools` | The tool catalog with JSON schemas (`Authorization: Bearer pal_…`) |
| POST | `/api/tools/{name}` | Run a tool with its arguments as the body. `read_desk` and `read_log_book` were renamed `read_session` and `read_history`; the old names answer with the new payload until 15 January 2027 and are not listed by `GET /api/tools`. The source tools (`match_albums`, `musicbrainz_album`, `albums_for_genre`, `similar_artists`, `awards`) answer `musicbrainz_busy` (503), `<source>_unavailable` (502) or `<source>_not_found` (404) when a source fails |
| POST | `/mcp` | The same catalog over MCP (streamable HTTP), which also lists `read_desk` and `read_log_book` until 15 January 2027; see `technical/mcp-clients.md` |
