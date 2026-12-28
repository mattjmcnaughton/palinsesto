import { ChevronLeft, ChevronRight, ListMusic } from "lucide-react";
import { useId, useState } from "react";
import { Cover } from "../../components/Cover";
import {
  type SpinSession,
  artistNames,
  dayLabel,
  fmtDur,
  fmtHM,
  laneName,
  openSession,
  sessionSeconds,
  sessionTitle,
  stepDay,
} from "../../lib/desk";
import { useStore } from "../../lib/store";
import { SessionArtwork } from "./SessionArtwork";
import { Tune } from "./Tune";

/** The Session screen's address for a day; the open session's is the screen's own. */
const dayHref = (open: string, day: string) => (day === open ? "#/" : `#/?day=${day}`);

/** The arrows beside a session's title: back through the closed sessions'
 *  days, forward to the open session and the days ahead. */
export function DayNav({ day, today }: { day: string; today: string }) {
  const { desk } = useStore();
  const open = openSession(desk).starts_on;
  const arrow = (by: -1 | 1) => {
    const to = stepDay(desk, day, by, today);
    const Icon = by < 0 ? ChevronLeft : ChevronRight;
    const label = `${by < 0 ? "Previous" : "Next"} day`;
    // A missing arrow keeps its place, so the other doesn't move.
    return to ? (
      <a href={dayHref(open, to)} aria-label={`${label}, ${dayLabel(to)}`}>
        <Icon />
      </a>
    ) : (
      <span aria-hidden="true" />
    );
  };
  return (
    <nav className="day-nav" aria-label="Days">
      {arrow(-1)}
      {arrow(1)}
    </nav>
  );
}

function Title({ title, day, today }: { title: string; day: string; today: string }) {
  return (
    <div className="day-title">
      <h1 className={title.length > 24 ? "long" : undefined}>{title}</h1>
      <DayNav day={day} today={today} />
    </div>
  );
}

/** A closed session, as it played: its lineup, name and whether it was sent.
 *  One closed unsent is in no History, so it has nothing to rate. */
export function PastSession({ session: s, today }: { session: SpinSession; today: string }) {
  const { desk } = useStore();
  const albums = s.entries.flatMap((e) => desk.albums[e.album_id] ?? []);
  const tracks = albums.reduce((t, a) => t + a.tracks, 0);
  return (
    <main className="spin">
      <section className="poster">
        <SessionArtwork sessionKey={s.starts_on} />
        <Title title={sessionTitle(desk, s)} day={s.starts_on} today={today} />
        <div className="totals">
          <span>{dayLabel(s.starts_on)}</span> <b />
          <span>
            {albums.length} {albums.length === 1 ? "album" : "albums"}
          </span>{" "}
          <b />
          <span>
            {tracks} {tracks === 1 ? "track" : "tracks"}
          </span>{" "}
          <b /> <span>{fmtHM(sessionSeconds(desk, s))}</span>
          <span className={s.sent ? "sent-tag" : "sent-tag unsent"}>
            {s.sent ? "Sent" : "Not sent"}
          </span>
        </div>
        {s.brief && <p className="day-brief">{s.brief}</p>}
      </section>
      <section className="day-lineup">
        <div className="tools">
          <h2>
            <ListMusic />
            Lineup
          </h2>
        </div>
        {!albums.length && <p className="blank">No albums.</p>}
        {s.entries.map((e, i) => {
          const a = desk.albums[e.album_id];
          if (!a) return null;
          return (
            <div key={a.id} className="lineup-row">
              <span className="position">{String(i + 1).padStart(2, "0")}</span>
              <Cover album={a} />
              <span className="credit">
                <strong>{a.title}</strong>
                <span>{artistNames(desk, a)}</span>
                <em className="reason">
                  <b>{laneName(e.lane)}</b>
                  {e.missed ? " · Missed" : e.stars ? ` · ${"★".repeat(e.stars)}` : ""}
                </em>
              </span>
              <span className="duration">{fmtDur(a.seconds)}</span>
            </div>
          );
        })}
        {s.played && (
          <p>
            <a className="btn" href="#/history">
              Rate in History
            </a>
          </p>
        )}
      </section>
    </main>
  );
}

/** A day after the open session's: its brief, written ahead for the
 *  session that opens on it. */
export function UpcomingSession({ day, today }: { day: string; today: string }) {
  const { desk, act } = useStore();
  const ahead = desk.upcoming_sessions.find((u) => u.starts_on === day);
  const stored = ahead?.brief ?? "";
  const [draft, setDraft] = useState(stored);
  const id = useId();
  const title = sessionTitle(desk, { starts_on: day, sent: null });
  const save = () => {
    const brief = draft.split(/\s+/).filter(Boolean).join(" ");
    setDraft(brief);
    if (brief !== stored)
      void act(
        "PUT",
        `/upcoming-sessions/${day}`,
        { brief },
        brief ? "Brief set." : "Brief cleared.",
      );
  };
  return (
    <main className="spin">
      <section className="poster">
        <SessionArtwork sessionKey={day} />
        <Title title={title} day={day} today={today} />
        <div className="totals">
          <span>{dayLabel(day)}</span>
        </div>
        <form
          className="brief"
          onSubmit={(e) => {
            e.preventDefault();
            e.currentTarget.querySelector("input")?.blur();
          }}
        >
          <label htmlFor={id}>Brief</label>
          <input
            id={id}
            value={draft}
            maxLength={200}
            enterKeyHint="done"
            autoComplete="off"
            placeholder="Such as long drives, nothing after 1990"
            onChange={(e) => setDraft(e.target.value)}
            onBlur={save}
          />
        </form>
      </section>
      <section className="day-lineup">
        <div className="tools">
          <h2>
            <ListMusic />
            Lineup
          </h2>
          <Tune day={day} />
        </div>
        <p className="blank">No lineup yet.</p>
      </section>
    </main>
  );
}
