import {
  ArrowDown,
  ArrowUp,
  Ban,
  ChevronLeft,
  ChevronRight,
  Disc3,
  ExternalLink,
  ListMusic,
  Plus,
  Search,
  Shuffle,
  Undo2,
  X,
} from "lucide-react";
import { useRef, useState } from "react";
import { Cover } from "../../components/Cover";
import {
  type Album,
  LANES,
  addDays,
  artistNames,
  fmtDur,
  fmtHM,
  genreName,
  spotifyLink,
} from "../../lib/desk";
import { useStore } from "../../lib/store";
import { KickDialog } from "../crate/Kick";
import { CRATE_ORDERS, orderCrate, saveCrateOrder, savedCrateOrder } from "../crate/crateOrder";
import { AirOrder } from "../flow/AirOrder";
import { MixControls } from "./MixControls";
import { Refine } from "./Refine";
import { autoFill } from "./autoFill";
import "./daily.css";

const days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const weekday = (day: string) => (new Date(`${day}T12:00:00`).getDay() + 6) % 7;

export function DailyMix({ timeZone }: { timeZone: string }) {
  const { desk, busy, act, say } = useStore();
  const today = new Date().toLocaleDateString("sv-SE", { timeZone });
  const [day, setDay] = useState(today);
  const [browsing, setBrowsing] = useState(false);
  const bench = useRef<HTMLDivElement>(null);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("");
  const [undo, setUndo] = useState<string[]>();
  const [limit, setLimit] = useState(12);
  const [order, setOrder] = useState(savedCrateOrder);
  const [seed, setSeed] = useState(Math.random);
  const [kicking, setKicking] = useState<Album | null>(null);
  const index = weekday(day);
  const dates = days.map((_, i) => addDays(day, i - index));
  const mix = desk.daily[day];
  const ids = mix?.album_ids ?? [];
  const queue = ids.map((id) => desk.albums[id]);
  const total = queue.reduce((s, a) => s + a.seconds, 0);
  const tracks = queue.reduce((s, a) => s + a.tracks, 0);
  const sent = mix?.sent;
  const synced = sent?.album_ids.join() === ids.join();
  const library = Object.values(desk.albums).filter((a) => spotifyLink(a) && !a.kicked);
  const genres = [...new Set(library.map((a) => a.genre))].sort();
  const lanes = new Map(desk.candidates.map((c) => [c.album_id, c.lane]));
  const available = library.filter((a) => !ids.includes(a.id));
  const matches = available.filter(
    (a) =>
      (!filter || `genre:${a.genre}` === filter || lanes.get(a.id) === filter) &&
      `${a.title} ${artistNames(desk, a)}`.toLowerCase().includes(query.trim().toLowerCase()),
  );
  const sorted = orderCrate(desk, matches, order, seed);
  const sortBy = (next: typeof order) => {
    setOrder(next);
    saveCrateOrder(next);
  };
  const choose = (date: string) => {
    setDay(date);
    setUndo(undefined);
  };
  function switchPanel(crate: boolean) {
    setBrowsing(crate);
    if (bench.current && bench.current.getBoundingClientRect().top < 0)
      bench.current.scrollIntoView();
  }
  async function save(next: string[]) {
    if (await act("PUT", `/daily/${day}`, { album_ids: next })) setUndo(ids);
  }
  async function applyOrder(album_ids: string[], opener: string | null, closer: string | null) {
    const saved = await act("PUT", `/daily/${day}`, { album_ids, opener, closer });
    if (saved) setUndo(ids);
    return saved;
  }
  function move(i: number, to: number) {
    const next = [...ids];
    next.splice(to, 0, ...next.splice(i, 1));
    void save(next);
  }
  function fill() {
    const next = autoFill(desk, dates, queue, matches);
    if (next.length === ids.length)
      say("No fresh albums here. Change the filter or add one by hand.");
    else void save(next);
  }
  const credit = (a: Album) => (
    <span className="credit">
      <strong>{a.title}</strong>
      <span>{artistNames(desk, a)}</span>
    </span>
  );
  return (
    <main className="daily">
      <div className="calendar">
        <div className="month">
          <button
            type="button"
            disabled={busy}
            aria-label="Previous week"
            onClick={() => choose(addDays(day, -7))}
          >
            <ChevronLeft />
          </button>
          <button type="button" title="Go to today" disabled={busy} onClick={() => choose(today)}>
            {new Date(`${day}T12:00:00`).toLocaleDateString("en-US", {
              month: "long",
              year: "numeric",
            })}
          </button>
          <button
            type="button"
            disabled={busy}
            aria-label="Next week"
            onClick={() => choose(addDays(day, 7))}
          >
            <ChevronRight />
          </button>
        </div>
        {dates.map((date, i) => (
          <button
            type="button"
            className="date"
            disabled={busy}
            key={date}
            aria-pressed={date === day}
            onClick={() => choose(date)}
          >
            <span>{days[i].slice(0, 3)}</span> {Number(date.slice(-2))}
            {desk.daily[date]?.album_ids.length > 0 && <i />}
          </button>
        ))}
      </div>
      <section className="poster">
        <div
          className="landscape"
          style={{ filter: `hue-rotate(${[0, 61, -59, 117, 170, -122, 22][index]}deg)` }}
        />
        <h1>{days[index]} Mix</h1>
        <div className="totals" aria-live="polite">
          {ids.length} {ids.length === 1 ? "album" : "albums"} <b /> {tracks}{" "}
          {tracks === 1 ? "track" : "tracks"} <b /> {fmtHM(total)}
        </div>
        {desk.spotify.state !== "connected" ? (
          <a className="publish" href="#/settings">
            Connect Spotify
          </a>
        ) : synced ? (
          <a
            className="publish"
            href={`https://open.spotify.com/playlist/${sent?.playlist_ref.split(":").pop()}`}
            target="_blank"
            rel="noreferrer"
          >
            <ExternalLink />
            Open in Spotify
          </a>
        ) : (
          <button
            className="publish"
            type="button"
            disabled={busy || !ids.length}
            onClick={() =>
              act(
                "POST",
                `/spotify/daily/${day}`,
                undefined,
                `${days[index]} Mix is private on Spotify.`,
              )
            }
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <circle cx="12" cy="12" r="12" fill="currentColor" />
              <path
                d="M5 8Q12 6 19 9.5M6 12Q12 10 18 13M7 15.5Q12 14 17 16.5"
                fill="none"
                stroke="white"
                strokeWidth="1.8"
                strokeLinecap="round"
              />
            </svg>
            {sent ? "Update Spotify playlist" : "Send to Spotify"}
          </button>
        )}
      </section>
      <div className="mix-switch">
        <button type="button" aria-pressed={!browsing} onClick={() => switchPanel(false)}>
          <ListMusic />
          Lineup ({ids.length})
        </button>
        <button type="button" aria-pressed={browsing} onClick={() => switchPanel(true)}>
          <Disc3 />
          Record crate
        </button>
      </div>
      <div className="workbench" data-browsing={browsing} ref={bench}>
        <section>
          <div className="tools">
            <h2>
              <ListMusic />
              Lineup
            </h2>
            {undo && (
              <button
                type="button"
                aria-label="Undo last edit"
                disabled={busy}
                onClick={() => save(undo)}
              >
                <Undo2 />
              </button>
            )}
            <MixControls />
            <button
              className="fill"
              type="button"
              title={`Auto-fill ${desk.mix_settings.hours} h`}
              disabled={busy || !matches.length || ids.length >= 100}
              onClick={fill}
            >
              <Shuffle /> {total >= desk.mix_settings.hours * 3600 ? "Surprise me" : "Auto-fill"}
            </button>
          </div>
          {(filter || query.trim()) && (
            <button
              type="button"
              className="clear-crate"
              onClick={() => {
                setQuery("");
                setFilter("");
              }}
            >
              <X />
              Clear crate filters ({matches.length} matches)
            </button>
          )}
          {!ids.length && (
            <p className="blank">
              {library.length ? (
                `Add an album from the crate or auto-fill ${desk.mix_settings.hours} h.`
              ) : (
                <>
                  {" "}
                  <a href="#/settings">Connect and sync Spotify</a> to fill your crate.
                </>
              )}
            </p>
          )}
          {queue.map((a, i) => (
            <div key={a.id} className="mix-row">
              <span className="position">{String(i + 1).padStart(2, "0")}</span>
              <Cover album={a} />
              {credit(a)}
              <span className="duration">{fmtDur(a.seconds)}</span>
              <button
                type="button"
                disabled={busy || !i}
                aria-label={`Move ${a.title} up`}
                onClick={() => move(i, i - 1)}
              >
                <ArrowUp />
              </button>
              <button
                type="button"
                disabled={busy || i === ids.length - 1}
                aria-label={`Move ${a.title} down`}
                onClick={() => move(i, i + 1)}
              >
                <ArrowDown />
              </button>
              <button
                type="button"
                disabled={busy}
                aria-label={`Remove ${a.title}`}
                onClick={() => save(ids.filter((id) => id !== a.id))}
              >
                <X />
              </button>
            </div>
          ))}
          <Refine
            order={ids}
            opener={mix?.opener ?? null}
            closer={mix?.closer ?? null}
            apply={applyOrder}
          />
          <AirOrder
            order={ids}
            opener={mix?.opener ?? null}
            closer={mix?.closer ?? null}
            checks={mix?.flow ?? []}
            apply={applyOrder}
          />
        </section>
        <section>
          <div className="tools">
            <h2>
              <Disc3 />
              Record crate
            </h2>
            <label>
              <Search />
              <input
                type="search"
                value={query}
                placeholder="Artist or album"
                aria-label="Search crate"
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
            <select
              className="sort"
              aria-label="Sort crate"
              value={order}
              onChange={(e) => sortBy(e.target.value as typeof order)}
            >
              {CRATE_ORDERS.map(([id, name]) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="shuffle"
              aria-label="Shuffle crate"
              aria-pressed={order === "shuffle"}
              onClick={() => {
                setSeed(Math.random());
                sortBy("shuffle");
              }}
            >
              <Shuffle />
            </button>
          </div>
          <div className="filters">
            <button type="button" aria-pressed={!filter} onClick={() => setFilter("")}>
              All albums
            </button>
            {LANES.map((l) => (
              <button
                type="button"
                key={l.id}
                title={l.desc}
                aria-pressed={filter === l.id}
                onClick={() => setFilter(l.id)}
              >
                {l.name}
              </button>
            ))}
            <select
              aria-label="Filter by genre"
              value={filter.startsWith("genre:") ? filter : ""}
              onChange={(e) => setFilter(e.target.value)}
            >
              <option value="">Genre</option>
              {genres.map((genre) => (
                <option key={genre} value={`genre:${genre}`}>
                  {genreName(genre)}
                </option>
              ))}
            </select>
          </div>
          <div className="sleeves">
            {sorted.slice(0, limit).map((a) => (
              <div key={a.id} className="sleeve">
                <button
                  type="button"
                  disabled={busy || ids.length >= 100}
                  aria-label={`Add ${a.title} by ${artistNames(desk, a)}`}
                  title={`${a.title} · ${fmtDur(a.seconds)}`}
                  onClick={() => save([...ids, a.id])}
                >
                  <Cover album={a} />
                  <span className="plus">
                    <Plus />
                  </span>
                  {credit(a)}
                </button>
                <button
                  type="button"
                  className="kick-out"
                  disabled={busy}
                  aria-label={`Kick out ${a.title}`}
                  title="Kick out"
                  onClick={() => setKicking(a)}
                >
                  <Ban />
                </button>
              </div>
            ))}
          </div>
          <KickDialog album={kicking} onClose={() => setKicking(null)} />
          {matches.length > limit && (
            <button type="button" className="fill" onClick={() => setLimit(limit + 12)}>
              Show more
            </button>
          )}
          {!matches.length && (
            <p className="blank">
              {library.length
                ? "No more matches in the crate."
                : "Your Library has no Spotify albums yet."}
            </p>
          )}
        </section>
      </div>
    </main>
  );
}
