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
import { type Lineup, type Revision, sameLineup } from "./revision";
import "./refine.css";

const SIGN = { added: "+", removed: "−", moved: "↕" } as const;

/** What a reply changed, without albums that only shifted along with others. */
const shown = (changes?: RefineChange[]) =>
  (changes ?? []).filter((c) => c.change !== "moved" || c.why);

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
  pinned?: string[];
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

/** The open session's Refine conversation. The lineup reads it too, to show
 *  a revision's albums in place; `enabled` false still gives what was read. */
export function useRefineTalk(sessionId: string, enabled = true) {
  const { workspaceId } = useStore();
  return useQuery({
    queryKey: refineKey(workspaceId, sessionId),
    queryFn: () =>
      fetchJson<RefineConversation>(`/api/workspaces/${workspaceId}/spin-session/refine`),
    enabled,
    // Check back while the Maestro is answering.
    refetchInterval: (q) => (q.state.data?.turns.some((t) => t.state === "pending") ? 1500 : false),
  });
}

/** The open session's conversation with the Maestro, kept on the server so it
 *  survives a reload or another device, and a reply still coming shows up when
 *  the owner comes back. It fills its container and assumes no column or width.
 *  `draft` is the revision the lineup shows too; `undo`, when set, takes back
 *  the revision just applied from either place. */
export function Refine({
  sessionId,
  lineup,
  draft,
  apply,
  undo,
  ref,
}: {
  sessionId: string;
  lineup: Lineup;
  draft?: Revision;
  apply: (next: Lineup) => Promise<boolean>;
  undo?: () => void;
  ref?: Ref<RefineHandle>;
}) {
  const { desk, workspaceId, call, busy } = useStore();
  const client = useQueryClient();
  const key = refineKey(workspaceId, sessionId);
  const query = useRefineTalk(sessionId);
  const [message, setMessage] = useState("");
  const turns = query.data?.turns ?? [];
  const waiting = turns.some((t) => t.state === "pending");
  // A reply still coming revises this draft, so it waits for that.
  const changed = draft && !waiting && !sameLineup(draft, lineup);
  const undoable = !changed && !waiting && undo;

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
            onClick={() => void apply(draft)}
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
          <button type="button" className="btn" disabled={busy} onClick={undo}>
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
