import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { ApiError, fetchJson } from "../../lib/api";
import { sendOnEnter } from "../../lib/composerKeys";
import { artistNames } from "../../lib/desk";
import {
  type Card,
  type Memory,
  type Message,
  type Overview,
  type Prep,
  type Proposal,
  TOOL_LABELS,
  streamTurn,
} from "../../lib/producer";
import { useStore } from "../../lib/store";
import { WeekBrief } from "../log/WeekBrief";
import { Markdown } from "./Markdown";
import "./producer.css";

const PERIOD: Record<string, string> = { daily: "day", weekly: "week", monthly: "month" };

const SUGGESTIONS = [
  "Find three picks for this week from my Library",
  "What does my log book say about my taste?",
  "In the mood for reggae. What fits?",
];

/** The Producer: a right-hand drawer beside every screen. It proposes; you approve. */
export function ProducerPanel({ onClose }: { onClose: () => void }) {
  const { workspaceId } = useStore();
  const [tab, setTab] = useState<"chat" | "prep" | "memory">("chat");
  const base = `/api/workspaces/${workspaceId}/producer`;
  const overview = useQuery({
    queryKey: ["producer", workspaceId],
    queryFn: () => fetchJson<Overview>(base),
  });
  const pending = (overview.data?.memories ?? []).filter((m) => m.state === "proposed").length;

  useEffect(() => {
    const on = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", on);
    return () => document.removeEventListener("keydown", on);
  }, [onClose]);

  return (
    <aside className="producer" aria-label="Producer">
      <div className="producer-h">
        <h2>Producer</h2>
        <div className="producer-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "chat"}
            onClick={() => setTab("chat")}
          >
            Chat
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "prep"}
            onClick={() => setTab("prep")}
          >
            Prep
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "memory"}
            onClick={() => setTab("memory")}
          >
            What it knows{pending ? <i>{pending}</i> : null}
          </button>
        </div>
        <button type="button" className="producer-x" onClick={onClose} aria-label="Close">
          ×
        </button>
      </div>
      {tab === "chat" ? (
        <Chat base={base} overview={overview.data} />
      ) : tab === "prep" ? (
        <PrepView base={base} overview={overview.data} />
      ) : (
        <Knows base={base} />
      )}
    </aside>
  );
}

function Chat({ base, overview }: { base: string; overview?: Overview }) {
  const { workspaceId } = useStore();
  const client = useQueryClient();
  const history = useQuery({
    queryKey: ["producer-conversation", workspaceId],
    queryFn: () => fetchJson<{ id: string | null; messages: Message[] }>(`${base}/conversation`),
  });
  const [live, setLive] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [running, setRunning] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const messages = [...(history.data?.messages ?? []), ...live];

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  });

  const send = async (text = draft) => {
    const content = text.trim();
    if (!content || running) return;
    setDraft("");
    setRunning(true);
    const reply: Message = { role: "producer", content: "", cards: [], tools: [] };
    setLive([{ role: "owner", content, cards: [] }, reply]);
    const update = (change: (m: Message) => Message) =>
      setLive(([owner, last]) => [owner, change(last)]);
    try {
      await streamTurn(workspaceId, content, (e) => {
        if (e.event === "delta") update((m) => ({ ...m, content: m.content + e.data.text }));
        else if (e.event === "tool")
          update((m) => ({
            ...m,
            tools: [...(m.tools ?? []).filter((t) => t.name !== e.data.name), e.data],
          }));
        else if (e.event === "proposal")
          update((m) => ({ ...m, cards: [...m.cards, { kind: "proposal", ...e.data }] }));
        else if (e.event === "memory")
          update((m) => ({ ...m, cards: [...m.cards, { kind: "memory", ...e.data }] }));
        else if (e.event === "error") update((m) => ({ ...m, error: e.data.message }));
      });
    } catch (error) {
      update((m) => ({
        ...m,
        error: error instanceof ApiError ? error.message : "The reply didn't come.",
      }));
    } finally {
      setRunning(false);
      await client.invalidateQueries({ queryKey: ["producer"] });
      // A failed turn stores nothing, so keep it on screen until the next one.
      setLive((current) => (current[1]?.error ? current : []));
      await history.refetch();
    }
  };

  const clear = async () => {
    await fetchJson(`${base}/conversation`, { method: "DELETE" }).catch(() => null);
    setLive([]);
    await history.refetch();
  };

  const missingKey = overview?.model_key.state === "missing" && !overview.provider.includes("test");
  return (
    <>
      <WeekBrief />
      <div className="producer-log" aria-live="polite">
        {!messages.length && (
          <div className="producer-empty">
            <p>
              Ask for albums to program. The Producer reads your Library, log book, guidance, this
              week's brief and memories, and proposes Picks you approve.
            </p>
            {SUGGESTIONS.map((s) => (
              <button type="button" key={s} onClick={() => void send(s)} disabled={running}>
                {s}
              </button>
            ))}
          </div>
        )}
        {messages.map((m, i) => (
          // Messages have no IDs until stored; their order never changes.
          // biome-ignore lint/suspicious/noArrayIndexKey: append-only list
          <MessageView key={i} message={m} base={base} />
        ))}
        <div ref={end} />
      </div>
      {missingKey && (
        <p className="producer-note">
          You don't have an OpenRouter key yet, so the Producer can't answer. Ask the operator to
          provision one.
        </p>
      )}
      <form
        className="producer-compose"
        onSubmit={(e) => {
          e.preventDefault();
          void send();
        }}
      >
        <textarea
          aria-label="Message the Producer"
          placeholder={overview?.web_tools ? "Ask, or paste a link to a list" : "Ask the Producer"}
          value={draft}
          maxLength={4000}
          rows={1}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => sendOnEnter(e, () => void send())}
        />
        <button type="submit" className="send" disabled={running || !draft.trim()}>
          {running ? "…" : "Send"}
        </button>
      </form>
      <div className="producer-foot">
        <span>{overview?.provider ?? ""}</span>
        {messages.length > 0 && !running && (
          <button type="button" onClick={() => void clear()}>
            Clear conversation
          </button>
        )}
      </div>
    </>
  );
}

function MessageView({ message, base }: { message: Message; base: string }) {
  if (message.role === "owner") return <div className="producer-me">{message.content}</div>;
  return (
    <div className="producer-say">
      {message.tools?.map((t) => (
        <div key={t.name} className={`producer-tool ${t.status}`}>
          {TOOL_LABELS[t.name] ?? t.name}
          {t.status === "started" ? "…" : t.status === "failed" ? ": refused" : ""}
        </div>
      ))}
      {message.content && (
        <div className="producer-text">
          <Markdown text={message.content} />
        </div>
      )}
      {message.cards.map((c) => (
        <CardView key={c.id} card={c} base={base} />
      ))}
      {message.error && <div className="producer-error">{message.error}</div>}
    </div>
  );
}

function CardView({ card, base }: { card: Card; base: string }) {
  return card.kind === "proposal" ? (
    <ProposalCard proposal={card} base={base} />
  ) : (
    <MemoryCard memory={card} base={base} />
  );
}

function useSettle(base: string) {
  const { act, say, workspaceId } = useStore();
  const client = useQueryClient();
  const refresh = () =>
    Promise.all([
      client.invalidateQueries({ queryKey: ["producer", workspaceId] }),
      client.invalidateQueries({ queryKey: ["producer-conversation", workspaceId] }),
    ]);
  return {
    // Applying returns the whole desk, which the store puts on screen.
    apply: async (p: Proposal) => {
      const ok = await act(
        "POST",
        `/producer/proposals/${p.id}/apply`,
        undefined,
        p.tool === "propose_pick"
          ? `${p.title} is in Picks.`
          : p.tool === "propose_feature"
            ? `${p.title} is on the log.`
            : `Set ${p.title} to ${p.genre}.`,
      );
      await refresh();
      return ok;
    },
    post: async (path: string, message?: string) => {
      try {
        await fetchJson(`${base}${path}`, { method: "POST" });
        if (message) say(message);
      } catch (error) {
        say(error instanceof ApiError ? error.message : "That didn't work.", true);
      }
      await refresh();
    },
  };
}

function ProposalCard({ proposal: p, base }: { proposal: Proposal; base: string }) {
  const { apply, post } = useSettle(base);
  const [state, setState] = useState(p.state);
  const [busy, setBusy] = useState(false);
  return (
    <div className="producer-card">
      <div className="producer-card-row">
        {p.image_url ? (
          <img src={p.image_url} alt="" loading="lazy" />
        ) : (
          <span className="sleeve" />
        )}
        <span className="producer-card-t">
          <b>{p.title}</b>
          <span>
            {p.albums
              ? `Feature: ${p.albums.map((a) => a.title).join(", ")}`
              : p.artists.join(", ")}
            {p.year ? `, ${p.year}` : ""}
            {p.tool === "propose_genre" ? ` · genre ${p.genre}` : ""}
          </span>
        </span>
      </div>
      <p className="producer-why">{p.reason}</p>
      <div className="producer-actions">
        {state === "pending" ? (
          <>
            <button
              type="button"
              className="primary"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                if (await apply(p)) setState("applied");
                setBusy(false);
              }}
            >
              {p.tool === "propose_pick"
                ? "Add to Picks"
                : p.tool === "propose_feature"
                  ? "Put on the log"
                  : "Set genre"}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                await post(`/proposals/${p.id}/dismiss`);
                setState("dismissed");
                setBusy(false);
              }}
            >
              Dismiss
            </button>
          </>
        ) : (
          <span className={`producer-state ${state}`}>
            {state === "applied"
              ? p.tool === "propose_pick"
                ? "In Picks"
                : "Applied"
              : "Dismissed"}
          </span>
        )}
        {(p.interface === "mcp" || p.interface === "api") && (
          <span className="producer-from">from an outside agent</span>
        )}
        {p.interface === "trails" && <span className="producer-from">from Trails</span>}
      </div>
    </div>
  );
}

function MemoryCard({ memory: m, base }: { memory: Memory; base: string }) {
  const { post } = useSettle(base);
  const [state, setState] = useState(m.state);
  return (
    <div className="producer-card memory">
      <p>{m.text}</p>
      <div className="producer-actions">
        {state === "proposed" ? (
          <>
            <button
              type="button"
              className="primary"
              onClick={async () => {
                await post(`/memories/${m.id}/keep`, "Remembered.");
                setState("kept");
              }}
            >
              Remember
            </button>
            <button
              type="button"
              onClick={async () => {
                await post(`/memories/${m.id}/dismiss`);
                setState("dismissed");
              }}
            >
              Dismiss
            </button>
          </>
        ) : (
          <span className={`producer-state ${state}`}>
            {state === "kept" ? "Remembered" : "Dismissed"}
          </span>
        )}
      </div>
    </div>
  );
}

/** What the Producer knows: memories, open proposals, Picks and the key. */
function Knows({ base }: { base: string }) {
  const { desk, workspaceId, act } = useStore();
  const overview = useQuery({
    queryKey: ["producer", workspaceId],
    queryFn: () => fetchJson<Overview>(base),
  });
  const { post } = useSettle(base);
  if (!overview.data) return <p className="producer-note">Loading…</p>;
  const { memories, proposals, model_key: key } = overview.data;
  const kept = memories.filter((m) => m.state === "kept");
  const proposed = memories.filter((m) => m.state === "proposed");
  return (
    <div className="producer-log">
      <section className="producer-sec">
        <h3>Your guidance</h3>
        <p className="producer-hint">
          The Producer reads your mix guidance and sliders on every turn. Edit them on Daily mixes.
        </p>
      </section>
      <section className="producer-sec">
        <h3>Memories</h3>
        <p className="producer-hint">Kept only after you approve them.</p>
        {proposed.map((m) => (
          <MemoryCard key={m.id} memory={m} base={base} />
        ))}
        {kept.length === 0 && proposed.length === 0 && (
          <p className="producer-hint">Nothing yet. Tell the Producer what you like.</p>
        )}
        {kept.map((m) => (
          <div key={m.id} className="producer-fact">
            <span>{m.text}</span>
            <button
              type="button"
              onClick={() => void post(`/memories/${m.id}/dismiss`, "Forgotten.")}
            >
              Forget
            </button>
          </div>
        ))}
      </section>
      {proposals.length > 0 && (
        <section className="producer-sec">
          <h3>Waiting for you</h3>
          {proposals.map((p) => (
            <ProposalCard key={p.id} proposal={p} base={base} />
          ))}
        </section>
      )}
      <section className="producer-sec">
        <h3>Picks</h3>
        {desk.picks.length === 0 && <p className="producer-hint">No Picks yet.</p>}
        {desk.picks.map((p) => {
          const album = desk.albums[p.album_id];
          if (!album) return null;
          return (
            <div key={p.album_id} className="producer-fact">
              <span>
                <b>{album.title}</b> {artistNames(desk, album)}
                <em>{p.reason}</em>
              </span>
              <button
                type="button"
                onClick={() =>
                  void act("DELETE", `/picks/${p.album_id}`, undefined, `Removed ${album.title}.`)
                }
              >
                Remove
              </button>
            </div>
          );
        })}
      </section>
      <section className="producer-sec">
        <h3>OpenRouter key</h3>
        <p className="producer-hint">
          {key.state === "provisioned"
            ? `Your own key ending ${key.hint}${
                key.limit_usd
                  ? `, limited to $${key.limit_usd}${key.limit_reset ? ` a ${PERIOD[key.limit_reset] ?? key.limit_reset}` : ""}`
                  : ""
              }. Zero-data-retention providers only.`
            : "No key yet. The operator provisions one with a spending limit."}
        </p>
        {key.state === "provisioned" && <Usage base={base} />}
      </section>
    </div>
  );
}

function Usage({ base }: { base: string }) {
  const usage = useQuery({
    queryKey: ["producer-usage", base],
    queryFn: () => fetchJson<{ usd_month?: number; limit_usd?: number | null }>(`${base}/usage`),
    retry: false,
  });
  if (!usage.data || usage.data.usd_month === undefined) return null;
  const { usd_month: spent, limit_usd: limit } = usage.data;
  return (
    <p className="producer-hint">
      ${spent.toFixed(2)} spent this month{limit ? ` of $${limit}` : ""}.
    </p>
  );
}

const PREP_ERRORS: Record<string, string> = {
  model_key_required: "You don't have an OpenRouter key yet, so no Picks were drafted.",
  producer_unavailable: "The Producer isn't configured, so no Picks were drafted.",
  timeout: "The model took too long, so no Picks were drafted this time.",
  upstream_error: "The model didn't answer, so no Picks were drafted this time.",
  musicbrainz_busy: "MusicBrainz was too busy to scan. Try again later.",
  interrupted: "Preparing was interrupted. Try again.",
};

const day = (iso: string) =>
  new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
  });

/** The Monday prep sheet: new releases, Gold back on, anniversaries, drafted Picks. */
function PrepView({ base, overview }: { base: string; overview?: Overview }) {
  const { desk, workspaceId, say } = useStore();
  const client = useQueryClient();
  const prep = useQuery({
    queryKey: ["producer-prep", workspaceId],
    queryFn: () => fetchJson<Prep>(`${base}/prep`),
    // The job runs in the background; follow it until the sheet is ready.
    refetchInterval: (q) => (q.state.data?.sheet?.state === "preparing" ? 3000 : false),
  });
  const [starting, setStarting] = useState(false);
  const data = prep.data;
  if (!data) return <p className="producer-note">Loading…</p>;
  const sheet = data.sheet;
  const preparing = sheet?.state === "preparing";
  const start = async () => {
    setStarting(true);
    try {
      client.setQueryData(
        ["producer-prep", workspaceId],
        await fetchJson<Prep>(`${base}/prep`, { method: "POST" }),
      );
    } catch (error) {
      say(error instanceof ApiError ? error.message : "That didn't work.", true);
    } finally {
      setStarting(false);
    }
  };
  // Pending drafts show as cards; settled ones as a line.
  const pending = new Map((overview?.proposals ?? []).map((p) => [p.id, p]));
  const album = (id: string) => desk.albums[id];
  const hour = data.prep_hour;
  const when = `Mondays at ${hour} a.m.`;
  return (
    <div className="producer-log prep">
      {!sheet ? (
        <div className="producer-empty">
          <p>
            Every Monday at {hour} a.m. the Producer preps your week: new releases by artists in
            your Library, Gold coming off cooldown, anniversaries, and three to five drafted Picks
            that wait for you to approve them. It runs on your own OpenRouter key: one model call
            with no web search, well under a cent.
          </p>
        </div>
      ) : (
        <>
          <section className="producer-sec">
            <h3>Week {sheet.week} prep</h3>
            <p className="producer-hint" aria-live="polite">
              {preparing
                ? `Preparing… ${sheet.scanned_artists} artists scanned on MusicBrainz.`
                : sheet.state === "failed"
                  ? (PREP_ERRORS[sheet.error ?? ""] ?? "Preparing failed. Try again.")
                  : `Ready ${sheet.ready_at ? day(sheet.ready_at) : ""}${
                      sheet.cost_usd !== null
                        ? `. It cost $${sheet.cost_usd.toFixed(4)} on your OpenRouter key.`
                        : "."
                    }`}
            </p>
            {sheet.state === "ready" && sheet.error && (
              <p className="producer-hint prep-warn">{PREP_ERRORS[sheet.error] ?? sheet.error}</p>
            )}
            {sheet.note && <p className="prep-note">{sheet.note}</p>}
          </section>
          {sheet.picks.length > 0 && (
            <section className="producer-sec">
              <h3>Drafted Picks</h3>
              {sheet.picks.map((p) => {
                const card = pending.get(p.proposal_id);
                return card ? (
                  <ProposalCard key={p.proposal_id} proposal={card} base={base} />
                ) : (
                  <div key={p.proposal_id} className="producer-fact">
                    <span>
                      <b>{p.title}</b> {p.artists.join(", ")}
                      <em>{p.reason}</em>
                    </span>
                    <span className={`producer-state ${p.state}`}>
                      {p.state === "applied" ? "In Picks" : "Dismissed"}
                    </span>
                  </div>
                );
              })}
            </section>
          )}
          {!preparing && (
            <>
              <section className="producer-sec">
                <h3>New releases</h3>
                {sheet.currents.length === 0 && (
                  <p className="producer-hint">
                    Nothing new from {sheet.scanned_artists} Library artists on MusicBrainz.
                  </p>
                )}
                {sheet.currents.map((c) => (
                  <div key={c.mbid} className="producer-fact">
                    <span>
                      <b>{c.title}</b> {c.artists.join(", ")}
                      <em>
                        Out {day(c.first_release)}
                        {c.spotify_ref ? "" : ". Not found on Spotify"}
                      </em>
                    </span>
                  </div>
                ))}
              </section>
              <section className="producer-sec">
                <h3>Gold coming back</h3>
                {sheet.gold.length === 0 && (
                  <p className="producer-hint">No heavy-rotation album is past its cooldown.</p>
                )}
                {sheet.gold.map(
                  (g) =>
                    album(g.album_id) && (
                      <div key={g.album_id} className="producer-fact">
                        <span>
                          <b>{album(g.album_id).title}</b> {artistNames(desk, album(g.album_id))}
                          <em>{g.reason}</em>
                        </span>
                        {g.back_this_week && <span className="prep-tag">Back this week</span>}
                      </div>
                    ),
                )}
              </section>
              <section className="producer-sec">
                <h3>Anniversaries</h3>
                {sheet.anniversaries.length === 0 && (
                  <p className="producer-hint">
                    No Library album turns a year older this week, by MusicBrainz first-release
                    dates.
                  </p>
                )}
                {sheet.anniversaries.map(
                  (a) =>
                    album(a.album_id) && (
                      <div key={a.album_id} className="producer-fact">
                        <span>
                          <b>{album(a.album_id).title}</b> {artistNames(desk, album(a.album_id))}
                          <em>
                            {a.years} years on {day(a.day)}. First released {a.first_release}.
                          </em>
                        </span>
                      </div>
                    ),
                )}
              </section>
            </>
          )}
        </>
      )}
      <section className="producer-sec prep-foot">
        {sheet && (
          <p className="producer-hint">
            Prepares itself {when} on your own OpenRouter key: one model call with no web search,
            well under a cent. Drafted Picks wait for you to approve them.
          </p>
        )}
        <div className="producer-actions">
          <button type="button" disabled={starting || preparing} onClick={() => void start()}>
            {preparing ? "Preparing…" : sheet ? "Prepare again now" : "Prepare this week now"}
          </button>
        </div>
      </section>
    </div>
  );
}
