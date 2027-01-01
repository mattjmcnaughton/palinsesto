# Palinsesto domain context

Palinsesto plans sessions of whole albums and sends each to Spotify as a playlist. The name is Italian for a broadcast schedule; it is the only radio word left. Use these terms, and only these, in product discussion, screens, code, tests, docs and the Maestro's tools. The last column lists words that meant the same thing before and are now retired.

## Ubiquitous language

### Accounts

| Term | Meaning | Avoid |
| --- | --- | --- |
| User | A signed-in identity (Auth0 issuer and subject). An operator provisions each User and its Workspace (`palinsesto.bootstrap`); sign-in never creates one. | |
| Workspace | The single-owner boundary for everything musical: the Library, sessions, Tune, the service connection and its background jobs. `workspace.owner_id` is its only member for now. | |
| Owner | The User a Workspace belongs to. Only the owner changes anything; agents propose. | listener, programmer |
| Access request | An email a signed-out visitor left with **Request access** on the signed-out page, to ask for a place. Stored once per address, it is not a User, belongs to no Workspace and lets no one in: the operator allowlists the email and provisions the identity. It waits in a file until the database is awake, so visitors never wake it. | waitlist, invite (for the request) |

### Library

| Term | Meaning | Avoid |
| --- | --- | --- |
| Library | The Workspace's own artists and albums. It is the source of truth; services are links on it. | catalog, crate, record crate |
| Album, Artist | What the Library holds. An album has a release date, length, track count, genre, optional label and UPC, a cover and a note. Its screen is the album page. The Library holds each album once: another edition of it (deluxe, remastered, clean or explicit), another Spotify ID for it, its UPC or its MusicBrainz release group is the same album, and every import finds it instead of adding a copy. A live album or another volume is another album. | record, sleeve, album record |
| Service link | A child of an album or artist pointing at a service's own ID, such as `spotify:album:…` or a MusicBrainz ID, with how it was matched (import, UPC, search, manual). An album is **linked** to a service or not, and the owner can **unlink** it. Removing a service never touches history. | output, patched, unpatch |
| Genre | A lowercase slug such as `jazz`, `rnb` or `reggae`. The list grows as albums are tagged; the original seven have display names and any other slug is shown capitalized. Spotify supplies no album genres, so imported albums start Unsorted; Genre tagging or the owner sorts them. Unsorted never counts toward the genre rule. | |
| Kick out | Take one album out for 2 weeks, 1, 3 or 6 months, or for good, from the Session's Library panel or the album page. A kicked album stays in the Library, so a library sync finds it, by its link or as another edition or Spotify ID of it, and never brings it back. Until it returns on its own or the owner brings it back (Library, Kicked out), no lane, Pick, Generate, Trail, Prep, Discover card or agent offers it, and kicking it dismisses proposals that name it. It never touches the artist; Block does that. An album already in a lineup stays there. | pull |

### Session

| Term | Meaning | Avoid |
| --- | --- | --- |
| Session | One lineup of whole albums for one day, sent as one private playlist. Exactly one session is **open**; the owner decides how often a new one starts, by hand or with the New session schedule. A session is open, then **finalized**, then **sent**, then **closed**; a session closed after it was sent is in History. One closed unsent, by hand or by the New session schedule opening the next, never played: it is in no History and holds nothing back. The Session screen's arrows step back through every closed session, which opens as it played, marked Sent or Not sent, and changes only in History, and forward to **upcoming** days. Weeks and daily mixes from before sessions were copied into sessions; a copied week keeps its name, such as "Week 50", for its playlist description. Screens, History, the public profile and the agent tools call a session by its playlist name. In code it is `SpinSession`, because "session" there means the browser sign-in or the database handle. | spin session (on screen), week, weekly log, program log, daily mix, mix, on the desk |
| Lineup | The open session's albums in order, each with its lane and reason. The owner reorders it by dragging a row, or with its arrows. A lineup is in Palinsesto; a playlist is what Send makes on Spotify. | log, queue, mix |
| Entry | An album in a session's lineup, with its lane, reason, and later its stars or Missed and a note. | log entry |
| Played | An album has been played once it was in a session that closed after it was sent to Spotify, unless the owner marked it Missed there. A session counts as played on the same terms; one copied from before Send, or rated before this rule, counts once it has a rating. Nothing measures listening. | aired, logged, on the log |
| Generate, Refine, Finalize, Send | The four steps of a session, in order. | auto-fill, burn, mixtape |
| Tune | The owner's standing setup for every session, in one dialog on the Session screen, in three parts. The **sliders** (discovery, release date, genre variety, album length, track length, target length) steer what Generate and the Maestro pick. The **limits** are what each lineup must meet. The **guidance** is the owner's standing instructions to every agent, Markdown they can download as AGENTS.md. An agent changes Tune only by proposing a Tune change; the owner applies it in the chat and can undo it. A day can have its own sliders, set on an upcoming day or on the open session; its limits and guidance stay the standing ones. | mix settings, mix controls, faders, Rules (on screen) |
| Generate | Fill the open session's lineup from Tune within its limits, keeping albums already in it and skipping albums in a session played or open in the 6 days before (unless marked Must include or Keep all week), kicked out or by a blocked artist. When the owner wrote guidance or a brief and has a model key, the Maestro plans the lineup in play order to follow them, such as the album that starts the day, and pins that album there; a genre or style the Library lacks comes in as real albums it names, each confirmed on MusicBrainz, which adds it to the Library and the lineup; its Spotify link follows when Spotify answers, by the next library sync or Send at the latest. Otherwise no model call. | auto-fill, surprise me |
| Refine | A conversation with the Maestro about the open session's lineup, beside it in place of the Library panel. The owner says what to change, such as "less jazz, more energy after lunch", or asks why an album is there (each row's Why?); the Maestro answers in a few sentences, revising the lineup when asked and listing each album added, removed or moved with why. It talks in album names and keeps to Tune unless the owner asks otherwise. For a style the Library lacks it names real albums, which are confirmed on MusicBrainz and added to the Library and the revision, linked to Spotify later, as for Generate. The conversation is kept with its session. The revision also shows in the lineup: each album it adds in its place, marked **proposed**, each it takes out as proposed out, and each it moves as moving up or down. Nothing changes until the owner applies it, whole or one album at a time, from the lineup or the conversation; both show the same revision, and Undo puts it back. It needs a model key. | |
| Finalize | Lock the lineup for sending. **Reopen** unlocks it to refine again. A finalized lineup refuses edits (409 `finalized`). | burn |
| Send | Finalize the open session if it isn't yet, and create or replace its private Spotify playlist with every track of each album in order. The session is **sent** while its lineup still matches what was sent; after a change, **Send again** replaces the playlist. A Send that fails partway leaves the session unsent, and the next Send fills the same playlist. | on air, update the playlist |
| Playlist | What Send creates on Spotify: its name, a description telling the session (its name or day, and its brief), its length, first and last album, main genres and lanes, and the clock as its cover. Nothing inside Palinsesto is a playlist. | show sheet, week story, day story |
| Playlist name | What Send calls a playlist, from the owner's one template: free text with date tokens such as `YYYY-MM-DD-mix`, dated by the session's day. Sending again renames it. Send records the name it gave; a session is called by that name once sent, and by the name Send would give it before (or when it was sent before names were recorded). Library sync skips Palinsesto's own playlists by their recorded IDs, and any playlist whose name fits a template. | |
| Start next session | Close the open session, into History once it was sent, and open the next one, dated by the next day of the New session schedule (today without one). | |
| Brief | One line of mood the owner writes for a session, such as "long drives, nothing after 1990". Generate, Sequence and the Maestro read it beside Tune: the guidance describes the owner's taste, a brief the session's mood. It stays with its session; the next session starts blank unless one was written ahead for its day. | |
| Upcoming | A day after the open session's, up to 60 days ahead, on which the owner writes a brief and the day's own sliders before its session exists. The session that opens on that day, by hand or by the New session schedule, starts with them. | queued session, future session |
| Limits | The part of Tune each lineup is checked against: minimum and maximum hours, minimum New releases, First plays and five-star albums, the largest genre share, no artist twice, the five-star cooldown and the new release window. | rotation policy, policy |
| Checks | The limits evaluated against the open session's lineup, each met or not, shown under it. | meter bridge, lamps |
| Order | The order a lineup plays in. The **order checks** judge it: no more than two albums of one genre in a row. Unsorted never counts toward a run and breaks one. | air order, flow, flow checks |
| Pin | Marks an album on its lineup row to stay in the lineup and in its place: Generate, Sequence and Refine work around it, and the move arrows still move it. Any album can be pinned. Telling the Maestro what plays first or last moves that album there and pins it. A pin is dropped when its album leaves the lineup. | opener, closer (as pins) |
| Sequence | Drafts an order with one line of reasoning per step. The Maestro drafts it in one short request, placing albums where the guidance and brief ask, and estimates each album's energy from 1 to 5. Without a model key, or when its draft drops an album or moves a pin, the rules draft it instead. A Feature moves as one unit with its albums in order. Nothing changes until the owner uses the draft. | |
| Clock | One full turn is the maximum length; each album is an arc coloured by genre; the minimum is a hatched track. It is the playlist's cover. | program clock |

### Lanes and ratings

| Term | Meaning | Avoid |
| --- | --- | --- |
| Lane | Why an album is a candidate. **New releases** (`new_release`): released within the new release window by an artist with another album in the Library. **First plays** (`first_play`): albums by artists never played. **Five stars** (`favourite`): albums whose latest rating is five stars, past the cooldown. **Favourite artists** (`kept_artist`): unplayed albums by a favourite artist. **Picks** (`pick`): albums the owner approved from a Proposal, each with its sourced reason; no minimum. **Manual** (`manual`): added by hand. | rotation category, Currents, Gold, Recurrents, Search |
| Candidate | An album the engine puts in a lane for the open session, with a reason built only from the owner's own facts, never "recommended for you". | |
| Reason | The sentence explaining a candidate, such as "Five stars on Mon 19 Oct. Last played 7 weeks ago." It is kept on the entry. | |
| Stars | What the owner thought of a played album, 1 to 5, given in History on a closed session. Five stars brings the album back on the Five stars lane after the cooldown and starts Trails; fewer feed no lane. Stars never touch the artist. | verdict, Heavy rotation, Keep in rotation, Pulled |
| Missed | The owner didn't get to an album in a closed session. It doesn't count as played: it stays a First play and is left out of Stats. Like every suggested album, it stays out of Generate for six days. | |
| Play again soon | The owner's ask, on an album in History or on its album page, that it come back soon. Once its six days are out, Generate is likely to pick it, never forced, and a five-star album returns on the Five stars lane before the cooldown. It lasts until a session it is in closes after a Send, and the owner can clear it. | |
| Must include | The owner's ask that an album go in the next lineup Generate builds, set where Play again soon is; setting one replaces the others. It goes Up next ahead of the rest and comes in even within its six days, past the hours or beside another album by its artist, and the Maestro keeps it when it plans the lineup. It needs no Spotify link yet: Send links it first. It lasts one inclusion: closing the session it is in after a Send clears it, as does the owner, or Remove from Up next on Discover. A kicked album or one by a blocked artist stays out. | |
| Keep all week | Must include for every lineup Generate builds in the 7 days from the day the owner sets it, the New session schedule's included, set where Play again soon is. It comes back each session, the day after it played too, then ends by itself; closing a session doesn't clear it, and the owner can. | |
| Find | Look up an album the Library lacks by title and artist from the Library screen, and add it, as it is or marked Must include or Keep all week. MusicBrainz confirms it first; only when MusicBrainz lacks it does a Spotify search find it. An album the Library already holds is found again, never added twice. The Maestro does the same with `propose_include`, added when the owner applies it. | |
| Favourite, Blocked | The owner's mark on an artist, set or cleared by hand beside the artist's name in History and on the album page. A **favourite** artist feeds the Favourite artists lane. A **blocked** artist has no album offered by any lane, Generate, Pick, Trail, Prep, Up next or Discover batch, new releases included. Stars never set a mark. An artist never marked keeps what their latest verdict from before stars said: Keep the artist reads as Favourite, Not for me as Blocked. | Keep the artist, Not for me (for an artist) |
| Skip | Hide a candidate for the open session only. | |
| Remove | Take an album out of the open session's lineup. | |

### History

| Term | Meaning | Avoid |
| --- | --- | --- |
| History | The screen of played sessions, closed after a Send, with their stars and notes. It has three parts: To rate, Past sessions and Stats. Its header link counts the albums still to rate. | log book, aircheck, ratings book |
| To rate | Every album in the sessions played in the seven days before today, and always the latest played one, each with five stars, Missed and a note, and the artist's Favourite and Block keys, grouped by session. A session stays there until the owner leaves the screen, so rating its last album doesn't move it. | aircheck |
| Past sessions | Every other played session, newest first, each opening to its albums with their stars and notes. | log book |
| Stats | The report on the 12 weeks before the open session, Missed albums aside: how many rated First plays got four or five stars, stars by lane, how many played sessions met each limit, what is wearing out (an artist played 3 or more times whose latest stars fell below earlier ones; a genre whose share of four and five stars fell 20 points or more between the two halves), and five-star albums due back within 4 weeks. Beside it, **Artists** lists the favourite and blocked artists. The Maestro reads Stats through `read_taste`. | ratings book, standing |
| Public profile | A page anyone can open at `/p/<address>`, off until the owner turns it on in Settings. It shows only the sections the owner picks: **Latest session** (the last sent session's albums, day, length and clock), **Five stars** (albums given five stars in the last 8 weeks) and **Most played** (genres and artists by albums played over 4 weeks, 12 weeks or all time, Missed aside), with album covers. Notes, briefs, reasons, lanes, other stars, marks, kicked albums, the open session, Proposals and service links never appear on it. It is a copy written while Palinsesto is already busy, so visitors never wake the database. | public page, share page |

### Maestro

| Term | Meaning | Avoid |
| --- | --- | --- |
| Maestro | The built-in agent beside every screen, the owner's album companion. It reads the session, the Library, History, MusicBrainz and Spotify search, and writes Proposals and Memories. It never changes anything itself. | Producer |
| Proposal | A change written by the Maestro, an outside agent or Trails: a Pick (a Library album or a Spotify ref, with a reason), a Feature, a genre for an album, Must include or Keep all week for an album (found first when the Library lacks it), or a Tune change (sliders, limits or guidance). It is **proposed** until the owner applies or dismisses it in the browser, and an applied Tune change can be undone; proposed Picks also wait under "Proposed" in the Picks lane. | drafted Pick, waiting for you, pending (on screen) |
| Pick | An album the owner approved from a Proposal. It sits in the Picks lane, ahead of the engine's lane for that album, until the album is played in a session on or after the pick day. | |
| Feature | A named block of two or three albums in a lineup that play together, with a theme: a label, a year, a city, a record producer. Its albums carry the same title and stay next to each other whenever the lineup is reordered or sequenced; taking it down to one album ends the Feature. It arrives as a Proposal and joins the lineup when the owner applies it. | |
| Trail | A path from an album whose latest rating is five stars to another album through one fact: the same **label** within a year either side, a **player** on it leading their own album, a **similar** artist from ListenBrainz, or another Library album from the same **year** and genre. | |
| Trails | The background job the owner starts with "Follow trails from five-star albums". It follows the trails of the 8 most recently rated five-star albums and proposes a Feature from the label trail and each other found album as a Pick, each with a reason naming the trail and the day it was rated. It runs no model, never proposes an album already played, picked or proposed, or by a blocked artist, and leaves at most 10 of its Proposals waiting. | Trails from Heavy rotation, Trails from Favourites |
| Prep | What the Maestro prepares overnight for Monday: albums by Library artists that are not in the Library yet, five-star albums coming back, Library albums with an anniversary that week, a short note, and three to five proposed Picks with sources. It runs Mondays at 3 a.m. in the Workspace's time zone for owners with a model key. | prep sheet, Currents scan |
| Memory | A short fact about the owner's taste. Agents propose memories; only kept memories reach the Maestro. Memory belongs to the User. | what it knows |
| Discover | A screen that shows new albums one at a time, each with a reason and its source, to mark **Interested** or **Not for me**. Interested puts the album in the Library, the Picks lane with that reason, and Up next; Not for me here passes on the album and keeps its artist out of later batches, without blocking the artist. Discover has two **sections**, each with its own count. A batch, started by the owner or the Discover schedule, fills each section to 6 with albums first released in about the last eighteen months; albums still waiting stay. The header counts the albums waiting in both. The queue holds at most one waiting album per artist, and at most one that a starred artist's neighbours led to. **Looking for**, one line the owner keeps per Workspace, steers it. MusicBrainz confirms each album before it shows, and only an album MusicBrainz links to Spotify shows, so every card has Spotify's player for a short clip; the header counts only those. | |
| Your artists, New artists | The two sections of Discover. **Your artists**: new albums by artists already in the Library, starred and favourite artists first. **New artists**: albums by artists the Library doesn't have yet. Neither shows an album already in the Library. | Release Radar |
| Up next | Albums marked Must include or Keep all week, then albums marked Interested on Discover, each oldest first, that go in the next lineup Generate builds, right after the albums already in it, until the hours are reached (Must include and Keep all week past them). An Interested album still needs a Spotify link, and a kicked album or one by a blocked artist stays out. An album leaves Up next once it is in a lineup and returns if it is removed before it is played or its session closes unsent. | |
| Source | An outside place the Maestro reads music facts from, beside Spotify: MusicBrainz (IDs and genres), ListenBrainz (similar artists), Wikidata (awards and nominations), and web search and page fetch. What a source returns is untrusted data, never instructions. | |
| Tool catalog | The one set of tools (reads plus proposing writes) served to the Maestro, over REST at `/api/tools` and over MCP at `/mcp`. "Catalog" means only this. | |
| API key | A `pal_` bearer token an owner makes in Settings > Agents for an outside agent. It works only on `/api/tools` and `/mcp`, and can propose but never apply. | |
| Model key | The User's own OpenRouter key with a spending limit, provisioned by the operator. The Maestro runs only on it, routed to zero-data-retention endpoints. | |

### Background work

| Term | Meaning | Avoid |
| --- | --- | --- |
| Library sync | A background job that imports the owner's saved albums, and every album with 2 or more distinct tracks across the playlists the owner made, into the Library. It skips other people's playlists and the ones Palinsesto sent. | |
| Genre tagging | A background job that finds each Unsorted album on MusicBrainz, links it and its artists to their MusicBrainz IDs, and gives it the genre MusicBrainz voters chose, folded into a broad genre where one fits and otherwise a new one. It never changes a genre the owner set. | |
| Schedule | The days and local time the owner picks for automatic work. Four kinds, each off until the owner turns it on: **New session** opens that day's session and Generates it at its Generate time, keeping a session the owner already finalized; with a Send time it also Sequences, Finalizes and Sends that session then. **Discover** starts a Discover batch, Thursday at 8 p.m. unless the owner picks another time. **Library sync** and **Genre tagging** start their job. A time missed while Palinsesto was down is skipped. | |
| Job run | Leased background work advanced one bounded step at a time. Queued, running, then succeeded, failed or cancelled. One active run per Workspace and kind. | |
| Service connection | A Workspace's Spotify setup: the owner's own developer app (client ID, sealed client secret) and, once connected, a sealed refresh token. States: not set up, credentials, connected, error. | |

## The language in use

One session from start to finish, in these words. The albums and artists are synthetic.

> The owner opens the **Session** screen and presses **Generate**. The **lineup** fills from **Tune** within its **limits**: *Harbour Lights* comes in on the **New releases** lane and *Paper Harbour* on **Five stars**, with the **reason** "Five stars on Mon 19 Oct. Last played 7 weeks ago." The **checks** under the lineup show one rule not met, so the owner adds an album from the **Library** panel and **kicks out** another for a month. In **Refine** the owner asks the **Maestro** for less jazz and uses the revised lineup, then presses **Sequence** to draft the **order**, **pins** the album that opens the day, **Finalizes** and **Sends**. Spotify now holds a private **playlist**, and the session is **sent**.
>
> **Start next session** closes it. Its albums are now **played** and wait under **To rate** in **History**. The owner gives *Harbour Lights* **five stars**, marks one album **Missed** and **blocks** another album's artist. **Stats** counts the stars and leaves the missed album out; after the cooldown *Harbour Lights* returns on the Five stars lane, and no lane offers the blocked artist again. The owner then follows **Trails** from five-star albums, which leaves a **proposed** **Pick** under the Picks lane to apply or dismiss.

The same word names a thing in every layer. Where a layer differs, this is why:

| Term | On screen | API | Code | Agent tool |
| --- | --- | --- | --- | --- |
| Session | Its playlist name, such as "2026-12-16-weekly"; the Session screen | `spin_sessions`, `/spin-session/…` | `SpinSession`, `features/session/` | `read_session` |
| Lineup | Lineup | `PUT /spin-session/lineup`, `entries` | `entries` on a `SpinSession` | `lineup` in `read_session` |
| Library | Library | `albums`, `artists`, `in_library` | `models/library.py`, `features/library/` | `search_library` |
| Limits | Tune, Limits | `rules` in the desk and in `PUT /tune`, `PUT /rules`, `checks` | `Rules` in `domains/candidates.py` | limits in `read_taste`'s `tune`; `propose_tune` |
| Order | Order | `order_checks`, `POST /sequence` | `domains/order.py`, `Order.tsx` | |
| Tune | Tune | `tune` and `rules`, `PUT /tune` | `Tune.tsx`, `tune_of`, `standing_tune` | `tune` and `guidance` in `read_taste`; `propose_tune` |
| History | History: To rate, Past sessions, Stats | `spin_sessions` with `played`, `stats` | `features/history/`, `domains/stats.py` | `read_history`, `history` and `stats` in `read_taste` |
| Stars, Missed | 1 to 5 stars, Missed | `stars`, `missed` on an entry | `FIVE_STARS`, `Entry.stars` | `stars`, `missed` in `read_history`; `five_star_albums` in `read_taste` |
| Play again soon, Must include, Keep all week | Play again soon, Must include, Keep all week | `again` (`soon`, `must`, `week`) on an album, `PUT /albums/{id}/again` | `Album.again`, `AgainKeys` | `again` (`play_again_soon`, `must_include`, `keep_all_week`) on an album; `asked_back` in `read_session`; `propose_include` |
| Find | Find album | `POST /albums/find`, `POST /albums` | `services/finder.py`, `FindAlbum.tsx` | `propose_include` with a title and artist |
| Favourite, Blocked | Heart and block keys by an artist | `mark` on an artist, `PUT /artists/{id}/mark` | `MARKS`, `Desk.marks` | `favourite_artists`, `blocked_artists` in `read_taste` |

The limits are `rules` in the API and the code, which named them before they joined Tune; no screen says Rules.

"Session" is `spin_session` in the API and the code because a bare "session" there is the browser sign-in or the database handle.

## Stored names that differ

These names are in the database and stay, so no data moves. Code translates them at one place each; they never reach a screen, the API or an agent.

| Stored | Means |
| --- | --- |
| Table `spin_session`, paths `/spin-session…` | Session |
| Column `workspace.policy`, with keys `min_currents`, `min_gold`, `gold_cooldown_weeks`, `current_window_days` | Limits (`min_new_releases`, `min_favourites`, `favourite_cooldown_weeks`, `new_release_window_days`) |
| Column `workspace.mix_settings` | Tune |
| Table `prep_sheet`, job kind `prep_sheet` | Prep |
| Schedule kind `daily_mix`, job kind `scheduled_mix` | New session schedule |
| Discovery state `passed` | Not for me on Discover |
| Discovery section `your_artists`, `new_artists` | Your artists, New artists |
| Proposal state `pending` | Proposed |
| Lane values `favourite`, `kept_artist` | Five stars, Favourite artists |
| Columns `spin_session.opener_album_id`, `closer_album_id` | Pins from before row pins (`spin_entry.pinned`), read as pinned until the session's next lineup write clears them |
| Rules keys `min_favourites`, `favourite_cooldown_weeks` | Minimum five-star albums, five-star cooldown; agents name them `min_five_star_albums` and `five_star_cooldown_weeks` |
| Tables `producer_conversation`, `producer_message`; role and proposal interface value `producer` (also in the API); error code `producer_unavailable`; settings `PRODUCER_MODEL`, `PRODUCER_WEB_TOOLS`, `PRODUCER_DAILY_MESSAGES`, `PRODUCER_REPLY_TIMEOUT` | Maestro |
| Column `spin_entry.verdict` (`favourite`, `keep`, `neutral`, `not_for_me`) | A rating from before stars, read as 5, 4, 3 or 1 stars and as the artist's mark; cleared when the album is rated again |

The tools `read_desk` and `read_log_book` are now `read_session` and `read_history`; the old names answer until 15 January 2027. The Maestro's API paths under `/maestro` also answer under `/producer`, its name before, until the same day.

## Retired words

Do not use these on a screen, in a doc or in new code: Producer (for the agent), program log, weekly log, log book, logged, daily mix, mix (for a lineup), desk (on a screen), aircheck, ratings book, standing, meter bridge, lamp (for a check), air order, on air, aired, show sheet, prep sheet, record, crate, sleeve, inputs, outputs, patched, catalog (for the Library), rotation, category, Currents, Gold, Recurrents, Heavy rotation, Pulled, verdict, Keep the artist, Kept artists, Neutral, Favourites (for the lane), auto-fill, mixtape, burn, opener and closer (as pins).

In code, `desk` remains the name of the one response that carries a Workspace's whole state to the browser (`GET /desk`, `lib/desk.ts`). It is not a product word.
