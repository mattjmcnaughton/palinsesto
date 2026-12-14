import { useState } from "react";
import {
  type Desk,
  type Lane,
  type Tally,
  VERDICTS,
  artistNames,
  genreColor,
  laneName,
  shortDate,
} from "../../lib/desk";
import "./ratings.css";

const verdictName = (v: string) => VERDICTS.find(([k]) => k === v)?.[1] ?? v;
const pct = (n: number, of: number) => (of ? Math.round((n * 100) / of) : 0);

/** Heavy, Keep, Neutral, Pulled and unrated as one bar, widths by count. */
function Bar({ t, label }: { t: Tally; label: string }) {
  return (
    <span
      className="rb-bar"
      role="img"
      aria-label={`${label}: ${t.heavy} heavy, ${t.keep} kept, ${t.neutral} neutral, ${t.pulled} pulled, ${t.unrated} unrated`}
    >
      {(["heavy", "keep", "neutral", "pulled", "unrated"] as const).map((k) =>
        t[k] ? <i key={k} className={k} style={{ flex: t[k] }} /> : null,
      )}
    </span>
  );
}

/** Twelve weeks of verdicts: First plays kept, burn, lane mix against the policy, Gold due. */
export function RatingsBook({ desk }: { desk: Desk }) {
  const b = desk.ratings;
  const [allGold, setAllGold] = useState(false);
  const first = b.lanes.find((l) => l.lane === "first");
  const firstRated = first ? first.plays - first.unrated : 0;
  const rows: (Tally & { lane: Lane | null })[] = [
    ...b.lanes,
    ...(b.daily.plays ? [{ ...b.daily, lane: null }] : []),
  ];
  const dueNow = b.gold_due.filter((g) => g.due_in <= 0).length;
  const gold = allGold ? b.gold_due : b.gold_due.slice(0, 6);

  if (!b.aired)
    return (
      <p className="hint pad">
        The ratings book fills in as weeks close and their aircheck is rated. It reads the last{" "}
        {b.window_weeks} weeks.
      </p>
    );

  return (
    <div className="rb">
      <p className="rb-window">
        Last {b.window_weeks} weeks, from {shortDate(b.starts_on)}: {b.closed_weeks} closed{" "}
        {b.closed_weeks === 1 ? "week" : "weeks"}, {b.rated} of {b.aired} aired albums rated.
      </p>
      <div className="stats">
        <div>
          <b>{first ? `${pct(first.heavy + first.keep, firstRated)}%` : "None"}</b>
          <span>First plays kept</span>
        </div>
        <div>
          <b>{pct(b.rated, b.aired)}%</b>
          <span>rated</span>
        </div>
        <div>
          <b>{dueNow}</b>
          <span>Gold due now</span>
        </div>
      </div>

      <h3>
        First plays<span>{first?.plays ?? 0}</span>
      </h3>
      {first ? (
        <p className="rb-line">
          {first.heavy} earned Heavy rotation and {first.keep} Keep in rotation, of {firstRated}{" "}
          rated. {first.neutral} neutral, {first.pulled} pulled
          {first.unrated ? `, ${first.unrated} still unrated` : ""}.
        </p>
      ) : (
        <p className="rb-line dim">No First plays aired in these weeks.</p>
      )}

      <h3>Verdicts by lane</h3>
      <div className="rb-lanes">
        {rows.map((l) => (
          <div key={l.lane ?? "daily"} className="rb-lane">
            <span>{l.lane ? laneName(l.lane) : "Daily mixes"}</span>
            <Bar t={l} label={l.lane ? laneName(l.lane) : "Daily mixes"} />
            <span className="mono dim">{l.plays}</span>
          </div>
        ))}
        <p className="rb-key">
          <i className="heavy" />
          Heavy <i className="keep" />
          Keep <i className="neutral" />
          Neutral <i className="pulled" />
          Pulled <i className="unrated" />
          Unrated
        </p>
      </div>

      <h3>
        Against the policy<span>weeks held</span>
      </h3>
      {b.policy.map((p) => (
        <div key={p.id} className="ra rb-rule">
          <span>
            {p.label}
            {p.average !== null && <em> {p.average} a week</em>}
          </span>
          <span className={p.met < p.weeks ? "rb-miss" : ""}>
            {p.met} of {p.weeks}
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
            {a.plays} plays: {a.verdicts.map(verdictName).join(", ")}
          </span>
        </div>
      ))}
      {b.worn_genres.map((g) => (
        <div key={g.genre} className="ra">
          <span>
            <i className="rb-dot" style={{ background: genreColor(g.genre) }} />
            {g.name}
          </span>
          <span>
            kept {g.before}% then {g.after}%
          </span>
        </div>
      ))}
      {!b.worn_artists.length && !b.worn_genres.length && (
        <p className="rb-line dim">
          Nothing is wearing out: no artist's verdicts have fallen, and no genre's Heavy or Keep
          share dropped between the two halves of these weeks.
        </p>
      )}

      <h3>
        Gold due back<span>{b.gold_due.length}</span>
      </h3>
      {gold.map((g) => {
        const a = desk.albums[g.album_id];
        return (
          <a key={g.album_id} className="ra rb-gold" href={`#/library/${g.album_id}`}>
            <span>
              {artistNames(desk, a)}
              <em>{a.title}</em>
            </span>
            <span className={g.due_in <= 0 ? "rb-due" : ""}>
              {g.due_in <= 0
                ? `Due now, off ${g.off} weeks`
                : `In ${g.due_in} ${g.due_in === 1 ? "week" : "weeks"}`}
            </span>
          </a>
        );
      })}
      {b.gold_due.length > gold.length && (
        <button type="button" className="link rb-more" onClick={() => setAllGold(true)}>
          Show all {b.gold_due.length}
        </button>
      )}
      {!b.gold_due.length && (
        <p className="rb-line dim">
          No Heavy rotation album comes off its {desk.policy.gold_cooldown_weeks}-week cooldown in
          the next 4 weeks.
        </p>
      )}
    </div>
  );
}
