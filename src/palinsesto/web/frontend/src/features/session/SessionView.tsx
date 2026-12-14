import {
  ArrowDown,
  ArrowUp,
  Ban,
  Check,
  Disc3,
  ExternalLink,
  ListMusic,
  Lock,
  Plus,
  Search,
  Shuffle,
  Sparkles,
  Undo2,
  Wand2,
  X,
} from "lucide-react";
import { useRef, useState } from "react";
import { Clock } from "../../components/Clock";
import { Cover } from "../../components/Cover";
import {
  type Album,
  LANES,
  artistNames,
  dayLabel,
  fmtDur,
  fmtHM,
  genreName,
  laneCode,
  openSession,
  sessionTitle,
  spotifyLink,
} from "../../lib/desk";
import { playlistName, sessionTemplate } from "../../lib/playlistNames";
import { useStore } from "../../lib/store";
import { KickDialog } from "../crate/Kick";
import { CRATE_ORDERS, orderCrate, saveCrateOrder, savedCrateOrder } from "../crate/crateOrder";
import { AirOrder } from "../flow/AirOrder";
import { MixControls } from "./MixControls";
import { Proposed } from "./Proposed";
import { Refine, type RefineHandle } from "./Refine";
import { SessionArtwork } from "./SessionArtwork";
import { SessionBrief } from "./SessionBrief";
import "./session.css";

const STEPS = ["Generate", "Refine", "Finalize", "Send"] as const;
const PANEL = "palinsesto-session-panel";

/** The open spin session: Generate it from Tune, Refine it with the Producer,
 *  Finalize it, then Send it to Spotify. */
export function SessionView() {
  const { desk, busy, act } = useStore();
  const s = openSession(desk);
  const ids = s.entries.map((e) => e.album_id).filter((id) => desk.albums[id]);
  const queue = ids.map((id) => desk.albums[id]);
  const total = queue.reduce((t, a) => t + a.seconds, 0);
  const tracks = queue.reduce((t, a) => t + a.tracks, 0);
  const connected = desk.spotify.state === "connected";
  const linked = queue.filter((a) => spotifyLink(a)).map((a) => a.id);
  const onAir = !!s.sent && s.sent.album_ids.join() === linked.join();
  const step = s.finalized ? (onAir ? 4 : 3) : ids.length ? 1 : 0;
  const title = sessionTitle(s);

  // Kept on the device, so coming back lands on the conversation left open.
  const [panel, setPanel] = useState<"crate" | "producer">(() =>
    globalThis.localStorage?.getItem(PANEL) === "producer" ? "producer" : "crate",
  );
  // Phone only: the lineup or the panel beside it.
  const [browsing, setBrowsing] = useState(panel === "producer");
  const bench = useRef<HTMLDivElement>(null);
  const refine = useRef<RefineHandle>(null);
  const [undo, setUndo] = useState<string[]>();
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("");
  const [limit, setLimit] = useState(12);
  const [order, setOrder] = useState(savedCrateOrder);
  const [seed, setSeed] = useState(Math.random);
  const [kicking, setKicking] = useState<Album | null>(null);

  const library = Object.values(desk.albums).filter((a) => spotifyLink(a) && !a.kicked);
  const genres = [...new Set(library.map((a) => a.genre))].sort();
  const lanes = new Map(desk.candidates.map((c) => [c.album_id, c.lane]));
  const matches = library.filter(
    (a) =>
      !ids.includes(a.id) &&
      (!filter || `genre:${a.genre}` === filter || lanes.get(a.id) === filter) &&
      `${a.title} ${artistNames(desk, a)}`.toLowerCase().includes(query.trim().toLowerCase()),
  );
  const sorted = orderCrate(desk, matches, order, seed);
  const sortBy = (next: typeof order) => {
    setOrder(next);
    saveCrateOrder(next);
  };

  function show(next: "crate" | "producer", phone = true) {
    setPanel(next);
    localStorage.setItem(PANEL, next);
    if (phone) setBrowsing(true);
    if (bench.current && bench.current.getBoundingClientRect().top < 0)
      bench.current.scrollIntoView();
  }
  async function save(next: string[], opener = s.opener, closer = s.closer) {
    const saved = await act("PUT", "/spin-session/lineup", { album_ids: next, opener, closer });
    if (saved) setUndo(ids);
    return saved;
  }
  function move(i: number, to: number) {
    const next = [...ids];
    next.splice(to, 0, ...next.splice(i, 1));
    void save(next);
  }
  const finalize = (final: boolean) =>
    act("PUT", "/spin-session/finalize", { final }, final ? `${title} is final.` : undefined);
  const send = () =>
    act("POST", "/spotify/send", undefined, `On air. ${title} is a private Spotify playlist.`);
  const generate = () =>
    act("POST", "/spin-session/generate", undefined, ids.length ? "Filled from Tune." : undefined);

  const actions: Record<(typeof STEPS)[number], { run: () => unknown; off: boolean }> = {
    Generate: { run: generate, off: s.finalized || ids.length >= 100 },
    Refine: {
      run: () => (s.finalized ? finalize(false) : show("producer")),
      off: !ids.length,
    },
    Finalize: { run: () => finalize(true), off: s.finalized || !ids.length },
    Send: { run: send, off: !s.finalized || onAir || !connected },
  };

  const credit = (a: Album) => (
    <span className="credit">
      <strong>{a.title}</strong>
      <span>{artistNames(desk, a)}</span>
    </span>
  );

  const lineup = s.entries.map((e, i) => {
    const a = desk.albums[e.album_id];
    if (!a) return null;
    const feature = e.feature ?? null;
    const opens = feature && s.entries[i - 1]?.feature !== feature;
    return (
      <div key={a.id} className="lineup-item">
        {opens && (
          <div className="feat-h">
            <span className="feat-tag">Feature</span>
            <b>{feature}</b>
            {!s.finalized && (
              <button
                type="button"
                className="link"
                disabled={busy}
                onClick={() =>
                  act("POST", "/spin-session/features/clear", { title: feature }, undefined)
                }
              >
                Break up
              </button>
            )}
          </div>
        )}
        <div className={`mix-row${feature ? " feat" : ""}`}>
          <span className="position">{String(i + 1).padStart(2, "0")}</span>
          <Cover album={a} />
          <span className="credit">
            <strong>{a.title}</strong>
            <span>{artistNames(desk, a)}</span>
            {e.reason && !s.finalized && <em className="reason">{e.reason}</em>}
          </span>
          <span className="lane-code" title={genreName(a.genre)}>
            {laneCode(e.lane)}
          </span>
          <span className="duration">{fmtDur(a.seconds)}</span>
          {!s.finalized && (
            <>
              <button
                type="button"
                className="why"
                disabled={busy}
                aria-label={`Why ${a.title}?`}
                onClick={() => {
                  show("producer");
                  // Refine mounts with the Producer tab; ask once it has.
                  const text = `Why is ${a.title} by ${artistNames(desk, a)} here?`;
                  requestAnimationFrame(() => refine.current?.ask(text));
                }}
              >
                Why?
              </button>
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
            </>
          )}
        </div>
      </div>
    );
  });

  const checks = (
    <ul className="checks">
      {desk.checks.map((c) => (
        <li key={c.id} className={c.ok ? "" : "miss"}>
          <span className={`lamp ${c.ok ? "on" : "air"}`} />
          {c.label}
          <span className="v">{c.value}</span>
        </li>
      ))}
    </ul>
  );

  return (
    <main className="spin">
      <section className="poster">
        <SessionArtwork sessionKey={s.starts_on} />
        <h1>{title}</h1>
        <div className="totals" aria-live="polite">
          <span>{dayLabel(s.starts_on)}</span> <b />
          <span>
            {ids.length} {ids.length === 1 ? "album" : "albums"}
          </span>{" "}
          <b />
          <span>
            {tracks} {tracks === 1 ? "track" : "tracks"}
          </span>{" "}
          <b /> <span>{fmtHM(total)}</span>
          {onAir && <span className="on-air">On air</span>}
        </div>
        <SessionBrief disabled={s.finalized} />
        <ol className="steps">
          {STEPS.map((name, i) => {
            const { run, off } = actions[name];
            const label = name === "Refine" && s.finalized ? "Reopen" : name;
            if (name === "Send" && !connected)
              return (
                <li key={name}>
                  <a href="#/settings">
                    <b>{i + 1}</b>Connect Spotify
                  </a>
                </li>
              );
            return (
              <li key={name}>
                <button
                  type="button"
                  className={i < step ? "done" : ""}
                  aria-current={i === step ? "step" : undefined}
                  disabled={busy || off}
                  onClick={() => void run()}
                >
                  <b>{i < step ? <Check aria-label="Done" /> : i + 1}</b>
                  {label}
                </button>
              </li>
            );
          })}
        </ol>
      </section>

      {!s.finalized && (
        <div className="mix-switch">
          <button type="button" aria-pressed={!browsing} onClick={() => setBrowsing(false)}>
            <ListMusic />
            Lineup ({ids.length})
          </button>
          <button
            type="button"
            aria-pressed={browsing && panel === "crate"}
            onClick={() => show("crate")}
          >
            <Disc3 />
            Crate
          </button>
          <button
            type="button"
            aria-pressed={browsing && panel === "producer"}
            onClick={() => show("producer")}
          >
            <Sparkles />
            Producer
          </button>
        </div>
      )}

      <div
        className="workbench"
        data-browsing={!s.finalized && browsing}
        data-final={s.finalized}
        ref={bench}
      >
        <section>
          <div className="tools">
            <h2>
              {s.finalized ? <Lock /> : <ListMusic />}
              Lineup
            </h2>
            {!s.finalized && (
              <>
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
                  disabled={busy || ids.length >= 100}
                  onClick={() => void generate()}
                >
                  <Wand2 /> Generate
                </button>
              </>
            )}
          </div>
          {!ids.length && (
            <p className="blank">
              {library.length ? (
                "Generate from Tune or add an album from the crate."
              ) : (
                <>
                  <a href="#/settings">Connect and sync Spotify</a> to fill your crate.
                </>
              )}
            </p>
          )}
          {lineup}
          {s.finalized ? (
            checks
          ) : (
            <>
              <AirOrder
                order={ids}
                opener={s.opener}
                closer={s.closer}
                checks={desk.flow}
                apply={save}
              />
              {ids.length > 0 && checks}
            </>
          )}
        </section>

        {s.finalized ? (
          <section className="sheet">
            <div className="tools">
              <h2>Show sheet</h2>
            </div>
            <div className="sheet-body">
              <Clock desk={desk} session={s} ghost={null} selected={null} onSelect={() => {}} />
              <div>
                <p className="sheet-name">
                  {playlistName(sessionTemplate(desk.playlist_names), s.starts_on).trim()}
                </p>
                {s.brief && <p className="sheet-brief">{s.brief}</p>}
              </div>
            </div>
            <div className="sheet-acts">
              {onAir && s.sent ? (
                <a
                  className="btn"
                  href={`https://open.spotify.com/playlist/${s.sent.playlist_ref.split(":").pop()}`}
                  target="_blank"
                  rel="noreferrer"
                >
                  <ExternalLink /> Open in Spotify
                </a>
              ) : (
                <button
                  type="button"
                  className="btn"
                  disabled={busy}
                  onClick={() => finalize(false)}
                >
                  Reopen
                </button>
              )}
              <span className="grow" />
              {onAir ? (
                <button
                  type="button"
                  className="btn primary"
                  disabled={busy}
                  onClick={() => act("POST", "/spin-session/next", undefined, "Next session open.")}
                >
                  Start next session
                </button>
              ) : connected ? (
                <button type="button" className="btn primary" disabled={busy} onClick={send}>
                  {s.sent ? "Update the Spotify playlist" : "Send to Spotify"}
                </button>
              ) : (
                <a className="btn primary" href="#/settings">
                  Connect Spotify
                </a>
              )}
            </div>
          </section>
        ) : (
          <section>
            <div className="panel-tabs" role="tablist">
              <button
                type="button"
                role="tab"
                aria-selected={panel === "crate"}
                onClick={() => show("crate", false)}
              >
                <Disc3 />
                Record crate
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={panel === "producer"}
                onClick={() => show("producer", false)}
              >
                <Sparkles />
                Producer
              </button>
            </div>
            <div className="producer-pane">
              {panel === "producer" && (
                <Refine
                  ref={refine}
                  sessionId={s.id}
                  order={ids}
                  apply={(next, opener, closer) => save(next, opener, closer)}
                />
              )}
              {panel === "producer" && !ids.length && (
                <p className="blank">Generate a lineup first.</p>
              )}
            </div>
            <div hidden={panel !== "crate"}>
              <div className="tools">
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
              {filter === "pick" && <Proposed />}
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
            </div>
          </section>
        )}
      </div>
    </main>
  );
}
