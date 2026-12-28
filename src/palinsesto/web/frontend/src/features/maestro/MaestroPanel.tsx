import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Thinking } from "../../components/Thinking";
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
} from "../../lib/maestro";
import { useStore } from "../../lib/store";
import { SessionBrief } from "../session/SessionBrief";
import { TuneCard } from "../session/TuneCard";
import { Markdown } from "./Markdown";
import "./maestro.css";

const SUGGESTIONS = [
  "Find three picks for the next session from my Library",
  "What does my history say about my taste?",
  "In the mood for reggae. What fits?",
];

/** The Maestro: a right-hand drawer beside every screen. It proposes; you approve. */
export function MaestroPanel({ onClose }: { onClose: () => void }) {
  const { workspaceId } = useStore();
  const [tab, setTab] = useState<"chat" | "prep" | "memory">("chat");
  const base = `/api/workspaces/${workspaceId}/maestro`;
  const overview = useQuery({
    queryKey: ["maestro", workspaceId],
    queryFn: () => fetchJson<Overview>(base),
  });
  const pending = (overview.data?.memories ?? []).filter((m) => m.state === "proposed").length;

  useEffect(() => {
    const on = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", on);
    return () => document.removeEventListener("keydown", on);
  }, [onClose]);

  return (
    <aside className="maestro" aria-label="Maestro">
      <div className="maestro-h">
        <h2>Maestro</h2>
        <div className="maestro-tabs" role="tablist">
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
            Memory{pending ? <i>{pending}</i> : null}
          </button>
        </div>
        <button type="button" className="maestro-x" onClick={onClose} aria-label="Close">
          ×
        </button>
      </div>
      {tab === "chat" ? (
        <Chat base={base} overview={overview.data} />
      ) : tab === "prep" ? (
        <PrepView base={base} overview={overview.data} />
      ) : (
        <MemoryTab base={base} />
      )}
    </aside>
  );
}

function Chat({ base, overview }: { base: string; overview?: Overview }) {
  const { workspaceId } = useStore();
  const client = useQueryClient();
  const history = useQuery({
    queryKey: ["maestro-conversation", workspaceId],
    queryFn: () =>
      fetchJson<{ id: string | null; messages: Message[]; pending?: string | null }>(
        `${base}/conversation`,
      ),
    // A turn sent before the drawer last closed keeps running on the server:
    // check back until it settles.
    refetchInterval: (q) => (q.state.data?.pending ? 2000 : false),
  });
  const [live, setLive] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [running, setRunning] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const resumed = !running && !live.length ? history.data?.pending : null;
  const messages = [
    ...(history.data?.messages ?? []),
    ...live,
    ...(resumed
      ? [
          { role: "owner", content: resumed, cards: [] },
          { role: "producer", content: "", cards: [] },
        ]
      : []),
  ] as Message[];
  const waiting = running || !!resumed;
  const last = messages.length - 1;
  // When a resumed turn settles, its cards may have changed the pane.
  const wasResumed = useRef(false);
  useEffect(() => {
    if (wasResumed.current && !resumed)
      void client.invalidateQueries({ queryKey: ["maestro", workspaceId] });
    wasResumed.current = !!resumed;
  }, [resumed, client, workspaceId]);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  });

  const send = async (text = draft) => {
    const content = text.trim();
    if (!content || waiting) return;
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
      await client.invalidateQueries({ queryKey: ["maestro"] });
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
      <SessionBrief />
      <div className="maestro-log" aria-live="polite">
        {!messages.length && (
          <div className="maestro-empty">
            {SUGGESTIONS.map((s) => (
              <button type="button" key={s} onClick={() => void send(s)} disabled={waiting}>
                {s}
              </button>
            ))}
          </div>
        )}
        {messages.map((m, i) => (
          // Messages have no IDs until stored; their order never changes.
          // biome-ignore lint/suspicious/noArrayIndexKey: append-only list
          <MessageView key={i} message={m} base={base} thinking={waiting && i === last} />
        ))}
        <div ref={end} />
      </div>
      {missingKey && <p className="maestro-note">No Maestro key yet. Ask the operator for one.</p>}
      <form
        className="maestro-compose"
        onSubmit={(e) => {
          e.preventDefault();
          void send();
        }}
      >
        <textarea
          aria-label="Message the Maestro"
          placeholder={overview?.web_tools ? "Ask, or paste a link to a list" : "Ask the Maestro"}
          value={draft}
          maxLength={4000}
          rows={1}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => sendOnEnter(e, () => void send())}
        />
        <button type="submit" className="send" disabled={waiting || !draft.trim()}>
          Send
        </button>
      </form>
      <div className="maestro-foot">
        {messages.length > 0 && !waiting && (
          <button type="button" onClick={() => void clear()}>
            Clear conversation
          </button>
        )}
      </div>
    </>
  );
}

function MessageView({
  message,
  base,
  thinking = false,
}: {
  message: Message;
  base: string;
  thinking?: boolean;
}) {
  if (message.role === "owner") return <div className="maestro-me">{message.content}</div>;
  return (
    <div className="maestro-say">
      {message.tools?.map((t) => (
        <div key={t.name} className={`maestro-tool ${t.status}`}>
          {TOOL_LABELS[t.name] ?? t.name}
          {t.status === "started" ? "…" : t.status === "failed" ? ": refused" : ""}
        </div>
      ))}
      {message.content && (
        <div className="maestro-text">
          <Markdown text={message.content} />
        </div>
      )}
      {message.cards.map((c) => (
        <CardView key={c.id} card={c} base={base} />
      ))}
      {message.error && <div className="maestro-error">{message.error}</div>}
      {thinking && !message.error && <Thinking />}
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
      client.invalidateQueries({ queryKey: ["maestro", workspaceId] }),
      client.invalidateQueries({ queryKey: ["maestro-conversation", workspaceId] }),
    ]);
  return {
    // Applying returns the whole desk, which the store puts on screen.
    apply: async (p: Proposal) => {
      const ok = await act(
        "POST",
        `/maestro/proposals/${p.id}/apply`,
        undefined,
        p.tool === "propose_pick"
          ? `${p.title} is in Picks.`
          : p.tool === "propose_feature"
            ? `${p.title} is in the lineup.`
            : p.tool === "propose_include"
              ? p.keep === "keep_all_week"
                ? `${p.title} goes in every lineup this week.`
                : `${p.title} goes in the next lineup.`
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

function ProposalCard({ proposal, base }: { proposal: Proposal; base: string }) {
  return proposal.tool === "propose_tune" ? (
    <TuneCard proposal={proposal} />
  ) : (
    <AlbumCard proposal={proposal} base={base} />
  );
}

const keepLabel = (p: Proposal) => (p.keep === "keep_all_week" ? "Keep all week" : "Must include");

function AlbumCard({ proposal: p, base }: { proposal: Proposal; base: string }) {
  const { apply, post } = useSettle(base);
  const [state, setState] = useState(p.state);
  const [busy, setBusy] = useState(false);
  return (
    <div className="maestro-card">
      <div className="maestro-card-row">
        {p.image_url ? (
          <img src={p.image_url} alt="" loading="lazy" />
        ) : (
          <span className="sleeve" />
        )}
        <span className="maestro-card-t">
          <b>{p.title}</b>
          <span>
            {p.albums
              ? `Feature: ${p.albums.map((a) => a.title).join(", ")}`
              : p.artists.join(", ")}
            {p.year ? `, ${p.year}` : ""}
            {p.tool === "propose_genre" ? ` · genre ${p.genre}` : ""}
            {p.tool === "propose_include" ? ` · ${keepLabel(p)}` : ""}
          </span>
        </span>
      </div>
      <p className="maestro-why">{p.reason}</p>
      <div className="maestro-actions">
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
                  ? "Add to lineup"
                  : p.tool === "propose_include"
                    ? keepLabel(p)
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
          <span className={`maestro-state ${state}`}>
            {state === "applied"
              ? p.tool === "propose_pick"
                ? "In Picks"
                : "Applied"
              : "Dismissed"}
          </span>
        )}
        {(p.interface === "mcp" || p.interface === "api") && (
          <span className="maestro-from">from an outside agent</span>
        )}
        {p.interface === "trails" && <span className="maestro-from">from Trails</span>}
      </div>
    </div>
  );
}

function MemoryCard({ memory: m, base }: { memory: Memory; base: string }) {
  const { post } = useSettle(base);
  const [state, setState] = useState(m.state);
  return (
    <div className="maestro-card memory">
      <p>{m.text}</p>
      <div className="maestro-actions">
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
          <span className={`maestro-state ${state}`}>
            {state === "kept" ? "Remembered" : "Dismissed"}
          </span>
        )}
      </div>
    </div>
  );
}

/** The Memory tab: memories, open proposals and Picks. */
function MemoryTab({ base }: { base: string }) {
  const { desk, workspaceId, act } = useStore();
  const overview = useQuery({
    queryKey: ["maestro", workspaceId],
    queryFn: () => fetchJson<Overview>(base),
  });
  const { post } = useSettle(base);
  if (!overview.data) return <p className="maestro-note">Loading…</p>;
  const { memories, proposals } = overview.data;
  const kept = memories.filter((m) => m.state === "kept");
  const proposed = memories.filter((m) => m.state === "proposed");
  return (
    <div className="maestro-log">
      <section className="maestro-sec">
        <h3>Memories</h3>
        {proposed.map((m) => (
          <MemoryCard key={m.id} memory={m} base={base} />
        ))}
        {kept.length === 0 && proposed.length === 0 && (
          <p className="maestro-hint">Nothing yet. Tell the Maestro what you like.</p>
        )}
        {kept.map((m) => (
          <div key={m.id} className="maestro-fact">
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
        <section className="maestro-sec">
          <h3>Proposed</h3>
          {proposals.map((p) => (
            <ProposalCard key={p.id} proposal={p} base={base} />
          ))}
        </section>
      )}
      <section className="maestro-sec">
        <h3>Picks</h3>
        {desk.picks.length === 0 && <p className="maestro-hint">No Picks yet.</p>}
        {desk.picks.map((p) => {
          const album = desk.albums[p.album_id];
          if (!album) return null;
          return (
            <div key={p.album_id} className="maestro-fact">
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
    </div>
  );
}

const PREP_ERRORS: Record<string, string> = {
  model_key_required: "No Maestro key yet, so no Picks were proposed.",
  producer_unavailable: "The Maestro isn't configured, so no Picks were proposed.",
  timeout: "The model took too long, so no Picks were proposed this time.",
  upstream_error: "The model didn't answer, so no Picks were proposed this time.",
  musicbrainz_busy: "MusicBrainz was too busy to scan. Try again later.",
  interrupted: "Preparing was interrupted. Try again.",
};

const day = (iso: string) =>
  new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
  });

/** Monday's prep: new releases, five-star albums coming back, anniversaries, proposed Picks. */
function PrepView({ base, overview }: { base: string; overview?: Overview }) {
  const { desk, workspaceId, say } = useStore();
  const client = useQueryClient();
  const prep = useQuery({
    queryKey: ["maestro-prep", workspaceId],
    queryFn: () => fetchJson<Prep>(`${base}/prep`),
    // The job runs in the background; follow it until the sheet is ready.
    refetchInterval: (q) => (q.state.data?.sheet?.state === "preparing" ? 3000 : false),
  });
  const [starting, setStarting] = useState(false);
  const data = prep.data;
  if (!data) return <p className="maestro-note">Loading…</p>;
  const sheet = data.sheet;
  const preparing = sheet?.state === "preparing";
  const start = async () => {
    setStarting(true);
    try {
      client.setQueryData(
        ["maestro-prep", workspaceId],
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
    <div className="maestro-log prep">
      {!sheet ? (
        <div className="maestro-empty">
          <p>No prep yet. Runs {when}</p>
        </div>
      ) : (
        <>
          <section className="maestro-sec">
            <h3>Week {sheet.week}</h3>
            <p className="maestro-hint" aria-live="polite">
              {preparing
                ? `Preparing… ${sheet.scanned_artists} artists checked.`
                : sheet.state === "failed"
                  ? (PREP_ERRORS[sheet.error ?? ""] ?? "Preparing failed. Try again.")
                  : `Ready ${sheet.ready_at ? day(sheet.ready_at) : ""}.`}
            </p>
            {sheet.state === "ready" && sheet.error && (
              <p className="maestro-hint prep-warn">{PREP_ERRORS[sheet.error] ?? sheet.error}</p>
            )}
            {sheet.note && <p className="prep-note">{sheet.note}</p>}
          </section>
          {sheet.picks.length > 0 && (
            <section className="maestro-sec">
              <h3>Proposed</h3>
              {sheet.picks.map((p) => {
                const card = pending.get(p.proposal_id);
                return card ? (
                  <ProposalCard key={p.proposal_id} proposal={card} base={base} />
                ) : (
                  <div key={p.proposal_id} className="maestro-fact">
                    <span>
                      <b>{p.title}</b> {p.artists.join(", ")}
                      <em>{p.reason}</em>
                    </span>
                    <span className={`maestro-state ${p.state}`}>
                      {p.state === "applied" ? "In Picks" : "Dismissed"}
                    </span>
                  </div>
                );
              })}
            </section>
          )}
          {!preparing && (
            <>
              <section className="maestro-sec">
                <h3>Not in your Library yet</h3>
                {sheet.new_releases.length === 0 && (
                  <p className="maestro-hint">
                    Nothing new from {sheet.scanned_artists} Library artists.
                  </p>
                )}
                {sheet.new_releases.map((c) => (
                  <div key={c.mbid} className="maestro-fact">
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
              <section className="maestro-sec">
                <h3>Five stars coming back</h3>
                {sheet.favourites.length === 0 && <p className="maestro-hint">None this week.</p>}
                {sheet.favourites.map(
                  (g) =>
                    album(g.album_id) && (
                      <div key={g.album_id} className="maestro-fact">
                        <span>
                          <b>{album(g.album_id).title}</b> {artistNames(desk, album(g.album_id))}
                          <em>{g.reason}</em>
                        </span>
                        {g.back_this_week && <span className="prep-tag">Back this week</span>}
                      </div>
                    ),
                )}
              </section>
              <section className="maestro-sec">
                <h3>Anniversaries</h3>
                {sheet.anniversaries.length === 0 && (
                  <p className="maestro-hint">None this week.</p>
                )}
                {sheet.anniversaries.map(
                  (a) =>
                    album(a.album_id) && (
                      <div key={a.album_id} className="maestro-fact">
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
      <section className="maestro-sec prep-foot">
        {sheet && <p className="maestro-hint">Runs {when}</p>}
        <div className="maestro-actions">
          <button type="button" disabled={starting || preparing} onClick={() => void start()}>
            {preparing ? "Preparing…" : sheet ? "Prepare again now" : "Prepare this week now"}
          </button>
        </div>
      </section>
    </div>
  );
}
