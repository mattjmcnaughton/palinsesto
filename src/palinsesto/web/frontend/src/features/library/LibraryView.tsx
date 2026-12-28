import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { Cover } from "../../components/Cover";
import {
  type Album,
  GENRES,
  SERVICE_NAMES,
  SERVICE_ORDER,
  artistNames,
  fmtClock,
  fmtDur,
  genreName,
  genresOf,
  laneName,
  openSession,
  sessionTitle,
  year,
} from "../../lib/desk";
import { useStore } from "../../lib/store";
import { AgainKeys, ArtistMarks, ratingText } from "../history/Rating";
import { FindAlbum } from "./FindAlbum";
import { KickDialog, kickedFor, useBringBack } from "./Kick";

const CABLE = ["var(--g-jazz)", "var(--g-ambient)", "var(--g-electronic)", "var(--g-rock)"];
const ROW = 56;

/** Rows mounted beyond each edge of the screen; the window moves in steps this size. */
const SPARE = 12;
/** Where the Library stacks into one scrolling column (index.css, main.v-lib). */
const STACKED = "(max-width: 760px)";

export function LibraryView({ albumId }: { albumId?: string }) {
  const { desk } = useStore();
  const [q, setQ] = useState("");
  const [kickedOnly, setKickedOnly] = useState(false);
  // The title Find opens with, or null while it is closed.
  const [finding, setFinding] = useState<string | null>(null);
  // Sorted once per desk, each album with the text the filter searches.
  const library = useMemo(
    () =>
      Object.values(desk.albums)
        .map((a) => {
          const artists = artistNames(desk, a);
          const text = `${artists} ${a.title} ${a.label ?? ""} ${genreName(a.genre)}`;
          return { a, artists, text: text.toLowerCase() };
        })
        .sort(
          (x, y) => x.artists.localeCompare(y.artists) || x.a.released.localeCompare(y.a.released),
        ),
    [desk],
  );
  const kicked = useMemo(() => library.filter((r) => r.a.kicked), [library]);
  const all = kickedOnly ? kicked : library;
  const needle = q.toLowerCase();
  const list = useMemo(
    () => (needle ? all.filter((r) => r.text.includes(needle)) : all),
    [all, needle],
  );
  const a = (albumId && desk.albums[albumId]) || all[0]?.a;

  // Only the rows on screen are mounted; spacers keep the list its full height.
  const main = useRef<HTMLElement>(null);
  const rows = useRef<HTMLDivElement>(null);
  const [view, setView] = useState({ from: 0, to: 4 * SPARE, h: 44 });
  // On a phone the album page sits above the list: opening one scrolls up to
  // it, and closing it returns to where the list was.
  const listAt = useRef(0);
  useLayoutEffect(() => {
    const m = main.current;
    if (m && window.matchMedia(STACKED).matches) m.scrollTop = albumId ? 0 : listAt.current;
  }, [albumId]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: opening or closing an album moves the list
  useLayoutEffect(() => {
    const m = main.current;
    const box = rows.current;
    if (!m || !box) return;
    const place = () => {
      const h = box.querySelector<HTMLElement>(".row")?.offsetHeight || view.h;
      const top = box.getBoundingClientRect().top;
      const step = (i: number) => Math.min(list.length, Math.max(0, i - (i % SPARE)));
      const from = step(Math.floor(-top / h) - SPARE);
      const to = step(Math.ceil((window.innerHeight - top) / h) + 2 * SPARE);
      setView((v) => (v.from === from && v.to === to && v.h === h ? v : { from, to, h }));
    };
    const scrolled = (e: Event) => {
      if (e.target === m && m.dataset.open !== "true") listAt.current = m.scrollTop;
      place();
    };
    place();
    // Capture hears the list pane scroll too, where the panes sit side by side.
    m.addEventListener("scroll", scrolled, { capture: true, passive: true });
    window.addEventListener("resize", place);
    return () => {
      m.removeEventListener("scroll", scrolled, { capture: true });
      window.removeEventListener("resize", place);
    };
  }, [list, albumId, view.h]);
  const from = Math.min(view.from, list.length);

  return (
    <main className="v-lib" data-open={!!albumId} ref={main}>
      <section className="pane">
        <div className="ph">
          <h2>Library</h2>
          <span>{library.length} albums</span>
        </div>
        <div className="filter">
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Filter by artist, title, label or genre"
            aria-label="Filter library"
          />
          {(kicked.length > 0 || kickedOnly) && (
            <button
              type="button"
              className="btn sm"
              aria-pressed={kickedOnly}
              onClick={() => setKickedOnly(!kickedOnly)}
            >
              Kicked out {kicked.length}
            </button>
          )}
          {finding === null && (
            <button type="button" className="btn sm" onClick={() => setFinding("")}>
              Find album
            </button>
          )}
        </div>
        {finding !== null && <FindAlbum title={finding} onClose={() => setFinding(null)} />}
        <div ref={rows}>
          <div style={{ height: from * view.h }} />
          {list.slice(from, view.to).map(({ a: x, artists }) => (
            <a key={x.id} className="row" href={`#/library/${x.id}`} aria-selected={x.id === a?.id}>
              <Cover album={x} className="thumb" />
              <span className="t">
                {artists}
                <em>{x.title}</em>
              </span>
              {x.kicked ? (
                <span className="y kicked-tag">{kickedFor(x)}</span>
              ) : (
                <span className="y">{year(x.released)}</span>
              )}
              <span className="d">{fmtDur(x.seconds)}</span>
            </a>
          ))}
          <div style={{ height: Math.max(0, list.length - view.to) * view.h }} />
        </div>
        {!list.length && (
          <p className="lane-empty">
            {q
              ? `Nothing matches “${q}”.`
              : kickedOnly
                ? "Nothing is kicked out."
                : "Your Library is empty. Connect Spotify in Settings and sync."}
            {q && !kickedOnly && finding === null && (
              <button type="button" className="btn sm" onClick={() => setFinding(q)}>
                Find “{q}”
              </button>
            )}
          </p>
        )}
      </section>
      <section className="pane">{a && <AlbumPage album={a} key={a.id} />}</section>
    </main>
  );
}

/** An album's page: its details, its service links, the sessions it played in and your notes. */
export function AlbumPage({ album: a }: { album: Album }) {
  const { desk, act, busy } = useStore();
  const [kicking, setKicking] = useState(false);
  const bringBack = useBringBack();
  const open = openSession(desk);
  const inLineup = open.entries.some((e) => e.album_id === a.id);
  // A session closed unsent never played, so it isn't one of the album's.
  const plays = desk.spin_sessions.flatMap((s) =>
    s.closed && !s.played
      ? []
      : s.entries.filter((e) => e.album_id === a.id).map((e) => ({ s, e })),
  );
  const H = SERVICE_ORDER.length * ROW;
  const mid = H / 2;

  return (
    <div className="rec">
      <div className="rec-top">
        <Cover album={a} className="art big" />
        <div>
          <h1>{a.title}</h1>
          <ul className="by">
            {a.artist_ids.map((id) => (
              <li key={id}>
                {desk.artists[id]?.name ?? "Unknown"}
                <ArtistMarks artistId={id} />
              </li>
            ))}
          </ul>
          <dl className="kv">
            <dt>Released</dt>
            <dd>{a.released}</dd>
            {a.label && (
              <>
                <dt>Label</dt>
                <dd>{a.label}</dd>
              </>
            )}
            <dt>Length</dt>
            <dd>
              {fmtClock(a.seconds)}, {a.tracks} tracks
            </dd>
            <dt>Genre</dt>
            <dd>
              <select
                className="genre-in"
                aria-label="Genre"
                value={a.genre}
                onChange={(e) => act("PATCH", `/albums/${a.id}`, { genre: e.target.value })}
              >
                {genresOf([...GENRES.map((g) => g.id), a.genre]).map((g) => (
                  <option key={g} value={g}>
                    {genreName(g)}
                  </option>
                ))}
              </select>
            </dd>
            {a.upc && (
              <>
                <dt>UPC</dt>
                <dd className="mono">{a.upc}</dd>
              </>
            )}
          </dl>
          <div className="rec-acts">
            {inLineup ? (
              <span className="dim">In the open session</span>
            ) : (
              <button
                type="button"
                className="btn primary"
                disabled={busy || open.finalized}
                onClick={() =>
                  act(
                    "POST",
                    "/spin-session/entries",
                    { album_id: a.id },
                    `Added ${a.title} to ${sessionTitle(desk, open)}.`,
                  )
                }
              >
                Add to {sessionTitle(desk, open)}
              </button>
            )}
            {a.kicked ? (
              <>
                <span className="kicked-tag">{kickedFor(a)}</span>
                <button
                  type="button"
                  className="btn"
                  disabled={busy}
                  onClick={() => void bringBack(a)}
                >
                  Bring back
                </button>
              </>
            ) : (
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => setKicking(true)}
              >
                Kick out
              </button>
            )}
          </div>
          {!a.kicked && <AgainKeys albumId={a.id} />}
          <KickDialog album={kicking ? a : null} onClose={() => setKicking(false)} />
        </div>
      </div>

      <div className="bay-h">Links</div>
      <div className="bay" style={{ height: H + 16 }}>
        <div className="src">
          <div>
            <div>Library</div>
          </div>
          <span className="jack on" />
        </div>
        <svg
          className="cables"
          viewBox={`0 0 120 ${H}`}
          preserveAspectRatio="none"
          aria-hidden="true"
        >
          {SERVICE_ORDER.map(
            (svc, i) =>
              a.links.some((l) => l.service === svc) && (
                <path
                  key={svc}
                  d={`M0 ${mid} C 60 ${mid}, 60 ${i * ROW + ROW / 2}, 120 ${i * ROW + ROW / 2}`}
                  stroke={CABLE[i]}
                  strokeWidth="3"
                  fill="none"
                  vectorEffect="non-scaling-stroke"
                />
              ),
          )}
        </svg>
        <div>
          {SERVICE_ORDER.map((svc, i) => {
            const link = a.links.find((l) => l.service === svc);
            return (
              <div key={svc} className="o">
                <span
                  className={`jack${link ? " on" : ""}`}
                  style={link ? { background: CABLE[i], borderColor: CABLE[i] } : undefined}
                />
                <div>
                  <div className="lbl">{SERVICE_NAMES[svc]}</div>
                  <div className="sub">{link ? "Linked" : "Not linked"}</div>
                </div>
                {link && (
                  <button
                    type="button"
                    className="btn"
                    onClick={() =>
                      act(
                        "DELETE",
                        `/albums/${a.id}/links/${svc}`,
                        undefined,
                        `Unlinked ${SERVICE_NAMES[svc]}.`,
                      )
                    }
                  >
                    Unlink
                  </button>
                )}
              </div>
            );
          })}
        </div>
      </div>

      <div className="rec-grid">
        <div>
          <h3 className="sub-h">Sessions</h3>
          {plays.length ? (
            plays.map(({ s, e }) => (
              <div key={s.id} className="ra">
                <span>
                  <a className="link" href={s.closed ? "#/history" : "#/"}>
                    {sessionTitle(desk, s)}
                  </a>{" "}
                  · {laneName(e.lane)}
                </span>
                <span>{ratingText(e) ?? (s.closed ? "Unrated" : "Open")}</span>
              </div>
            ))
          ) : (
            <p className="dim">Not played yet.</p>
          )}
        </div>
        <div>
          <h3 className="sub-h">Your notes</h3>
          <textarea
            className="notes-in"
            defaultValue={a.note}
            placeholder="What to listen for, where it fits"
            rows={4}
            onBlur={(e) => {
              if (e.target.value !== a.note)
                void act("PATCH", `/albums/${a.id}`, { note: e.target.value });
            }}
          />
        </div>
      </div>
    </div>
  );
}
