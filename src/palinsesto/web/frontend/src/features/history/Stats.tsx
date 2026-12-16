import { useState } from "react";
import {
  type Desk,
  type Tally,
  artistNames,
  genreColor,
  laneName,
  shortDate,
} from "../../lib/desk";
import "./stats.css";

const pct = (n: number, of: number) => (of ? Math.round((n * 100) / of) : 0);
/** Five stars down to one: indexes into Tally.stars. */
const DOWN = [4, 3, 2, 1, 0] as const;
/** Albums with 4 or 5 stars. */
const high = (t: Tally) => t.stars[3] + t.stars[4];

/** 5 to 1 stars and unrated as one bar, widths by count. */
function Bar({ t, label }: { t: Tally; label: string }) {
  return (
    <span
      className="stats-bar"
      role="img"
      aria-label={`${label}: ${DOWN.map((i) => `${t.stars[i]} at ${i + 1}`).join(", ")}, ${t.unrated} unrated`}
    >
      {DOWN.map((i) =>
        t.stars[i] ? <i key={i} className={`s${i + 1}`} style={{ flex: t.stars[i] }} /> : null,
      )}
      {t.unrated ? <i className="unrated" style={{ flex: t.unrated }} /> : null}
    </span>
  );
}

/** Twelve weeks of stars: First plays at 4 or more, stars by lane, how often
 *  each rule was met, what is wearing out, and five-star albums due back. */
export function Stats({ desk }: { desk: Desk }) {
  const b = desk.stats;
  const [allDue, setAllDue] = useState(false);
  const first = b.lanes.find((l) => l.lane === "first_play");
  const firstRated = first ? first.plays - first.unrated : 0;
  const dueNow = b.five_stars_due.filter((g) => g.due_in <= 0).length;
  const due = allDue ? b.five_stars_due : b.five_stars_due.slice(0, 6);

  if (!b.played) return <p className="hint pad">Nothing played in these weeks.</p>;

  return (
    <div className="stats-pane">
      <p className="stats-window">
        Last {b.window_weeks} weeks, from {shortDate(b.starts_on)}: {b.closed_sessions}{" "}
        {b.closed_sessions === 1 ? "session" : "sessions"}, {b.rated} of {b.played} albums rated.
      </p>
      <div className="stats">
        <div>
          <b>{first ? `${pct(high(first), firstRated)}%` : "None"}</b>
          <span>First plays at 4+</span>
        </div>
        <div>
          <b>{pct(b.rated, b.played)}%</b>
          <span>rated</span>
        </div>
        <div>
          <b>{dueNow}</b>
          <span>Five stars due now</span>
        </div>
      </div>

      <h3>
        First plays<span>{first?.plays ?? 0}</span>
      </h3>
      {first ? (
        <p className="stats-line">
          {high(first)} of {firstRated} rated got 4 or 5 stars
          {first.unrated ? `, ${first.unrated} still unrated` : ""}.
        </p>
      ) : (
        <p className="stats-line dim">No First plays in these weeks.</p>
      )}

      <h3>Stars by lane</h3>
      <div className="stats-lanes">
        {b.lanes.map((l) => (
          <div key={l.lane} className="stats-lane">
            <span>{laneName(l.lane)}</span>
            <Bar t={l} label={laneName(l.lane)} />
            <span className="mono dim">{l.plays}</span>
          </div>
        ))}
        <p className="stats-key">
          {DOWN.map((i) => (
            <span key={i}>
              <i className={`s${i + 1}`} />
              {i === 4 ? "5 stars" : i + 1}
            </span>
          ))}
          <span>
            <i className="unrated" />
            Unrated
          </span>
        </p>
      </div>

      <h3>
        Limits<span>sessions met</span>
      </h3>
      {b.rules.map((p) => (
        <div key={p.id} className="ra stats-rule">
          <span>
            {p.label}
            {p.average !== null && <em> {p.average} a session</em>}
          </span>
          <span className={p.met < p.sessions ? "stats-miss" : ""}>
            {p.met} of {p.sessions}
          </span>
        </div>
      ))}

      <h3>
        Wearing out<span>{b.worn_artists.length + b.worn_genres.length}</span>
      </h3>
      {b.worn_artists.map((a) => (
        <div key={a.id} className="ra">
          <span>{a.name}</span>
          <span>
            {a.plays} plays, stars {a.stars.join(", ")}
          </span>
        </div>
      ))}
      {b.worn_genres.map((g) => (
        <div key={g.genre} className="ra">
          <span>
            <i className="stats-dot" style={{ background: genreColor(g.genre) }} />
            {g.name}
          </span>
          <span>
            4 or 5 stars {g.before}% then {g.after}%
          </span>
        </div>
      ))}
      {!b.worn_artists.length && !b.worn_genres.length && (
        <p className="stats-line dim">Nothing is wearing out.</p>
      )}

      <h3>
        Five stars due back<span>{b.five_stars_due.length}</span>
      </h3>
      {due.map((g) => {
        const a = desk.albums[g.album_id];
        return (
          <a key={g.album_id} className="ra stats-due-back" href={`#/library/${g.album_id}`}>
            <span>
              {artistNames(desk, a)}
              <em>{a.title}</em>
            </span>
            <span className={g.due_in <= 0 ? "stats-due" : ""}>
              {g.due_in <= 0
                ? `Due now, last played ${g.off} weeks ago`
                : `In ${g.due_in} ${g.due_in === 1 ? "week" : "weeks"}`}
            </span>
          </a>
        );
      })}
      {b.five_stars_due.length > due.length && (
        <button type="button" className="link stats-more" onClick={() => setAllDue(true)}>
          Show all {b.five_stars_due.length}
        </button>
      )}
      {!b.five_stars_due.length && <p className="stats-line dim">None in the next 4 weeks.</p>}
    </div>
  );
}
