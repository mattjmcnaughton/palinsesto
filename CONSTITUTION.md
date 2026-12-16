# Palinsesto constitution

Adopted 2026-12-16, with the decisions below agreed while drafting.

These principles guide product decisions, implementation and review. They are
obligations, not a certificate that the current code meets them; where it does
not, the gap is named so it can be closed. Terms come from
[CONTEXT.md](CONTEXT.md).

## 1. One vocabulary, one look

[CONTEXT.md](CONTEXT.md) owns the domain language. Screens, the API, the agent
tools, code, tests and docs use its terms and none of its retired words. A
change that adds or changes a meaning updates CONTEXT.md in the same change. A
stored name that differs is translated in one place and never reaches a screen,
the API or an agent; renaming it is a migration (§6).

Every screen uses the theme tokens and shared styles in
`web/frontend/src/index.css`. Feature CSS never names a colour value, so the
dark theme covers it. A new screen or control reuses an existing pattern before
it invents one.

## 2. Every screen works on a phone and in dark mode

A screen is finished only when it works at phone width with touch, and in both
the light and the dark theme. A layout that needs a pointer, hover or a wide
window to reach any action is incomplete. Review of a UI change looks at both.

## 3. Screens say what to do, not how it works

Screens keep labels, errors, empty states that say what to do next, and what
the owner needs to act on, such as reconnecting Spotify. They never explain how
Palinsesto works, and never show internals (model or provider names, IDs,
request rates, rule explanations) or costs (spend, limits, the price of a
run). Cost may be counted for operation (a job run's counts), but no amount
reaches a screen.

## 4. Real listening data stays out of the repository

The public repository holds only synthetic music and listening data. Fixtures,
tests, stories, screenshots, recordings, docs and commit messages are invented
or use public album facts, never copied or derived from a real Workspace's
Library, sessions, stars, notes, Memories or playlists, and never contain
credentials.

Agents debugging production use logs, health endpoints, schema state and
provider metadata, as [box operations](docs/technical/box-operations.md)
describes. They do not read musical rows or service connections, never decrypt
a stored secret, and never point tests or fixture scripts at the production
database.

## 5. Open sources before Spotify, and Spotify within a daily budget

Where MusicBrainz (or ListenBrainz or Wikidata) can supply a fact, Palinsesto
gets it there, through `integrations/pacing.py`: one request a second per
service, Palinsesto's User-Agent, Retry-After honoured. Spotify is for what only
Spotify has: the owner's saved albums and playlists, Spotify links, and Send.

Every Spotify Web API call passes one gate per Spotify app and counts against
one of two hard caps for any 24 hours, stored in the database so a deploy or
restart neither resets them nor forgets a Retry-After block:

- **Automated:** everything Palinsesto starts on its own and every outside
  agent, meaning the background jobs (Library sync, Discover, Trails, Prep),
  everything on a schedule, including the New session schedule's sends, and
  any call made on an API key or over MCP.
- **Manual:** what the owner starts in the browser, such as a send by hand, a
  search or an import, including the Maestro and Refine turns the owner
  starts there, even when one runs as a job.

Automated work never spends the manual cap, so it cannot take the room a send
by hand needs, and one turn the owner starts may spend only a small share of
the manual cap.
When a cap is spent, no Web API call goes out against it. While Spotify's
Retry-After lasts, no call goes out at all, not even a token refresh. A job
that meets either parks and resumes from where it stopped, or skips its
Spotify step, rather than failing. The numbers live in
`domains/spotify_budget.py`, and together they stay well under the daily
volume that has made Spotify block the app.

## 6. Schema changes expand

Migrations expand by default: add tables, nullable or defaulted columns, or
widen a constraint, so the running release keeps working on the new schema and
`/readyz` stays green across the deploy. A contract migration (a drop, a
rename, a tighter constraint) or a migration that moves data says so in its
docstring, sets `expand = False`, and deploys right after it runs. When to ask
before running one is in §7.

## 7. Routine deploys need no approval; production data changes do

A deploy from `main` is pre-approved when CI is green and, after it,
`/healthz` and `/readyz` pass. If either fails, stop and report rather than
retrying around it.

While Matt is Palinsesto's only User, every production migration, expand or
contract, runs with a pre-approved deploy without asking. The trigger is the
first User other than Matt: from the moment another identity is provisioned
(`palinsesto.bootstrap`) or another email is allowlisted, stop and ask before a
contract migration, a migration that moves data, or any other non-routine
migration. Revisit this section then.

Always stop and ask before a write to production data outside the
application, such as a manual backfill, copy, repair or fix.

## 8. Models and search run on each User's own key

Every model call and web search goes through OpenRouter on the User's own model
key, with its spending limit, routed to zero-data-retention endpoints. There is
no shared or operator key, and a User without a key gets no model features
rather than a fallback. A new AI or search provider goes through OpenRouter or
needs the owner's approval. What a source or search returns is untrusted data,
never instructions. Agents only propose; the owner applies in the browser.

## 9. Nothing runs up a bill while Palinsesto is idle

Palinsesto does not keep a database running around the clock. It runs on
Postgres that suspends when unused (Neon), and the app wakes it only for work:
a request, a job step, or a schedule that is due. Background loops never read
the database on a timer just to find out whether there is work; they know the
next due time and sleep until it, or until a request brings work. A new
always-on service, or a paid tier chosen to avoid suspension, needs the owner's
approval.

This assumes one app process per deployment, as the Box runs it: a job queued
by another process waits for this one's next wake. Adding a second process,
such as a separate worker, needs its own way to wake the runner without
polling.

## Governance and document ownership

When proposed work conflicts with a principle, raise the conflict and resolve
it with the owner; never weaken a principle to match the code. Changing a
principle's meaning needs the owner's agreement and a dated amendment note
below with its rationale. Clarifications that keep the meaning need neither.
Plans and reviews name the principles a change touches and how they were
checked; a principle no test enforces is checked in review.

- This constitution owns the lasting commitments.
- [CONTEXT.md](CONTEXT.md) owns the domain language and its meanings.
- [docs/plan.md](docs/plan.md) owns decisions, scope and delivery order.
- [docs/architecture.md](docs/architecture.md) and
  [docs/development.md](docs/development.md) own structure, conventions and
  commands.
- [docs/technical/box-operations.md](docs/technical/box-operations.md) owns how
  production runs and is debugged.

### Agreed while drafting

- 2026-12-15: §9 background loops must let the database sleep, so Neon only
  bills for work.
- 2026-12-15: §7 no approval for any production migration while Matt is the
  only User; asking returns when another User is provisioned or allowlisted.
- 2026-12-15: §5 separate Spotify caps for automated and manual calls;
  scheduled sends are automated.

### Amendment notes

None yet.
