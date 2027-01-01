import { useQueryClient } from "@tanstack/react-query";
import {
  ArrowDown,
  ArrowUp,
  Ban,
  Check,
  Disc3,
  ExternalLink,
  GripVertical,
  ListMusic,
  LoaderCircle,
  Lock,
  Pin,
  Plus,
  Search,
  Shuffle,
  Sparkles,
  Undo2,
  Wand2,
  X,
} from "lucide-react";
import { type PointerEvent as ReactPointerEvent, useRef, useState } from "react";
import { Clock } from "../../components/Clock";
import { Cover } from "../../components/Cover";
import {
  type Album,
  type Desk,
  LANES,
  artistNames,
  dayLabel,
  fmtDur,
  fmtHM,
  genreName,
  laneName,
  openSession,
  pastSession,
  sessionTitle,
  shownDay,
  spotifyLink,
} from "../../lib/desk";
import { playlistName, sessionTemplate } from "../../lib/playlistNames";
import { deskKey, useStore } from "../../lib/store";
import { KickDialog } from "../library/Kick";
import {
  LIBRARY_ORDERS,
  orderLibrary,
  saveLibraryOrder,
  savedLibraryOrder,
} from "../library/libraryOrder";
import { DayNav, PastSession, UpcomingSession } from "./Days";
import { Order } from "./Order";
import { Proposed } from "./Proposed";
import { Refine, type RefineHandle, useRefineTalk } from "./Refine";
import { SessionArtwork } from "./SessionArtwork";
import { type BriefHandle, SessionBrief } from "./SessionBrief";
import { Tune } from "./Tune";
import {
  type Lineup,
  type Revision,
  anyProposed,
  applyOne,
  latestRevision,
  proposed,
  revisions,
  sameLineup,
  withAdded,
} from "./revision";
import "./session.css";

const STEPS = ["Generate", "Refine", "Finalize", "Send"] as const;
const PANEL = "palinsesto-session-panel";

/** `ids` with the album at `from` moved to `to`. */
const moved = (ids: string[], from: number, to: number) => {
  const next = [...ids];
  next.splice(to, 0, ...next.splice(from, 1));
  return next;
};

/** Titles of the albums the last Send left out of the playlist. */
const leftOut = (desk: Desk) =>
  (openSession(desk).sent?.left_out_ids ?? []).flatMap((id) => desk.albums[id]?.title ?? []);

function lineupOf(desk: Desk): Lineup {
  const s = openSession(desk);
  const ids = s.entries.map((e) => e.album_id).filter((id) => desk.albums[id]);
  return { album_ids: ids, pinned: s.pinned.filter((id) => desk.albums[id]) };
}

/** The Session screen on `day`: a closed session as it played, a day ahead
 *  to write for, or the open session. */
export function SessionView({ day, today }: { day?: string; today: string }) {
  const { desk } = useStore();
  const shown = shownDay(desk, day, today);
  const open = openSession(desk).starts_on;
  if (shown > open) return <UpcomingSession key={shown} day={shown} today={today} />;
  const past = shown < open && pastSession(desk, shown);
  if (past) return <PastSession session={past} today={today} />;
  return <OpenSession today={today} />;
}

/** The open session: Generate it from Tune, Refine it with the Maestro,
 *  Finalize it, then Send it to Spotify. */
function OpenSession({ today }: { today: string }) {
  const { desk, workspaceId, busy, act, say } = useStore();
  const client = useQueryClient();
  const s = openSession(desk);
  const current = lineupOf(desk);
  const ids = current.album_ids;
  const queue = ids.map((id) => desk.albums[id]);
  const total = queue.reduce((t, a) => t + a.seconds, 0);
  const tracks = queue.reduce((t, a) => t + a.tracks, 0);
  const connected = desk.spotify.state === "connected";
  const linked = queue.filter((a) => spotifyLink(a)).map((a) => a.id);
  const isSent = !!s.sent && s.sent.album_ids.join() === linked.join();
  const step = s.finalized ? (isSent ? 4 : 3) : ids.length ? 1 : 0;
  const title = sessionTitle(desk, s);

  // Kept on the device, so coming back lands on the conversation left open.
  const [panel, setPanel] = useState<"library" | "maestro">(() =>
    // "producer" is the panel's name from before Maestro.
    ["maestro", "producer"].includes(globalThis.localStorage?.getItem(PANEL) ?? "")
      ? "maestro"
      : "library",
  );
  // Phone only: the lineup or the panel beside it.
  const [browsing, setBrowsing] = useState(panel === "maestro");
  const bench = useRef<HTMLDivElement>(null);
  const refine = useRef<RefineHandle>(null);
  // The lineup before the last edit, offered while the lineup is still the
  // one that edit left.
  const [undo, setUndo] = useState<{ before: Lineup; after: Lineup }>();
  const canUndo = undo && sameLineup(undo.after, current);
  // A Refine revision shows in the lineup too: the one that grew from this
  // lineup, or the one whose albums the owner is using one at a time.
  const talk = useRefineTalk(s.id, panel === "maestro" && !s.finalized);
  const turns = talk.data?.turns ?? [];
  const [using, setUsing] = useState<Revision>();
  const done = revisions(turns);
  const latest = done[done.length - 1];
  const revision =
    s.finalized || turns.some((t) => t.state === "pending")
      ? undefined
      : (latestRevision(turns, current) ?? (using && using.id === latest?.id ? using : undefined));
  const proposal = revision && proposed(revision, ids);
  const changed = revision && !sameLineup(revision, current);
  // The lineup before a revision was applied whole, from the lineup or Refine.
  const [applied, setApplied] = useState<{ before: Lineup; after: Lineup }>();
  const undoApplied =
    applied && sameLineup(applied.after, current)
      ? () => void save(applied.before.album_ids, applied.before.pinned)
      : undefined;
  // A row being dragged, or just dropped and saving, and where it lands.
  const [drag, setDrag] = useState<{ id: string; to: number; dropped?: boolean }>();
  const rowRefs = useRef(new Map<string, HTMLElement | null>());
  const brief = useRef<BriefHandle>(null);
  const [briefSaving, setBriefSaving] = useState(false);
  const stepping = useRef(false);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("");
  const [limit, setLimit] = useState(12);
  const [order, setOrder] = useState(savedLibraryOrder);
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
  const sorted = orderLibrary(desk, matches, order, seed);
  const sortBy = (next: typeof order) => {
    setOrder(next);
    saveLibraryOrder(next);
  };

  function show(next: "library" | "maestro", phone = true) {
    setPanel(next);
    localStorage.setItem(PANEL, next);
    if (phone) setBrowsing(true);
    if (bench.current && bench.current.getBoundingClientRect().top < 0)
      bench.current.scrollIntoView();
  }
  async function save(next: string[], pinned = current.pinned) {
    const before = current;
    // A pin is dropped with its album.
    const saved = await act("PUT", "/spin-session/lineup", {
      album_ids: next,
      pinned: pinned.filter((id) => next.includes(id)),
    });
    const after = client.getQueryData<Desk>(deskKey(workspaceId));
    if (saved && after) setUndo({ before, after: lineupOf(after) });
    return saved;
  }
  /** A step clicked while the brief saves runs once, after the save, and
   *  not at all when it fails. */
  async function runStep(run: () => unknown) {
    if (stepping.current) return;
    stepping.current = true;
    try {
      if ((await brief.current?.flush()) !== false) await run();
    } finally {
      stepping.current = false;
    }
  }
  // The brief's own save leaves the steps on, so a click that blurred it lands.
  const held = busy && !briefSaving;
  function move(i: number, to: number) {
    void save(moved(ids, i, to));
  }
  async function applyRevision(next: Lineup) {
    const before = current;
    const ok = await save(next.album_ids, next.pinned);
    if (ok) setApplied({ before, after: next });
    return ok;
  }
  async function applyAlbum(id: string) {
    if (!revision) return;
    setUsing(revision);
    const next = applyOne(revision, current, id);
    await save(next.album_ids, next.pinned);
  }
  /** Drag a row by its handle, with a mouse or a finger; it lands where the
   *  pointer lets go, and the lineup shows that place meanwhile. */
  function startDrag(ev: ReactPointerEvent<HTMLButtonElement>, id: string) {
    if (busy || ev.button > 0) return;
    ev.preventDefault();
    // Followed on the window: moving the row to show where it lands moves
    // its grip in the page, which drops pointer capture.
    const from = ids.indexOf(id);
    // Row middles on the page, as the lineup stood when the drag began.
    const middles = ids.map((i) => {
      const r = rowRefs.current.get(i)?.getBoundingClientRect();
      return r ? r.top + r.height / 2 + window.scrollY : 0;
    });
    let to = from;
    setDrag({ id, to });
    const follow = (e: PointerEvent) => {
      if (e.clientY < 72) window.scrollBy(0, -14);
      else if (e.clientY > window.innerHeight - 72) window.scrollBy(0, 14);
      const y = e.clientY + window.scrollY;
      const next = middles.filter((m, i) => i !== from && m < y).length;
      if (next !== to) {
        to = next;
        setDrag({ id, to });
      }
    };
    const end = (e: PointerEvent) => {
      window.removeEventListener("pointermove", follow);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
      if (e.type !== "pointerup" || to === from) return setDrag(undefined);
      // Shown where it landed until the save answers, so it doesn't jump back.
      setDrag({ id, to, dropped: true });
      void save(moved(ids, from, to)).finally(() => setDrag(undefined));
    };
    window.addEventListener("pointermove", follow);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
  }
  const finalize = (final: boolean) =>
    act("PUT", "/spin-session/finalize", { final }, final ? `${title} is final.` : undefined);
  // Shown at once, and kept in the store so a screen that comes back mid-Send
  // still shows it; the server's answer, or GET /jobs, clears it.
  const sending = !!desk.sending;
  const send = async () => {
    if (sending) return false;
    client.setQueryData<Desk>(deskKey(workspaceId), (d) => d && { ...d, sending: true });
    const ok = await act("POST", "/spotify/send");
    const after = client.getQueryData<Desk>(deskKey(workspaceId));
    if (ok && after) {
      const missing = leftOut(after);
      say(
        missing.length
          ? `Sent without ${missing.join(", ")}, not on Spotify yet.`
          : `Sent. ${sessionTitle(after, openSession(after))} is a private Spotify playlist.`,
      );
    }
    return ok;
  };
  /** Generate fills a short lineup around its albums; on a full one it
   *  generates anew around the pins, and says when few others fit. */
  const generate = async () => {
    const before = current;
    const unpinned = ids.filter((i) => !current.pinned.includes(i));
    const ok = await act("POST", "/spin-session/generate");
    const after = client.getQueryData<Desk>(deskKey(workspaceId));
    if (!ok || !after || !ids.length) return ok;
    const now = openSession(after).entries.map((e) => e.album_id);
    const stayed = unpinned.filter((i) => now.includes(i)).length;
    if (!sameLineup(before, lineupOf(after))) setUndo({ before, after: lineupOf(after) });
    if (stayed === unpinned.length && now.length > ids.length) say("Filled from Tune.");
    else if (stayed * 2 > unpinned.length) say("Few other albums fit, so most stayed.");
    else say("New lineup.");
    return ok;
  };

  const actions: Record<(typeof STEPS)[number], { run: () => unknown; off: boolean }> = {
    Generate: { run: generate, off: s.finalized || ids.length >= 100 },
    Refine: {
      run: () => (s.finalized ? finalize(false) : show("maestro")),
      off: !ids.length,
    },
    Finalize: { run: () => finalize(true), off: s.finalized || !ids.length },
    Send: { run: send, off: !s.finalized || isSent || !connected || sending },
  };

  const credit = (a: Album) => (
    <span className="credit">
      <strong>{a.title}</strong>
      <span>{artistNames(desk, a)}</span>
    </span>
  );

  // While a row is dragged, the lineup shows where it would land.
  const shown = drag ? moved(ids, ids.indexOf(drag.id), drag.to) : ids;
  const entryOf = new Map(s.entries.map((e) => [e.album_id, e]));
  const whyOf = new Map((revision?.changes ?? []).map((c) => [c.album_id, c.why]));
  const rows = withAdded(revision ?? current, shown, proposal?.added ?? []);
  const apply = (a: Album) => (
    <button
      type="button"
      className="use"
      disabled={busy}
      aria-label={`Apply ${a.title}`}
      onClick={() => void applyAlbum(a.id)}
    >
      <Check />
    </button>
  );

  const lineup = rows.map(({ id, added }) => {
    const a = desk.albums[id];
    if (!a) return null;
    const why = whyOf.get(id);
    if (added)
      return (
        <div key={`proposed-${id}`} className="lineup-item">
          <div className="lineup-row proposed" data-proposed="added">
            <span className="position" />
            <Cover album={a} />
            <span className="credit">
              <strong>{a.title}</strong>
              <span>{artistNames(desk, a)}</span>
              <em className="reason">
                <b className="proposed-tag">Proposed</b>
                {why && ` · ${why}`}
              </em>
            </span>
            <span className="duration">{fmtDur(a.seconds)}</span>
            {apply(a)}
          </div>
        </div>
      );
    const i = shown.indexOf(id);
    const e = entryOf.get(id);
    const feature = e?.feature ?? null;
    const opens = feature && entryOf.get(shown[i - 1])?.feature !== feature;
    const pinned = current.pinned.includes(id);
    const out = proposal?.removed.has(id);
    const shifted =
      proposal?.moved.has(id) && revision
        ? applyOne(revision, current, id).album_ids.indexOf(id) < ids.indexOf(id)
          ? "Moves up"
          : "Moves down"
        : null;
    return (
      <div key={id} className="lineup-item" ref={(el) => void rowRefs.current.set(id, el)}>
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
        <div
          className={`lineup-row${feature ? " feat" : ""}`}
          data-proposed={out ? "removed" : shifted ? "moved" : undefined}
          data-dragging={(drag?.id === id && !drag.dropped) || undefined}
        >
          {!s.finalized && (
            <button
              type="button"
              className="grip"
              disabled={busy}
              aria-label={`Drag ${a.title}`}
              onPointerDown={(ev) => startDrag(ev, id)}
              onKeyDown={(ev) => {
                const to = { ArrowUp: i - 1, ArrowDown: i + 1 }[ev.key];
                if (to === undefined || to < 0 || to >= ids.length) return;
                ev.preventDefault();
                move(i, to);
              }}
            >
              <GripVertical />
            </button>
          )}
          <span className="position">{String(i + 1).padStart(2, "0")}</span>
          <Cover album={a} />
          <span className="credit">
            <strong>{a.title}</strong>
            <span>{artistNames(desk, a)}</span>
            <em className="reason">
              {out || shifted ? (
                <>
                  <b className="proposed-tag">{out ? "Proposed out" : shifted}</b>
                  {why && ` · ${why}`}
                </>
              ) : (
                <>
                  <b>{laneName(e?.lane ?? "manual")}</b>
                  {e?.reason && !s.finalized && ` · ${e.reason}`}
                </>
              )}
            </em>
          </span>
          <span className="duration">{fmtDur(a.seconds)}</span>
          {!s.finalized && (
            <>
              {(out || shifted) && apply(a)}
              <button
                type="button"
                className="why"
                disabled={busy}
                aria-label={`Why ${a.title}?`}
                onClick={() => {
                  show("maestro");
                  // Refine mounts with the Maestro tab; ask once it has.
                  const text = `Why is ${a.title} by ${artistNames(desk, a)} here?`;
                  requestAnimationFrame(() => refine.current?.ask(text));
                }}
              >
                Why?
              </button>
              <button
                type="button"
                className="pin"
                disabled={busy}
                aria-pressed={pinned}
                aria-label={`${pinned ? "Unpin" : "Pin"} ${a.title}`}
                onClick={() =>
                  save(
                    ids,
                    pinned ? current.pinned.filter((p) => p !== id) : [...current.pinned, id],
                  )
                }
              >
                <Pin />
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
                onClick={() => save(ids.filter((p) => p !== id))}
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
          <span className={`lamp ${c.ok ? "on" : "err"}`} />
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
        <div className="day-title">
          <h1 className={title.length > 24 ? "long" : undefined}>{title}</h1>
          <DayNav day={s.starts_on} today={today} />
        </div>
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
          {isSent && <span className="sent-tag">Sent</span>}
        </div>
        <SessionBrief ref={brief} disabled={s.finalized} onSaving={setBriefSaving} />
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
                  aria-busy={name === "Send" && sending ? true : undefined}
                  disabled={held || off}
                  onClick={() => void runStep(run)}
                >
                  <b>
                    {name === "Send" && sending ? (
                      <LoaderCircle className="spinner" aria-hidden />
                    ) : i < step ? (
                      <Check aria-label="Done" />
                    ) : (
                      i + 1
                    )}
                  </b>
                  {label}
                </button>
              </li>
            );
          })}
        </ol>
      </section>

      {!s.finalized && (
        <div className="panel-switch">
          <button type="button" aria-pressed={!browsing} onClick={() => setBrowsing(false)}>
            <ListMusic />
            Lineup ({ids.length})
          </button>
          <button
            type="button"
            aria-pressed={browsing && panel === "library"}
            onClick={() => show("library")}
          >
            <Disc3 />
            Library
          </button>
          <button
            type="button"
            aria-pressed={browsing && panel === "maestro"}
            onClick={() => show("maestro")}
          >
            <Sparkles />
            Maestro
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
                {canUndo && (
                  <button
                    type="button"
                    aria-label="Undo last edit"
                    disabled={busy}
                    onClick={() => save(undo.before.album_ids, undo.before.pinned)}
                  >
                    <Undo2 />
                  </button>
                )}
                {changed && revision && proposal && anyProposed(proposal) && (
                  <button
                    className="fill use-all"
                    type="button"
                    disabled={busy}
                    onClick={() => void applyRevision(revision)}
                  >
                    <Check /> Apply all
                  </button>
                )}
                <Tune />
                <button
                  className="fill"
                  type="button"
                  disabled={held || ids.length >= 100}
                  onClick={() => void runStep(generate)}
                >
                  <Wand2 /> Generate
                </button>
              </>
            )}
          </div>
          {!ids.length && (
            <p className="blank">
              {library.length ? (
                "Generate, or add an album from your Library."
              ) : (
                <>
                  <a href="#/settings">Connect and sync Spotify</a> to fill your Library.
                </>
              )}
            </p>
          )}
          {lineup}
          {s.finalized ? (
            checks
          ) : (
            <>
              <Order order={ids} pinned={current.pinned} checks={desk.order_checks} apply={save} />
              {ids.length > 0 && checks}
            </>
          )}
        </section>

        {s.finalized ? (
          <section className="playlist">
            <div className="tools">
              <h2>Playlist</h2>
            </div>
            <div className="playlist-body">
              <Clock desk={desk} session={s} ghost={null} selected={null} onSelect={() => {}} />
              <div>
                <p className="playlist-name">
                  {playlistName(sessionTemplate(desk.playlist_names), s.starts_on).trim()}
                </p>
                {s.brief && <p className="playlist-brief">{s.brief}</p>}
                {isSent && leftOut(desk).length > 0 && (
                  <p className="playlist-brief">Not on Spotify yet: {leftOut(desk).join(", ")}</p>
                )}
              </div>
            </div>
            <div className="playlist-acts">
              {isSent && s.sent ? (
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
              {isSent ? (
                <button
                  type="button"
                  className="btn primary"
                  disabled={busy}
                  onClick={() => act("POST", "/spin-session/next", undefined, "Next session open.")}
                >
                  Start next session
                </button>
              ) : connected ? (
                <button
                  type="button"
                  className="btn primary"
                  disabled={busy || sending}
                  aria-busy={sending || undefined}
                  onClick={send}
                >
                  {sending && <LoaderCircle className="spinner" aria-hidden />}
                  {s.sent ? "Send again" : "Send to Spotify"}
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
                aria-selected={panel === "library"}
                onClick={() => show("library", false)}
              >
                <Disc3 />
                Library
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={panel === "maestro"}
                onClick={() => show("maestro", false)}
              >
                <Sparkles />
                Maestro
              </button>
            </div>
            <div className="maestro-pane">
              {panel === "maestro" && (
                <Refine
                  key={s.id}
                  ref={refine}
                  sessionId={s.id}
                  lineup={current}
                  draft={revision}
                  apply={applyRevision}
                  undo={undoApplied}
                />
              )}
              {panel === "maestro" && !ids.length && (
                <p className="blank">Generate a lineup first.</p>
              )}
            </div>
            <div hidden={panel !== "library"}>
              <div className="tools">
                <label>
                  <Search />
                  <input
                    type="search"
                    value={query}
                    placeholder="Artist or album"
                    aria-label="Search Library"
                    onChange={(e) => setQuery(e.target.value)}
                  />
                </label>
                <select
                  className="sort"
                  aria-label="Sort Library"
                  value={order}
                  onChange={(e) => sortBy(e.target.value as typeof order)}
                >
                  {LIBRARY_ORDERS.map(([id, name]) => (
                    <option key={id} value={id}>
                      {name}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  className="shuffle"
                  aria-label="Shuffle"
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
                  className="clear-filters"
                  onClick={() => {
                    setQuery("");
                    setFilter("");
                  }}
                >
                  <X />
                  Clear filters ({matches.length} matches)
                </button>
              )}
              <div className="album-grid">
                {sorted.slice(0, limit).map((a) => (
                  <div key={a.id} className="album-tile">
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
                  {library.length ? "No more matches." : "Your Library has no Spotify albums yet."}
                </p>
              )}
            </div>
          </section>
        )}
      </div>
    </main>
  );
}
