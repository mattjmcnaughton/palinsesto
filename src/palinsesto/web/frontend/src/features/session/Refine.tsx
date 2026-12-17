import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check } from "lucide-react";
import { type Ref, useImperativeHandle, useState } from "react";
import { Thinking } from "../../components/Thinking";
import { fetchJson } from "../../lib/api";
import { type RefineChange, artistNames, fmtHM } from "../../lib/desk";
import type { Proposal } from "../../lib/maestro";
import { useStore } from "../../lib/store";
import { Markdown } from "../maestro/Markdown";
import { TuneCard } from "./TuneCard";
import "./refine.css";

const SIGN = { added: "+", removed: "−", moved: "↕" } as const;

/** What a reply changed, without albums that only shifted along with others. */
const shown = (changes?: RefineChange[]) =>
  (changes ?? []).filter((c) => c.change !== "moved" || c.why);

/** A lineup with its pins, as the server keeps it. */
export interface Lineup {
  album_ids: string[];
  opener: string | null;
  closer: string | null;
}
export const sameLineup = (a: Lineup, b?: Partial<Lineup>) =>
  a.album_ids.join() === b?.album_ids?.join() &&
  a.opener === (b.opener ?? null) &&
  a.closer === (b.closer ?? null);

/** One stored turn. A Maestro turn is pending until its job run answers it,
 *  then carries the lineup it leaves and what changed. */
export interface RefineTurn {
  id: string;
  role: "owner" | "producer";
  text: string;
  state: "pending" | "done" | "failed";
  error: string | null;
  base?: Lineup;
  album_ids?: string[];
  opener?: string | null;
  closer?: string | null;
  changes?: RefineChange[];
  seconds?: number;
  /** A Tune change this reply drafted, as it stands now. */
  proposal?: Proposal;
}
export interface RefineConversation {
  turns: RefineTurn[];
}

/** Sends a message as the owner's next turn, such as "Why is X here?" from a
 *  button on a lineup row. */
export interface RefineHandle {
  ask: (text: string) => void;
}

export const refineKey = (workspaceId: string, sessionId: string) => [
  "refine",
  workspaceId,
  sessionId,
];

/** The latest revision that grew from this lineup: each answered turn works
 *  on the one before it while that is unused, so follow them back to it, pins
 *  included. The server picks the same one for the next turn. */
function latestRevision(turns: RefineTurn[], lineup: Lineup) {
  const done = turns.flatMap((t) =>
    t.role === "producer" && t.state === "done" && t.album_ids
      ? [{ ...t, album_ids: t.album_ids, opener: t.opener ?? null, closer: t.closer ?? null }]
      : [],
  );
  for (let i = done.length - 1; i >= 0; i--) {
    if (sameLineup(lineup, done[i].base)) return done[done.length - 1];
    if (!i || !sameLineup(done[i - 1], done[i].base)) return undefined;
  }
  return undefined;
}

/** The open session's conversation with the Maestro, kept on the server so it
 *  survives a reload or another device, and a reply still coming shows up when
 *  the owner comes back. It fills its container and assumes no column or width. */
export function Refine({
  sessionId,
  lineup,
  apply,
  ref,
}: {
  sessionId: string;
  lineup: Lineup;
  apply: (order: string[], opener: string | null, closer: string | null) => Promise<boolean>;
  ref?: Ref<RefineHandle>;
}) {
  const { desk, workspaceId, call, busy } = useStore();
  const client = useQueryClient();
  const key = refineKey(workspaceId, sessionId);
  const query = useQuery({
    queryKey: key,
    queryFn: () =>
      fetchJson<RefineConversation>(`/api/workspaces/${workspaceId}/spin-session/refine`),
    // Check back while the Maestro is answering.
    refetchInterval: (q) => (q.state.data?.turns.some((t) => t.state === "pending") ? 1500 : false),
  });
  const [message, setMessage] = useState("");
  // The lineup before the last Apply, offered back while the lineup is still
  // the one it left.
  const [applied, setApplied] = useState<{ before: Lineup; after: Lineup }>();
  const turns = query.data?.turns ?? [];
  const waiting = turns.some((t) => t.state === "pending");
  const draft = latestRevision(turns, lineup);
  // A reply still coming revises this draft, so it waits for that.
  const changed = draft && !waiting && !sameLineup(draft, lineup);
  const undoable = !changed && !waiting && applied && sameLineup(applied.after, lineup);

  async function applyDraft(next: Lineup) {
    const before = lineup;
    if (await apply(next.album_ids, next.opener, next.closer)) setApplied({ before, after: next });
  }

  async function send(text: string) {
    if (!text || waiting) return;
    const next = await call<RefineConversation>("POST", "/spin-session/refine", {
      message: text,
    });
    if (!next) return;
    client.setQueryData(key, next);
    setMessage("");
  }
  async function startOver() {
    const next = await call<RefineConversation>("DELETE", "/spin-session/refine");
    if (next) client.setQueryData(key, next);
  }
  useImperativeHandle(ref, () => ({
    ask: (text: string) => {
      if (!busy) void send(text.trim());
    },
  }));
  if (!lineup.album_ids.length) return null;

  return (
    <div className="refine">
      {turns.length > 0 && (
        <ol className="turns" aria-live="polite">
          {turns.map((t) => (
            <li key={t.id} data-role={t.role} data-state={t.state}>
              {t.state === "pending" ? (
                <Thinking />
              ) : t.role === "producer" && t.state === "done" ? (
                <Markdown text={t.text} />
              ) : (
                <p>{t.text}</p>
              )}
              {!!shown(t.changes).length && (
                <>
                  <h4>Changes</h4>
                  <ul>
                    {shown(t.changes).map((c) => {
                      const a = desk.albums[c.album_id];
                      if (!a) return null;
                      return (
                        <li key={c.album_id} data-change={c.change}>
                          <b aria-label={c.change}>{SIGN[c.change]}</b>
                          <span>
                            <strong>{a.title}</strong> {artistNames(desk, a)}
                            {c.why && <em>{c.why}</em>}
                          </span>
                        </li>
                      );
                    })}
                  </ul>
                </>
              )}
              {t.proposal && <TuneCard key={t.proposal.state} proposal={t.proposal} />}
            </li>
          ))}
        </ol>
      )}
      {changed && draft && (
        <div className="draft-acts">
          <span className="hint">
            {draft.album_ids.length} albums · {fmtHM(draft.seconds ?? 0)}
          </span>
          <button
            type="button"
            className="btn primary"
            disabled={busy}
            onClick={() => void applyDraft(draft)}
          >
            Apply
          </button>
        </div>
      )}
      {undoable && (
        <div className="draft-acts applied">
          <output>
            <Check aria-hidden /> Lineup updated
          </output>
          <button
            type="button"
            className="btn"
            disabled={busy}
            onClick={() =>
              void apply(applied.before.album_ids, applied.before.opener, applied.before.closer)
            }
          >
            Undo
          </button>
        </div>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void send(message.trim());
        }}
      >
        <input
          value={message}
          maxLength={300}
          placeholder={
            turns.length ? "Why this one? Or what next" : "Less jazz, more energy after lunch"
          }
          aria-label="Message the Maestro"
          onChange={(e) => setMessage(e.target.value)}
        />
        <button type="submit" className="btn primary" disabled={busy || waiting || !message.trim()}>
          Send
        </button>
        {turns.length > 0 && (
          <button type="button" className="btn" disabled={busy || waiting} onClick={startOver}>
            Start over
          </button>
        )}
      </form>
    </div>
  );
}
