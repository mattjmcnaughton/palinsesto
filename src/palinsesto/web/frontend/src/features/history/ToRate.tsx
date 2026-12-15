import { useRef, useState } from "react";
import { Cover } from "../../components/Cover";
import {
  type RateItem,
  VERDICTS,
  type Verdict,
  type ToRate as Waiting,
  artistNames,
  dayLabel,
  fmtDur,
  genreColor,
  genreName,
  laneName,
  sessionTitle,
} from "../../lib/desk";
import { useStore } from "../../lib/store";
import "./to-rate.css";

/** Played albums waiting on a verdict: a card each, with verdict keys and a note. */
export function ToRate({ sessions }: { sessions: Waiting["sessions"] }) {
  const { desk, act } = useStore();
  // Show a tapped key at once; the desk the write returns confirms it. Each tap
  // gets a number, so an earlier tap's answer leaves a later one showing.
  const [pending, setPending] = useState<Record<string, { verdict: Verdict | null; tap: number }>>(
    {},
  );
  const taps = useRef(0);
  const shown = (x: RateItem) => (x.path in pending ? pending[x.path].verdict : x.verdict);
  const items = sessions.flatMap((g) => g.items);
  const unrated = items.filter((x) => !shown(x)).length;

  const rate = async (x: RateItem, v: Verdict) => {
    const next = shown(x) === v ? null : v;
    const tap = ++taps.current;
    setPending((p) => ({ ...p, [x.path]: { verdict: next, tap } }));
    await act("PATCH", x.path, next ? { verdict: next } : { clear_verdict: true });
    setPending((p) => {
      if (p[x.path]?.tap !== tap) return p;
      const { [x.path]: _, ...rest } = p;
      return rest;
    });
  };

  const card = (x: RateItem) => {
    const a = desk.albums[x.album_id];
    const v = shown(x);
    return (
      <article key={x.path} className="rate-card" data-verdict={v ?? "none"}>
        <Cover album={a} className="rate-cover" />
        <div className="rate-what">
          <a className="t" href={`#/library/${a.id}`}>
            <span>{artistNames(desk, a)}</span>
            <em>{a.title}</em>
          </a>
          <span className="rate-meta">
            <i className="dot" style={{ background: genreColor(a.genre) }} />
            {genreName(a.genre)}, {fmtDur(a.seconds)}, {laneName(x.lane)}
          </span>
          {x.reason && <span className="rate-reason">{x.reason}</span>}
        </div>
        <fieldset className="rate-keys" aria-label={`Verdict on ${a.title}`}>
          {VERDICTS.map(([key, label]) => (
            <button
              type="button"
              key={key}
              className={key}
              aria-pressed={v === key}
              onClick={() => void rate(x, key)}
            >
              {label}
            </button>
          ))}
        </fieldset>
        <input
          className="rate-note"
          defaultValue={x.note}
          placeholder="Add a note"
          aria-label={`Note on ${a.title}`}
          enterKeyHint="done"
          onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
          onBlur={(e) => {
            if (e.target.value !== x.note) void act("PATCH", x.path, { note: e.target.value });
          }}
        />
      </article>
    );
  };

  return (
    <section className="to-rate" aria-labelledby="to-rate-h">
      <div className="rate-head">
        <h3 id="to-rate-h">To rate</h3>
        <p>{unrated ? `${unrated} of ${items.length}` : "All rated"}</p>
        <progress
          className="rate-progress"
          aria-label="Rated"
          max={items.length}
          value={items.length - unrated}
        />
      </div>
      {sessions.map(({ session, items }) => (
        <div key={session.id} className="rate-group">
          <h4>
            {sessionTitle(session)}
            <span>{dayLabel(session.starts_on)}</span>
          </h4>
          <div className="rate-cards">{items.map(card)}</div>
        </div>
      ))}
    </section>
  );
}
