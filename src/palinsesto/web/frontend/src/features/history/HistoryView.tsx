import { useState } from "react";
import { Cover } from "../../components/Cover";
import {
  type Desk,
  type SpinSession,
  VERDICTS,
  type Verdict,
  artistNames,
  dayLabel,
  fmtClock,
  fmtDur,
  genreColor,
  genreName,
  laneName,
  sessionSeconds,
  sessionTitle,
  shortDate,
  toRate,
} from "../../lib/desk";
import { useStore } from "../../lib/store";
import { Stats } from "./Stats";
import { ToRate } from "./ToRate";

/** Artists by the latest verdict on any of their albums in a closed session.
 *  Neutral says nothing about the artist. */
export function artistsByVerdict(desk: Desk) {
  const verdicts = desk.spin_sessions
    .filter((s) => s.closed)
    .flatMap((s) =>
      s.entries.map((e) => ({
        when: s.starts_on,
        album: e.album_id,
        verdict: e.verdict,
        label: s.name || dayLabel(s.starts_on),
      })),
    )
    .sort((a, b) => a.when.localeCompare(b.when));
  const latest: Record<string, { verdict: Verdict; when: string; label: string }> = {};
  for (const m of verdicts) {
    if (!m.verdict || m.verdict === "neutral") continue;
    for (const id of desk.albums[m.album]?.artist_ids ?? [])
      latest[id] = { verdict: m.verdict, when: m.when, label: m.label };
  }
  return VERDICTS.filter(([v]) => v !== "neutral").map(([v, label]) => ({
    v,
    label,
    list: Object.entries(latest)
      .filter(([, m]) => m.verdict === v)
      .map(([id, m]) => ({ id, name: desk.artists[id]?.name ?? id, when: m.when, label: m.label }))
      .sort((a, b) => b.when.localeCompare(a.when) || a.name.localeCompare(b.name)),
  }));
}

const TALLY = [
  ["favourite", "favourite"],
  ["keep", "kept"],
  ["neutral", "neutral"],
  ["not_for_me", "not for me"],
] as const;

/** Closed sessions with their verdicts and notes: what still wants a verdict
 *  first, then every past session, with the stats beside them. */
export function HistoryView({ today }: { today: string }) {
  const { desk, act } = useStore();
  // The sessions waiting on a verdict when the screen opens stay under To rate
  // while it is open, so a session does not jump away at its last verdict.
  const [rating] = useState(
    () =>
      new Set(
        toRate(desk, today)
          .sessions.filter((g) => g.items.some((x) => !x.verdict))
          .map((g) => g.session.id),
      ),
  );
  const waiting = toRate(desk, today).sessions.filter((g) => rating.has(g.session.id));
  const past = desk.spin_sessions.filter((s) => s.closed && !rating.has(s.id)).reverse();
  const [open, setOpen] = useState<string | null>(
    past.find((s) => s.entries.some((e) => !e.verdict))?.id ?? past[0]?.id ?? null,
  );

  const strip = (s: SpinSession) => {
    const t = sessionSeconds(desk, s) || 1;
    return (
      <span className="strip">
        {s.entries.map((e) => {
          const a = desk.albums[e.album_id];
          return a ? (
            <i key={e.album_id} style={{ flex: a.seconds / t, background: genreColor(a.genre) }} />
          ) : null;
        })}
      </span>
    );
  };

  const entryPath = (s: SpinSession, albumId: string) =>
    `/spin-sessions/${s.id}/entries/${albumId}`;

  return (
    <main className="history">
      <section className="pane">
        <div className="ph">
          <h2>History</h2>
        </div>
        {waiting.length > 0 && <ToRate sessions={waiting} />}
        {past.length > 0 && <h3 className="past-h">Past sessions</h3>}
        {past.map((s) => {
          const isOpen = open === s.id;
          const count = (v: Verdict) => s.entries.filter((e) => e.verdict === v).length;
          const unrated = s.entries.filter((e) => !e.verdict).length;
          return (
            <div key={s.id}>
              <button
                type="button"
                className="wk"
                aria-expanded={isOpen}
                onClick={() => setOpen(isOpen ? null : s.id)}
              >
                <span className="w">{sessionTitle(s)}</span>
                <span className="dim">{dayLabel(s.starts_on)}</span>
                <span className="mono">{fmtClock(sessionSeconds(desk, s))}</span>
                <span>{s.entries.length} albums</span>
                {strip(s)}
                <span className="vc">
                  {TALLY.map(([v, word]) =>
                    count(v) > 0 ? (
                      <span key={v}>
                        {count(v)} {word}
                      </span>
                    ) : null,
                  )}
                  {unrated > 0 && <span className="unrated">{unrated} unrated</span>}
                </span>
                <span className="chev">›</span>
              </button>
              {isOpen && (
                <div className="wk-items">
                  {s.sent && <p className="sent">Sent to Spotify on {shortDate(s.sent.at)}</p>}
                  {s.entries.map((e) => {
                    const a = desk.albums[e.album_id];
                    if (!a) return null;
                    return (
                      <div key={e.album_id} className="wi">
                        <Cover album={a} className="thumb" />
                        <div className="wi-main">
                          <a className="t" href={`#/library/${a.id}`}>
                            {artistNames(desk, a)}
                            <em>{a.title}</em>
                          </a>
                          <span className="wi-meta">
                            {laneName(e.lane)}. {e.reason}
                          </span>
                          <input
                            className="note-in"
                            defaultValue={e.note}
                            placeholder="Add a note"
                            aria-label={`Note on ${a.title}`}
                            onBlur={(ev) => {
                              if (ev.target.value !== e.note)
                                void act("PATCH", entryPath(s, a.id), { note: ev.target.value });
                            }}
                          />
                        </div>
                        <i
                          className="dot"
                          style={{ background: genreColor(a.genre) }}
                          title={genreName(a.genre)}
                        />
                        <span className="mono dim">{fmtDur(a.seconds)}</span>
                        <fieldset className="vs" aria-label={`Verdict on ${a.title}`}>
                          {VERDICTS.map(([v, l]) => (
                            <button
                              type="button"
                              key={v}
                              className={v === "not_for_me" ? "not_for_me" : ""}
                              aria-pressed={e.verdict === v}
                              onClick={() =>
                                act(
                                  "PATCH",
                                  entryPath(s, a.id),
                                  e.verdict === v ? { clear_verdict: true } : { verdict: v },
                                )
                              }
                            >
                              {l}
                            </button>
                          ))}
                        </fieldset>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          );
        })}
        {!waiting.length && !past.length && <p className="empty">No past sessions yet.</p>}
      </section>

      <section className="pane stats-side">
        <div className="ph">
          <h2>Stats</h2>
        </div>
        <Stats desk={desk} />
        <h2 className="stats-artists">Artists</h2>
        {artistsByVerdict(desk).map((g) => (
          <div key={g.v}>
            <h3>
              {g.label}
              <span>{g.list.length}</span>
            </h3>
            {g.list.map((x) => (
              <div key={x.id} className="ra">
                {x.name}
                <span>{x.label}</span>
              </div>
            ))}
          </div>
        ))}
      </section>
    </main>
  );
}
