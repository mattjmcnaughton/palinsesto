import { Cover } from "../../components/Cover";
import {
  type RateItem,
  type ToRate as Waiting,
  artistNames,
  dayLabel,
  fmtDur,
  genreColor,
  genreName,
  laneName,
  rated,
  sessionTitle,
} from "../../lib/desk";
import { useStore } from "../../lib/store";
import { AgainKeys, ArtistMarks, StarKeys, useRatings } from "./Rating";
import "./to-rate.css";

/** Played albums waiting to be rated: a card each, with stars, Missed, the
 *  lead artist's marks and a note. */
export function ToRate({ sessions }: { sessions: Waiting["sessions"] }) {
  const { desk, act } = useStore();
  const ratings = useRatings();
  const shown = (x: RateItem) => ratings.shown(x.path, x);
  const items = sessions.flatMap((g) => g.items);
  const unrated = items.filter((x) => !rated(shown(x))).length;

  const card = (x: RateItem) => {
    const a = desk.albums[x.album_id];
    const r = shown(x);
    const lead = a.artist_ids[0];
    return (
      <article
        key={x.path}
        className="rate-card"
        data-rated={r.missed ? "missed" : r.stars ? "stars" : "none"}
      >
        <Cover album={a} className="rate-cover" />
        <div className="rate-what">
          <span className="rate-by">
            <span>{artistNames(desk, a)}</span>
            {lead && <ArtistMarks artistId={lead} />}
          </span>
          <a className="t" href={`#/library/${a.id}`}>
            {a.title}
          </a>
          <span className="rate-meta">
            <i className="dot" style={{ background: genreColor(a.genre) }} />
            {genreName(a.genre)}, {fmtDur(a.seconds)}, {laneName(x.lane)}
          </span>
          {x.reason && <span className="rate-reason">{x.reason}</span>}
        </div>
        <StarKeys title={a.title} value={r} onRate={(next) => void ratings.rate(x.path, next)} />
        <AgainKeys albumId={a.id} />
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
            {sessionTitle(desk, session)}
            <span>{dayLabel(session.starts_on)}</span>
          </h4>
          <div className="rate-cards">{items.map(card)}</div>
        </div>
      ))}
    </section>
  );
}
