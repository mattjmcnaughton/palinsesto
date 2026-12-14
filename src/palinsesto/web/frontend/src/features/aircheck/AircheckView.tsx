import { useState } from "react";
import { Cover } from "../../components/Cover";
import {
  type AirItem,
  VERDICTS,
  type Verdict,
  aircheck,
  artistNames,
  fmtDur,
  genreColor,
  genreName,
  laneName,
  shortDate,
  weekNumber,
  weekRange,
} from "../../lib/desk";
import { useStore } from "../../lib/store";
import "./aircheck.css";

const DAY = new Intl.DateTimeFormat("en-GB", { weekday: "long" });
const weekday = (iso: string) => DAY.format(new Date(`${iso}T12:00:00`));

/** After a week closes: every aired album as a card with three verdict keys and a note. */
export function AircheckView({ today }: { today: string }) {
  const { desk, act } = useStore();
  const air = aircheck(desk, today);
  // Show a tapped key at once; the desk the write returns confirms it.
  const [pending, setPending] = useState<Record<string, Verdict | null>>({});
  const shown = (x: AirItem) => (x.path in pending ? pending[x.path] : x.verdict);
  const unrated = [...air.weekItems, ...air.days.flatMap((d) => d.items)].filter(
    (x) => !shown(x),
  ).length;

  const rate = async (x: AirItem, v: Verdict) => {
    const next = shown(x) === v ? null : v;
    setPending((p) => ({ ...p, [x.path]: next }));
    await act("PATCH", x.path, next ? { verdict: next } : { clear_verdict: true });
    setPending(({ [x.path]: _, ...rest }) => rest);
  };

  const card = (x: AirItem) => {
    const a = desk.albums[x.album_id];
    const v = shown(x);
    return (
      <article key={x.path} className="air-card" data-verdict={v ?? "none"}>
        <Cover album={a} className="air-cover" />
        <div className="air-what">
          <a className="t" href={`#/library/${a.id}`}>
            <span>{artistNames(desk, a)}</span>
            <em>{a.title}</em>
          </a>
          <span className="air-meta">
            <i className="dot" style={{ background: genreColor(a.genre) }} />
            {genreName(a.genre)}, {fmtDur(a.seconds)}
            {x.lane && <> · {laneName(x.lane)}</>}
          </span>
          {x.reason && <span className="air-reason">{x.reason}</span>}
        </div>
        <fieldset className="air-keys" aria-label={`Verdict on ${a.title}`}>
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
          className="air-note"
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

  const done = air.total > 0 && unrated === 0;
  return (
    <main className="v-air">
      <div className="air-head">
        <div>
          <h2>Aircheck</h2>
          <p>
            {air.total
              ? done
                ? "Every aired album is rated."
                : `${unrated} of ${air.total} still to rate`
              : "Nothing to rate yet."}
          </p>
        </div>
        {air.total > 0 && (
          <progress
            className="air-progress"
            aria-label="Rated"
            max={air.total}
            value={air.total - unrated}
          />
        )}
      </div>

      {done && (
        <p className="air-done">
          <span className="lamp on" />
          Rated. Heavy rotation comes back as Gold after {desk.policy.gold_cooldown_weeks} weeks,
          kept artists fill Recurrents, pulled artists stop appearing, and Neutral changes nothing
          else. <a href="#/log">Back to the log</a>
        </p>
      )}

      {air.week && air.weekItems.length > 0 && (
        <section className="air-group">
          <h3>
            Week {weekNumber(desk, air.week)}
            <span>{weekRange(air.week.starts_on)}</span>
          </h3>
          <div className="air-cards">{air.weekItems.map(card)}</div>
        </section>
      )}
      {air.days.map((d) => (
        <section key={d.day} className="air-group">
          <h3>
            {weekday(d.day)}'s mix
            <span>{shortDate(d.day)}</span>
          </h3>
          <div className="air-cards">{d.items.map(card)}</div>
        </section>
      ))}
      {!air.total && (
        <p className="air-empty">
          Close a week from the log, or send a daily mix, and what aired lands here for a verdict.
        </p>
      )}
    </main>
  );
}
