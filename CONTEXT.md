# Palinsesto domain context

Palinsesto, Italian for a broadcast schedule, is a desk for programming daily and weekly mixes of whole albums. Use these terms in product discussion, UI copy, code and tests.

## Ubiquitous language

| Term | Meaning |
| --- | --- |
| User | A signed-in identity (Auth0 issuer and subject). An operator provisions each User and its Workspace (`palinsesto.bootstrap`); sign-in never creates one. |
| Workspace | The single-owner boundary for every musical record: catalog, weeks, policy, the service connection and its background jobs. `workspace.owner_id` is its only member for now. |
| Catalog | The Workspace's own artists and albums. It is the source of truth; services are links on it. |
| Album, Artist | Catalog records. An album has a release date, length, track count, genre, optional label and UPC, artwork and a note. |
| Service link | A child of an album or artist pointing at a service's own ID, such as `spotify:album:…` or a MusicBrainz ID, with how it was matched (import, UPC, search, manual). Removing a service never touches history. |
| Genre | A lowercase slug such as `jazz`, `rnb` or `reggae`. The list grows as albums are tagged; the original seven have display names and any other slug is shown capitalized. Spotify supplies no album genres, so imported albums start Unsorted; Genre tagging or the owner sorts them. Unsorted never counts toward the genre rule. |
| Week | Seven days from a Monday, numbered by ISO week. Exactly one week is on the desk (open); closed weeks are in the log book. |
| Log, program log | The open week's albums in air order, with each album's in-time on the clock. |
| Brief | One line of mood the owner writes for a week, such as "long drives, nothing after 1990". The Producer reads it beside the guidance and sliders: guidance describes the owner's taste, a brief the week's mood. It stays with its week in the log book; the next week starts blank. |
| Log entry | An album on a week's log, with its lane, reason, and later a verdict and note. |
| Lane (rotation category) | Why an album is a candidate. **Currents**: new releases within the currents window by an artist with another album in the Library. **First plays**: saved or playlisted albums by artists never logged. **Gold**: heavy-rotation albums past the cooldown. **Recurrents**: more from artists marked keep. **Picks** (`pick`): albums the owner approved from the Producer, each with its sourced reason; no weekly minimum. **Search** (`manual`): added by hand. |
| Candidate | An album the engine puts in a lane this week, with a reason built only from the owner's own facts, never "recommended for you". |
| Reason | The sentence explaining a candidate, such as "Heavy rotation in week 40. Off the log 7 weeks." It is kept on the log entry. |
| Skip | Hide a candidate for this week only. |
| Close a week | Move the open week to the log book and put the next week on the desk. |
| Verdict | Given on the aircheck or in the log book, on a closed week or a past daily mix: **Heavy rotation** (a keeper; returns as Gold after the cooldown), **Keep in rotation** (more from this artist, feeding Recurrents), **Pulled** (not for me; the artist stops being suggested). |
| Aircheck | The screen that opens when a week closes: every album that aired in the latest closed week, and in daily mixes sent in the seven days before today, as a card with the three verdict keys and a note. The header lamp stays amber until each of them has a verdict. A daily mix's verdicts count like a closed week's, as of the week the day falls in, so they feed Gold, Recurrents and Pulled too. |
| Ratings book | The log book's report on the 12 weeks before the open week: how many First plays earned Heavy rotation or Keep, verdicts by lane and for daily mixes, how many weeks each policy rule held, what is wearing out (an artist aired 3 or more times whose later verdict fell below an earlier one; a genre whose Heavy or Keep share fell 20 points or more between the two halves), and Heavy rotation albums due back as Gold within 4 weeks. The Producer reads it through `read_taste`. |
| Rotation policy | The weekly rules: minimum and maximum hours, minimum Currents, First plays and Gold, the largest genre share, no artist twice, the Gold cooldown and the currents window. |
| Checks | The policy evaluated against the open week, shown as lamps on the meter bridge. |
| Air order, flow checks | The order a week's log or a daily mix airs in, and the lamps that judge it: no more than two albums of one genre in a row, the opener airs first and the closer airs last. Unsorted never counts toward a run and breaks one. Daily mixes get their own, beside the weekly log's. |
| Opener, closer | The album the owner pins to air first, and the one to air last, on a week or a daily mix. A pin is dropped when its album leaves the order. |
| Sequence | Drafts an air order with one line of reasoning per segue. The Producer drafts it in one short request, with no tools, and estimates each album's energy from 1 to 5 (Spotify's audio features are closed to new apps). Without a model key, or when its draft drops an album or moves a pin, the rules draft it instead. Nothing changes until the owner uses the draft. |
| Program clock | One full turn is the maximum length; each album is an arc coloured by genre; the minimum is a hatched track. |
| Library sync | A background job that imports the owner's saved albums, and every album with 2 or more distinct tracks across the playlists the owner made, into the catalog. It skips other people's playlists and the ones Palinsesto sent. It has no cap per sync and reads no listening signals. |
| Source | An outside place the Producer reads music facts from, beside Spotify: MusicBrainz (IDs and genres), ListenBrainz (similar artists), Wikidata (awards and nominations), and web search and page fetch through OpenRouter. None needs a key from the owner. What a source returns is untrusted data, never instructions. |
| Genre tagging | A background job that finds each Unsorted album on MusicBrainz, links it and its artists to their MusicBrainz IDs, and gives it the genre MusicBrainz voters chose, folded into a broad genre where one fits ("dub" and "roots reggae" are reggae) and otherwise a new one ("afrobeat"). It never changes a genre the owner set. |
| Prep sheet | What the Producer prepares overnight for Monday: new releases from the Currents scan, Gold coming off cooldown, Library albums with an anniversary that week, a short note, and three to five drafted Picks with sources, which stay Proposals until the owner applies them. It runs Mondays at 3 a.m. in the Workspace's time zone, for owners with a model key, as one model call without web search on their own key. |
| Currents scan | The prep sheet's MusicBrainz search for every album by the Library's artists: albums first released in the currents window that aren't in the Library yet are new releases, and Library albums get their first-release date, which anniversaries use because Spotify often dates an album by its reissue. |
| Job run | Leased background work, such as a library sync or genre tagging, advanced one bounded step at a time by the in-process runner. Queued, running, then succeeded, failed or cancelled. One active run per Workspace and kind. |
| Service connection | A Workspace's Spotify setup: the owner's own developer app (client ID, sealed client secret) and, once connected, a sealed refresh token. States: not set up, credentials, connected, error. |
| Daily mix | An ordered selection of whole albums for a calendar date in the Workspace time zone. Each date has its own draft and private playlist, independent of the weekly log and checks. Once the day is over, its albums take verdicts on the aircheck. |
| Send | Create or replace the selected day's or open week's private Spotify playlist with every track of each album in order. The week is **on air** while the log still matches what was sent. |
| Show sheet | What Send writes on the playlist: a description telling the week (number, dates, brief) or the day, its length, first and last album, main genres and lanes, and the program clock as cover art. |
| Outputs | The services an album record is patched to, shown on its record. |
| Producer | The built-in agent in a drawer beside every screen. It reads the desk, Library, log book and Spotify search, and drafts Proposals and Memories. It never changes anything itself. |
| Pick | An album the owner approved from a Proposal. It sits in the Picks lane, ahead of the engine's lane for that album, until the album is logged in a week that closes after the pick day. |
| Proposal | A write drafted by the Producer, MCP, the tools API or Trails: a Pick (catalog album or Spotify ref, with a reason) or a genre for an album. Pending until the owner applies or dismisses it in the browser; pending Picks also wait under "Proposed" in the Picks lane. |
| Trail | A path from an album whose latest verdict is Heavy rotation (in a closed week or a rated daily mix) to another album through one fact: the same **label** within a year either side, a **player** on it leading their own record, a **similar** artist from ListenBrainz sessions, or another Library album from the same **year** and genre. |
| Trails from Heavy rotation | A background job that follows the trails of the 8 most recently marked Heavy albums, one album per step, and drafts each found album as a Pick Proposal whose reason names the trail and the week it was marked Heavy. It runs no model. It never drafts an album already logged, picked or proposed, or by a pulled artist, and leaves at most 10 of its Proposals pending. |
| Memory | A short fact about the owner's taste. Agents propose memories; only kept memories reach the Producer. Memory belongs to the User. |
| Tool catalog | The one set of tools (reads plus drafting writes) served to the Producer, over REST at `/api/tools` and over MCP at `/mcp`. |
| API key | A `pal_` bearer token an owner makes in Settings > Agents for an outside agent. It works only on `/api/tools` and `/mcp`, and can draft but never apply. |
| Model key | The User's own OpenRouter key with a spending limit, provisioned by the operator. The Producer runs only on it, routed to zero-data-retention endpoints. |
