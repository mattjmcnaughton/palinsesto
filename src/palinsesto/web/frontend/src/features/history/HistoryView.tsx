import { useState } from "react";
import { Cover } from "../../components/Cover";
import {
  type Desk,
  type SpinSession,
  artistNames,
  dayLabel,
  fmtClock,
  fmtDur,
  genreColor,
  genreName,
  laneName,
  rated,
  sessionSeconds,
  sessionTitle,
  shortDate,
  toRate,
} from "../../lib/desk";
import { useStore } from "../../lib/store";
import { AgainKeys, StarKeys, useRatings } from "./Rating";
import { Stats } from "./Stats";
import { ToRate } from "./ToRate";

const MARK_GROUPS = [
  ["favourite", "Favourite"],
  ["blocked", "Blocked"],
] as const;

/** The marked artists, Favourite then Blocked, each newest mark first. */
export function markedArtists(desk: Desk) {
  const all = Object.values(desk.artists);
  return MARK_GROUPS.map(([mark, label]) => ({
    mark,
    label,
    list: all
      .filter((x) => x.mark === mark)
      .sort(
        (x, y) =>
          (y.marked_on ?? "").localeCompare(x.marked_on ?? "") || x.name.localeCompare(y.name),
      ),
  }));
}

/** Closed sessions with their stars and notes: what is still to rate first,
 *  then every past session, with the stats and marked artists beside them. */
export function HistoryView({ today }: { today: string }) {
  const { desk, act } = useStore();
  const ratings = useRatings();
  // The sessions waiting to be rated when the screen opens stay under To rate
  // while it is open, so a session does not jump away at its last rating.
  const [rating] = useState(
    () =>
      new Set(
        toRate(desk, today)
          .sessions.filter((g) => g.items.some((x) => !rated(x)))
          .map((g) => g.session.id),
      ),
  );
  const waiting = toRate(desk, today).sessions.filter((g) => rating.has(g.session.id));
  const past = desk.spin_sessions.filter((s) => s.closed && !rating.has(s.id)).reverse();
  const [open, setOpen] = useState<string | null>(
    past.find((s) => s.entries.some((e) => !rated(e)))?.id ?? past[0]?.id ?? null,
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
          const starred = s.entries.filter((e) => e.stars !== null).length;
          const missed = s.entries.filter((e) => e.missed).length;
          const unrated = s.entries.length - starred - missed;
          return (
            <div key={s.id}>
              <button
                type="button"
                className="wk"
                aria-expanded={isOpen}
                onClick={() => setOpen(isOpen ? null : s.id)}
              >
                <span className="w">{sessionTitle(desk, s)}</span>
                <span className="dim">{dayLabel(s.starts_on)}</span>
                <span className="mono">{fmtClock(sessionSeconds(desk, s))}</span>
                <span>{s.entries.length} albums</span>
                {strip(s)}
                <span className="vc">
                  {starred > 0 && <span>{starred} rated</span>}
                  {missed > 0 && <span>{missed} missed</span>}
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
                        <StarKeys
                          compact
                          title={a.title}
                          value={ratings.shown(entryPath(s, a.id), e)}
                          onRate={(next) => void ratings.rate(entryPath(s, a.id), next)}
                        />
                        <AgainKeys compact albumId={a.id} />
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
        {markedArtists(desk).map((g) => (
          <div key={g.mark}>
            <h3>
              {g.label}
              <span>{g.list.length}</span>
            </h3>
            {g.list.map((x) => (
              <div key={x.id} className="ra marked-artist">
                <span>{x.name}</span>
                <span>
                  {x.marked_on && dayLabel(x.marked_on)}
                  <button
                    type="button"
                    className="link"
                    aria-label={`Clear ${x.name}`}
                    onClick={() => act("PUT", `/artists/${x.id}/mark`, { mark: null })}
                  >
                    Clear
                  </button>
                </span>
              </div>
            ))}
          </div>
        ))}
      </section>
    </main>
  );
}
