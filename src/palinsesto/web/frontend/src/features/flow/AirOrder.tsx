import { useState } from "react";
import { type Check, type SequenceDraft, artistNames, genreColor, genreName } from "../../lib/desk";
import { useStore } from "../../lib/store";
import "./flow.css";

/** Flow checks, the opener and closer pins, and Sequence, for one air order:
 *  the open week's log or a daily mix. `apply` saves an order with its pins. */
export function AirOrder({
  order,
  opener,
  closer,
  checks,
  apply,
  log = false,
}: {
  order: string[];
  opener: string | null;
  closer: string | null;
  checks: Check[];
  apply: (order: string[], opener: string | null, closer: string | null) => Promise<boolean>;
  /** The open week's log, whose Features Sequence keeps together. */
  log?: boolean;
}) {
  const { desk, call, busy } = useStore();
  const [draft, setDraft] = useState<SequenceDraft | null>(null);
  const [drafting, setDrafting] = useState(false);
  // A draft for other albums (the order changed since) no longer applies.
  const albums = [...order].sort().join();
  const current =
    draft &&
    draft.steps
      .map((s) => s.album_id)
      .sort()
      .join() === albums
      ? draft
      : null;
  const title = (id: string) => desk.albums[id]?.title ?? "Unknown";
  const pin = (slot: "opener" | "closer", id: string) => {
    const value = id || null;
    const next = { opener, closer, [slot]: value };
    if (slot === "opener" && value === closer) next.closer = null;
    if (slot === "closer" && value === opener) next.opener = null;
    void apply(order, next.opener, next.closer);
  };
  const sequence = async () => {
    setDrafting(true);
    const found = await call<SequenceDraft>("POST", "/sequence", {
      album_ids: order,
      opener,
      closer,
      log,
    });
    setDrafting(false);
    if (found) setDraft(found);
  };
  if (!order.length) return null;
  return (
    <div className="air-order">
      <h3>Air order</h3>
      {checks.map((c) => (
        <div key={c.id} className={`pol${c.ok ? "" : " miss"}`}>
          <span className={`lamp ${c.ok ? "on" : "air"}`} />
          <span>{c.label}</span>
          <span className="v">{c.value}</span>
        </div>
      ))}
      <div className="pins">
        {(["opener", "closer"] as const).map((slot) => (
          <label key={slot}>
            <span>{slot === "opener" ? "Opener" : "Closer"}</span>
            <select
              value={(slot === "opener" ? opener : closer) ?? ""}
              disabled={busy}
              onChange={(e) => pin(slot, e.target.value)}
            >
              <option value="">Not pinned</option>
              {order.map((id) => (
                <option key={id} value={id}>
                  {title(id)}
                </option>
              ))}
            </select>
          </label>
        ))}
      </div>
      <button
        type="button"
        className="btn sequence"
        disabled={busy || order.length < 2 || order.length > 40}
        title="The Producer drafts an order with a reason for each segue. One short request on your key."
        onClick={sequence}
      >
        {drafting ? "Sequencing" : "Sequence"}
      </button>
      {order.length > 40 && <p className="hint">Sequence handles up to 40 albums.</p>}
      {current && (
        <div className="draft" aria-live="polite">
          <p className="hint">
            {current.note ?? "Drafted by the Producer. Energy is its estimate, 1 to 5."}
          </p>
          <ol>
            {current.steps.map((s) => {
              const a = desk.albums[s.album_id];
              if (!a) return null;
              return (
                <li key={s.album_id}>
                  {s.segue && <p className="segue">{s.segue}</p>}
                  <div className="step">
                    <i
                      className="dot"
                      style={{ background: genreColor(a.genre) }}
                      title={genreName(a.genre)}
                    />
                    <span className="t">
                      {a.title}
                      <em>{artistNames(desk, a)}</em>
                    </span>
                    {s.energy != null && (
                      <span className="energy" role="img" aria-label={`Energy ${s.energy} of 5`}>
                        {Array.from({ length: 5 }, (_, i) => (
                          // biome-ignore lint/suspicious/noArrayIndexKey: fixed meter segments
                          <b key={i} className={i < (s.energy ?? 0) ? "on" : ""} />
                        ))}
                      </span>
                    )}
                  </div>
                </li>
              );
            })}
          </ol>
          <div className="draft-acts">
            <button
              type="button"
              className="btn primary"
              disabled={busy}
              onClick={async () => {
                const ids = current.steps.map((s) => s.album_id);
                if (await apply(ids, current.opener, current.closer)) setDraft(null);
              }}
            >
              Use this order
            </button>
            <button type="button" className="btn" onClick={() => setDraft(null)}>
              Discard
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
