# Connecting outside agents

An outside agent reads your open session, Library and history, and drafts Proposals and Memories through the same tool catalog the Producer uses. It can't apply anything; drafts wait in the Producer for you.

1. In Settings > Agents, make a key and copy it. It's shown once.
2. Point the agent at `<origin>/mcp` with `Authorization: Bearer pal_…`.

Claude Code:

```sh
claude mcp add --transport http palinsesto https://palinsesto.mattjmcnaughton.com/mcp --header "Authorization: Bearer $PALINSESTO_KEY"
```

Amp, Codex and other clients take the same URL and header in their MCP settings. Without MCP, `GET /api/tools` lists the tools and `POST /api/tools/{name}` runs one.

Beside Spotify, the catalog reads MusicBrainz (`musicbrainz_album`, `albums_for_genre`), ListenBrainz (`similar_artists`) and Wikidata (`awards`), and `match_albums` matches a list of albums to the Library or Spotify. Each source answers about once a second, so ask only what you need. An outside agent fetches web pages itself; Palinsesto's own page fetch runs only inside the Producer, through OpenRouter.

`read_desk` and `read_log_book` were renamed `read_session` and `read_history`. The old names answer with the new payload until 15 January 2027, over MCP (where they stay listed, each pointing at its new name) and on `POST /api/tools/{name}`; `GET /api/tools` lists only the new names. Keys changed at the same time, with no old spelling kept: in `read_taste`, `sliders` is now `tune`, `log_book` is `history` (with `heavy_rotation` now `favourites` and `pulled_artists` now `not_for_me_artists`) and `ratings_book` is `stats` (with `aired` now `played`, `policy_held` now `rules_held`, `gold_due` now `favourites_due` and `heavy_on` now `favourite_on`); in `search_library`, `logged` is now `played`.

`/mcp` refuses any request with an `Origin` header, so a web page can't use a key. Revoke a key in Settings; each User can have at most 10.
