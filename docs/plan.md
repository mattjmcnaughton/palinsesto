# Palinsesto build plan

Build Palinsesto the way Accanto is built:

- Scaffold it from the `python-web` (Postgres) and `frontend-react` Copier templates.
- Design screens in Storybook against MSW mocks.
- Run on Neon Postgres behind Auth0.
- Deploy it as an Amp Box.

The design came out of [this thread](https://ampcode.com/threads/T-01a1f8c5-d7f3-75a1-8335-faa41c0b6ccb).

## Decided

- **Name:** Palinsesto, the Italian word for a broadcast schedule.
- **Vocabulary (decided, built):** one plain vocabulary replaces the radio, vinyl and playlist metaphors, in the screens, the code, the API, the docs and the agent tools: Session, Lineup, Library, Album, Lane, Stars, Played, History, Rules, Order, Tune, Proposal. [CONTEXT.md](../CONTEXT.md) is the glossary, with the words it retires.
  - Lanes are New releases, First plays, Five stars, Favourite artists, Picks and Manual. A blocked artist's albums are offered in no lane, new releases included.
  - The log book, the aircheck and the ratings book are one screen, History: To rate, Past sessions and Stats.
  - No data moves. Stored names that differ (the `workspace.policy` and `mix_settings` columns, the `prep_sheet` table, the `daily_mix` and `scheduled_mix` kinds) stay and are translated where they are read and written. Renaming one is a migration and needs its own decision.
  - The agent tools `read_desk` and `read_log_book` became `read_session` and `read_history`; the old names answer until 15 January 2027.
  - `desk` stays as the code name of the response that carries a Workspace's whole state. It is not a product word.
- **Visual direction:** started from "Rotation", a dark radio programmer's desk; the radio wording was later retired (Vocabulary, above). See `prototype/app/` and `prototype/design-directions/rotation.html`.
- **Stack and conventions:** follow Accanto (`mattjmcnaughton/accanto`): FastAPI, SQLAlchemy, Alembic, uv, ruff, ty and pytest, plus a React frontend with TanStack Router and Query, Tailwind, Biome, Vitest, and Storybook with MSW.
  - Layers: routers, then services, then repositories.
  - Pure domain rules live in `domains/`, with no HTTP, database or clock access.
  - Provider-specific code lives in `integrations/<provider>.py`.
- **Accounts:** a User signs in with Auth0. A Workspace has a single owner (`workspace.owner_id`), like Accanto's Entity. Every musical record belongs to a Workspace. There are no multi-member workspaces for now.
- **Library:** artists and albums are the app's own. Service links (`spotify:album:…`, Apple Music, Bandcamp) are child rows, and sessions and ratings never point at a service ID directly.
- **Third-party credentials:** one encrypted service connection per Workspace and service. Use Fernet with a server key, as Accanto PR #39 does for YNAB. Never return secrets to the browser.
- **Sign-in admission (decided: Matt only for now):** as in Accanto, two gates. The verified email must be on `OIDC_ALLOWED_EMAILS`, and an operator must first provision the exact Auth0 issuer and subject with `python -m palinsesto.bootstrap`, which creates the User and its Workspace. Sign-in never creates accounts.
- **Where the engine runs:** the candidate engine and the rule checks are Python (`domains/candidates.py`). The desk response returns candidates and checks with the Library, and the browser only displays them.
- **Spin sessions (decided, built):** one concept replaces the weekly log and daily mixes. A spin session is one lineup for one day and one playlist; the owner picks how often new ones start with the New session schedule (any weekdays, a Generate time, and optionally a Send time). It moves through Generate (the rules from Tune; with guidance or a brief, one Maestro request on the owner's key plans the order, as decided below), Refine (the Maestro, with Why? on each row), Finalize and Send. Only the open session can be edited. The prep sheet stays weekly on Mondays. Migration 0023 adds `spin_session` and `spin_entry`; A one-off copy moved weeks (named "Week N") and sent or rated daily mixes into them on 2026-12-14, and contract migration 0024 dropped `week`, `log_entry` and `daily_mix`.
- **Generate follows the guidance (decided, built 2026-12-15):** Generate used to read only the Tune sliders, so instructions such as "start the day with a worship album" never reached it. Now, when the owner wrote guidance or a brief and has a model key, Generate asks the Maestro once (`services/guided.py`) to plan the lineup in play order from the plain fill and a few Library albums of every genre, with web search when `PRODUCER_WEB_TOOLS` is on. Albums it names from outside the Library are confirmed on MusicBrainz, found with one Spotify search in the background budget, and added to the Library; ones it can't confirm are left out. The plan is checked like the plain fill (`domains/generate.follow`), and an album the guidance places first or last is pinned as opener or closer. Sequence reads the guidance and brief too. Without guidance, a brief or a key, Generate is unchanged and still one write.
- **Agent, MCP and API (decided, built):** copied from Accanto's design (PRD 02 and TDD 03 on Accanto PR #39), with Koach's MCP mount.
  - One tool catalog (`services/tools.py`), exposed to the built-in Maestro, as REST at `/api/tools` and as MCP at `/mcp`, both with API-key bearer tokens.
  - Writes only create Proposals; the owner applies them in the browser. Memory is per User, proposed by agents and kept by the owner.
  - Zero-data-retention providers only. Each User has their own OpenRouter key with a spending limit, as in Aleph; there is no shared key.
  - Web search and fetch would go through OpenRouter's server tools with `engine=exa`, so no separate Exa key. OpenRouter's ZDR setting covers model inference only; Exa calls follow OpenRouter's Exa account and Exa's terms, and Exa offers ZDR only on its own Growth plan. Matt accepted Exa's standard retention through OpenRouter on 2026-12-13, so production sets `PRODUCER_WEB_TOOLS=true`; it stays off by default elsewhere. Fetched pages are untrusted input.
  - Agent suggestions land in a Picks lane with no weekly minimum. Discogs and Last.fm stay out.

- **Ratings (decided 2026-12-15, built):** Matt replaced the four album verdicts with 1 to 5 stars on albums, a Favourite or Blocked mark on artists, and Missed for an album he never got to.
  - Five stars bring an album back on the Five stars lane after the cooldown and start Trails; four stars do not. Stars never set an artist's mark.
  - A favourite artist feeds the Favourite artists lane; a blocked artist's albums are offered nowhere, new releases included. Not for me now means only passing on an album in Discover.
  - Missed takes an album out of what was played: it stays a First play, is left out of Stats and the cooldown, and goes Up next.
  - No data moves (migration 0031, expand only). The old `spin_entry.verdict` stays and is read as 5, 4, 3 or 1 stars, and an unmarked artist's latest verdict other than Neutral as their mark, so artists already Not for me stay blocked. Rating an album that has a verdict pins its artists' marks, then clears the verdict. The lane values `favourite` and `kept_artist` and the rules keys keep their names.

- **Maestro (decided 2026-12-15, built):** Matt renamed the built-in agent from Producer to Maestro, to fit "Your album companion: discover more, play more." Screens, docs, code and the agent's own instructions say Maestro. Stored values keep `producer` (the conversation tables, the role and proposal interface value, the `producer_unavailable` code and the `PRODUCER_*` settings), so no data moves. The API paths moved to `/maestro`; `/producer` answers until 15 January 2027, with the old tool names. No tool name contained the word.

- **Tune holds the rules, and agents propose Tune changes (decided 2026-12-16, built):** Matt found Rules and Tune overlapping, and wanted agents to change his guidance (his "AGENTS.md") and Tune. Tune is now the one place, a dialog on the Session screen with three parts: sliders that steer Generate, limits each lineup must meet (the old Rules, gone from Settings), and the guidance. One Save writes both stored columns (`mix_settings` and `policy` stay; the API and code keep `rules`). Agents, the Maestro in the drawer and in Refine and outside agents over `/api/tools` and `/mcp`, propose a Tune change with `propose_tune`; the owner applies it from a card in the chat and can undo it, which puts back only the parts the owner hasn't changed since. A day's own Tune for an upcoming session covers only the sliders; limits and guidance stay standing.

- **Signed-out page and Request access (decided, built 2026-12-16):** Matt asked for a signed-out page after Accanto's, with real screenshots, a clear call to action and the Request access flow of Koach and Accanto. It keeps the tagline "Your album companion: discover more, play more.", the logo and the landscape print, and shows the Session, Discover and History screens on a phone and on a computer from Storybook's demo data, in the visitor's theme. Request access works as in Koach and Accanto (the same form and answer, the hidden trap field, 100 new emails an hour, the operator lists requests with `python -m palinsesto.access_requests` and lets someone in by allowlisting their email), and a refused sign-in returns to the page with the form. Unlike them, a request never wakes Neon: it waits in a file that the app moves into `access_request` (migration 0033) when the database is awake anyway, at start, at shutdown before a deploy replaces the file, and when the operator lists requests. Admission is unchanged: the allowlist and an operator-provisioned identity.

- **Public profile (decided, built):** Matt approved the [proposal](https://ampcode.com/artifacts/public-profile-proposal-9d26c700-1803-4f15-9de9-f0f8feb9ec4e) on 2026-12-15: Latest session, Five stars (albums given five stars in the last 8 weeks, since Favourite became an artist mark) and Most played, at `/p/matt`, kept out of search engines and off until he turns it on. Covers show as copies Palinsesto saves beside the page, so visitors load nothing from Spotify. The page is a file written while the database is already awake (desk reads and writes, scheduled Sends, start), so visitors and crawlers never wake Neon.

- **Sessions go by their playlist name (decided 2026-12-16, built):** Matt asked that the Session poster, History and every other place a session is named show the name his playlist name template gives it on Spotify, not "Wednesday session". Send records the name in `sent.name`; a sent session keeps that name, and any other takes the template's name for its day. Sessions sent before names were recorded take the current template, since their Spotify names were never kept. No data moves.

- **Days past and upcoming (decided 2026-12-16, built):** after Koach's Today, the Session screen steps through days with arrows and `#/?day=`. Back goes through closed sessions, read only: lineup, name and whether it was sent. Forward goes to days after the open session's, where the owner writes the brief and the day's own Tune sliders (`upcoming_session`, migration 0034, expand only). The session that opens on the day takes them, scheduled Generate included. The open session can hold its own sliders too (`spin_session.tune`); limits and guidance stay the Workspace's. Reopening a past session is not built yet; it waits on Matt's rule.

## Data sources (decided)

Spotify is the Library's source and the place Matt plays from. Matt later approved more sources for discovery (the Maestro redesign notes): MusicBrainz, ListenBrainz, Wikidata and web page fetch. Last.fm is out, and Discogs stays out unless he approves its token.

- **Sources (decided, built).** MusicBrainz gives album and artist IDs and genres, ListenBrainz similar artists, and Wikidata awards and nominations. None has a key, and none can go through OpenRouter, so Palinsesto calls them directly: one request a second each, a User-Agent with a contact, and Retry-After honoured on 429 and 503 (`integrations/pacing.py`). Web search and page fetch go through OpenRouter's Exa engine on the User's own key. Everything a source returns is untrusted data.
- **The genre list grows (decided).** Genre tagging maps MusicBrainz genres into the broad genres where one fits and keeps any other as its own slug (`domains/genres.py`). It only sorts Unsorted albums; the owner's genres stand.
- **Trails (decided, built).** A job, not a Maestro turn, so it costs no model tokens: from the albums with five stars it follows label, player, similar-artist and year trails and proposes Picks with reasons from the owner's own ratings. Proposed Picks from Trails, the Maestro and Monday's Prep share one path (`propose_pick` proposals) and wait under "Proposed" in the Picks lane.
- **Features (decided, built).** A Feature is a title on two or three adjacent entries, not a new table, so it stays in History after the session closes. Trails' label trail proposes one; the Maestro can on request (`propose_feature`). The owner applies it, which puts its albums in the lineup together.
- **MusicBrainz IDs are service links** on albums (release groups) and artists, so sessions still never store a service ID.
- **Discover clips (decided, built 2026-12-15).** A Discover card plays a short clip in Spotify's own embed player, shown as Spotify delivers it (Widget Terms: non-commercial, unaltered). The album's Spotify ID comes from the MusicBrainz links Discover already reads for its releases, so a clip costs no Spotify Web API request and no database read. Only albums MusicBrainz links to Spotify show (Matt, 2026-12-16: "only show options that have a player"), with no Spotify search fallback: about half of real leads had no link. An unlinked album is kept unseen so no later batch asks MusicBrainz about it again, and a batch short of 12 goes back to ListenBrainz for new neighbours, at most three passes and only while each pass finds new artists, with no extra model request. Spotify's preview URLs are gone for development-mode apps (2024-11-27). iTunes previews need an Apple store badge and "courtesy of iTunes" beside them and may only promote a purchase; Deezer allows sound only through its own widget for approved apps. On a phone the player plays 30-second previews; in a desktop browser signed in to Spotify Premium it plays whole tracks.

- **Bring your own app.** Each Workspace owner registers their own Spotify developer app. In Settings they enter its client ID and secret, then click "Connect Spotify", which runs the authorization code flow with PKCE.
- **Secrets.** The client secret and refresh token are encrypted together with Fernet (`CONNECTION_SECRET_KEY`) on the Workspace's Spotify service connection, as Accanto PR #39 does for YNAB. They are never returned to the browser or logged.
- **What Spotify provides:**
  - Library sync, a background job with no cap per sync: every saved album, and every album with 2 or more distinct tracks across the playlists the owner made (scopes `user-library-read` and `playlist-read-private`). Other people's playlists and Palinsesto's own are skipped. Listening signals are no longer read.
  - The playlist: Send writes the session's description and uploads the clock as its cover (scope `ugc-image-upload`).
  - Album search, capped at 10 results in development mode.
  - The playlist export (`POST /me/playlists`, then `/playlists/{id}/items`).
- **Development-mode limits.** The app's owner needs Premium; at most 5 users can be on the app's allowlist; batch album and artist reads are gone, and album objects have no label. Spotify supplies no album genres, so imported albums start Unsorted until genre tagging or the owner sorts them.
- **Setup guide.** Settings has a step-by-step guide: Premium, create the app with "Web API", the exact redirect URI with a copy button (HTTPS, or `http://127.0.0.1` with a port; never localhost), User Management, then the credentials and Connect. It also explains each error people hit, with its fix: INVALID_CLIENT, a redirect mismatch, a 403 for an account missing from the allowlist, lapsed Premium, a revoked or expired token, and cancelled consent.
- **Tests** use `tests/fakes/spotify_server.py`, a fake accounts service and Web API that reproduces each of those errors.
- **Later:** Spotify's extended streaming history export (a JSON upload) can back-fill old listening.

## Delivery order

1. Done. Scaffold with Copier. Move the prototype's domain (candidate engine, policy) and UI into the template structure. Set up Storybook stories for the clock, the program log, the inputs lanes, the meter bridge, the log book and the album record with its outputs.
2. Done. Backend: User, Workspace, Auth0 sign-in and sessions (follow Accanto's `services/access.py` and `oidc.py`). Then the catalog, weeks, log entries, verdicts and policy API, with the candidate engine as a pure domain module.
3. Integrations: the Spotify connection (signals, search, discographies and playlist export) with a fake server for tests. Done in the first pass, ahead of order, once the data source was decided.
4. Deploy as an Amp Box with Neon and Auth0, following `docs/technical/box-operations.md` in Accanto.
5. Done. The Maestro, MCP and the tools API with keys, and the Picks lane.
