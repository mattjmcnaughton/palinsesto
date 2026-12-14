import { Sparkles } from "lucide-react";
import { type Ref, useImperativeHandle, useState } from "react";
import { type RefineChange, type RefineDraft, artistNames, fmtHM } from "../../lib/desk";
import { useStore } from "../../lib/store";
import "./refine.css";

const SIGN = { added: "+", removed: "−", moved: "↕" } as const;

interface Turn {
  role: "owner" | "producer";
  text: string;
  changes?: RefineChange[];
}

/** Sends a message as the owner's next turn, opening Refine if it is closed,
 *  such as "Why is X here?" from a button on a lineup row. */
export interface RefineHandle {
  ask: (text: string) => void;
}

/** A conversation with the Producer about a lineup: it revises the lineup or
 *  says why an album is there, and the owner uses or discards the result.
 *  It fills its container and assumes no column or width. */
export function Refine({
  order,
  opener,
  closer,
  apply,
  ref,
}: {
  order: string[];
  opener: string | null;
  closer: string | null;
  apply: (order: string[], opener: string | null, closer: string | null) => Promise<boolean>;
  ref?: Ref<RefineHandle>;
}) {
  const { desk, call, busy } = useStore();
  const [open, setOpen] = useState(false);
  const [message, setMessage] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState<RefineDraft | null>(null);
  const [spent, setSpent] = useState(0);
  const [asking, setAsking] = useState(false);
  // The lineup the conversation started from; an edit elsewhere ends the draft.
  const [base, setBase] = useState("");
  const current = draft && base === order.join() ? draft : null;
  const changed = current && current.album_ids.join() !== order.join();
  const title = (id: string) => desk.albums[id]?.title ?? "an album";
  useImperativeHandle(ref, () => ({
    ask: (text: string) => {
      setOpen(true);
      if (!busy && text.trim()) void send(text.trim());
    },
  }));
  if (!order.length) return null;

  function close() {
    setOpen(false);
    setTurns([]);
    setDraft(null);
    setSpent(0);
    setMessage("");
  }
  async function send(text: string) {
    const working = current ?? { album_ids: order, opener, closer };
    setAsking(true);
    const found = await call<RefineDraft>("POST", "/refine", {
      album_ids: working.album_ids,
      opener: working.opener,
      closer: working.closer,
      // The Producer's turns carry what they changed, so it remembers why.
      history: turns.map((t) => ({
        role: t.role,
        text: [
          t.text,
          ...(t.changes ?? []).map((c) => `${c.change} ${title(c.album_id)}: ${c.why ?? ""}`),
        ].join(" "),
      })),
      message: text,
    });
    setAsking(false);
    if (!found) return;
    setTurns([
      ...turns,
      { role: "owner", text },
      { role: "producer", text: found.reply, changes: found.changes },
    ]);
    setSpent(spent + (found.cost_usd ?? 0));
    setBase(order.join());
    setDraft(found);
    setMessage("");
  }
  if (!open)
    return (
      <div className="refine">
        <button type="button" className="btn" disabled={busy} onClick={() => setOpen(true)}>
          <Sparkles /> Refine
        </button>
      </div>
    );
  return (
    <div className="refine">
      {turns.length > 0 && (
        <ol className="turns" aria-live="polite">
          {turns.map((t, i) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: turns only grow
            <li key={i} data-role={t.role}>
              <p>{t.text}</p>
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
          // biome-ignore lint/a11y/noAutofocus: opened on purpose to type
          autoFocus
          value={message}
          maxLength={300}
          placeholder={
            turns.length ? "Why this one? Or what next" : "Less jazz, more energy after lunch"
          }
          aria-label="Message the Producer"
          onChange={(e) => setMessage(e.target.value)}
        />
        <button type="submit" className="btn primary" disabled={busy || !message.trim()}>
          {asking ? "Thinking" : "Send"}
        </button>
        <button type="button" className="btn" onClick={close}>
          {changed ? "Discard" : "Close"}
        </button>
      </form>
      {(changed || spent > 0) && (
        <div className="draft-acts">
          {changed && (
            <>
              <span className="hint">
                {current.album_ids.length} albums · {fmtHM(current.seconds)}
              </span>
              <button
                type="button"
                className="btn primary"
                disabled={busy}
                onClick={async () => {
                  if (await apply(current.album_ids, current.opener, current.closer)) close();
                }}
              >
                Use this lineup
              </button>
            </>
          )}
          {spent > 0 && <span className="hint cost">${spent.toFixed(4)}</span>}
        </div>
      )}
    </div>
  );
}
