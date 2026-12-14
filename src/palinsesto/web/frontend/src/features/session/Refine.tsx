import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type Ref, useImperativeHandle, useState } from "react";
import { fetchJson } from "../../lib/api";
import { type RefineChange, artistNames, fmtHM } from "../../lib/desk";
import { useStore } from "../../lib/store";
import "./refine.css";

const SIGN = { added: "+", removed: "−", moved: "↕" } as const;

/** One stored turn. A Producer turn is pending until its job run answers it,
 *  then carries the lineup it leaves and what changed. */
export interface RefineTurn {
  id: string;
  role: "owner" | "producer";
  text: string;
  state: "pending" | "done" | "failed";
  error: string | null;
  base?: { album_ids: string[]; opener: string | null; closer: string | null };
  album_ids?: string[];
  opener?: string | null;
  closer?: string | null;
  changes?: RefineChange[];
  seconds?: number;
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
 *  on the one before it while that is unused, so follow them back to it. */
function latestRevision(turns: RefineTurn[], order: string[]) {
  const done = turns.filter((t) => t.role === "producer" && t.state === "done" && t.album_ids);
  for (let i = done.length - 1; i >= 0; i--) {
    if (done[i].base?.album_ids.join() === order.join()) return done[done.length - 1];
    if (done[i].base?.album_ids.join() !== done[i - 1]?.album_ids?.join()) return undefined;
  }
  return undefined;
}

/** The open session's conversation with the Producer, kept on the server so it
 *  survives a reload or another device, and a reply still coming shows up when
 *  the owner comes back. It fills its container and assumes no column or width. */
export function Refine({
  sessionId,
  order,
  apply,
  ref,
}: {
  sessionId: string;
  order: string[];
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
    // Check back while the Producer is answering.
    refetchInterval: (q) => (q.state.data?.turns.some((t) => t.state === "pending") ? 1500 : false),
  });
  const [message, setMessage] = useState("");
  const turns = query.data?.turns ?? [];
  const waiting = turns.some((t) => t.state === "pending");
  const draft = latestRevision(turns, order);
  const changed = draft && draft.album_ids?.join() !== order.join();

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
  if (!order.length) return null;

  return (
    <div className="refine">
      {turns.length > 0 && (
        <ol className="turns" aria-live="polite">
          {turns.map((t) => (
            <li key={t.id} data-role={t.role} data-state={t.state}>
              <p>{t.state === "pending" ? "Thinking…" : t.text}</p>
              {!!t.changes?.length && (
                <>
                  <h4>Changes</h4>
                  <ul>
                    {t.changes.map((c) => {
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
            </li>
          ))}
        </ol>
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
          aria-label="Message the Producer"
          onChange={(e) => setMessage(e.target.value)}
        />
        <button type="submit" className="btn primary" disabled={busy || waiting || !message.trim()}>
          {waiting ? "Thinking" : "Send"}
        </button>
        {turns.length > 0 && (
          <button type="button" className="btn" disabled={busy || waiting} onClick={startOver}>
            Start over
          </button>
        )}
      </form>
      {changed && draft?.album_ids && (
        <div className="draft-acts">
          <span className="hint">
            {draft.album_ids.length} albums · {fmtHM(draft.seconds ?? 0)}
          </span>
          <button
            type="button"
            className="btn primary"
            disabled={busy}
            onClick={() =>
              draft.album_ids && apply(draft.album_ids, draft.opener ?? null, draft.closer ?? null)
            }
          >
            Use this lineup
          </button>
        </div>
      )}
    </div>
  );
}
