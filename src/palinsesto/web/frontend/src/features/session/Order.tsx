import { useState } from "react";
import { type Check, type SequenceDraft, artistNames, genreColor, genreName } from "../../lib/desk";
import { useStore } from "../../lib/store";
import "./order.css";

/** Order checks and Sequence for the open session's lineup; Sequence keeps
 *  each pinned album in its place. `apply` saves an order with its pins. */
export function Order({
  order,
  pinned,
  checks,
  apply,
}: {
  order: string[];
  pinned: string[];
  checks: Check[];
  apply: (order: string[], pinned: string[]) => Promise<boolean>;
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
  const sequence = async () => {
    setDrafting(true);
    const found = await call<SequenceDraft>("POST", "/sequence", {
      album_ids: order,
      pinned,
    });
    setDrafting(false);
    if (found) setDraft(found);
  };
  if (!order.length) return null;
  return (
    <div className="order">
      <h3>Order</h3>
      {checks.map((c) => (
        <div key={c.id} className={`pol${c.ok ? "" : " miss"}`}>
          <span className={`lamp ${c.ok ? "on" : "err"}`} />
          <span>{c.label}</span>
          <span className="v">{c.value}</span>
        </div>
      ))}
      <button
        type="button"
        className="btn sequence"
        disabled={busy || order.length < 2 || order.length > 40}
        title="Draft an order"
        onClick={sequence}
      >
        {drafting ? "Sequencing" : "Sequence"}
      </button>
      {order.length > 40 && <p className="hint">Sequence handles up to 40 albums.</p>}
      {current && (
        <div className="draft" aria-live="polite">
          <p className="hint">{current.note ?? "Draft. Energy 1 to 5."}</p>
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
                          // biome-ignore lint/suspicious/noArrayIndexKey: fixed energy segments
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
                if (await apply(ids, current.pinned)) setDraft(null);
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
