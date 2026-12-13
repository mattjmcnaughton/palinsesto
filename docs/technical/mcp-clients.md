# Connecting outside agents

An outside agent reads your desk and drafts Proposals and Memories through the same tool catalog the Producer uses. It can't apply anything; drafts wait in the Producer for you.

1. In Settings > Agents, make a key and copy it. It's shown once.
2. Point the agent at `<origin>/mcp` with `Authorization: Bearer pal_…`.

Claude Code:

```sh
claude mcp add --transport http palinsesto https://palinsesto.mattjmcnaughton.com/mcp --header "Authorization: Bearer $PALINSESTO_KEY"
```

Amp, Codex and other clients take the same URL and header in their MCP settings. Without MCP, `GET /api/tools` lists the tools and `POST /api/tools/{name}` runs one.

`/mcp` refuses any request with an `Origin` header, so a web page can't use a key. Revoke a key in Settings; each User can have at most 10.
