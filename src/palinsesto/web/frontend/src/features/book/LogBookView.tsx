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
  openSession,
  sessionSeconds,
  sessionTitle,
  shortDate,
} from "../../lib/desk";
import { useStore } from "../../lib/store";
import { RatingsBook } from "./RatingsBook";

/** Artist standing from the latest verdict on any of their albums in a closed
 *  session. Neutral says nothing about the artist. */
export function rotationGroups(desk: Desk) {
  const marks = [
    ...desk.spin_sessions
      .filter((w) => w.closed)
      .flatMap((w) =>
        w.entries.map((e) => ({
          when: w.starts_on,
          album: e.album_id,
          verdict: e.verdict,
          label: w.name || dayLabel(w.starts_on),
        })),
      ),
  ].sort((a, b) => a.when.localeCompare(b.when));
  const latest: Record<string, { verdict: Verdict; when: string; label: string }> = {};
  for (const m of marks) {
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

export function LogBookView() {
  const { desk, act } = useStore();
  const wk = openSession(desk);
  const closed = desk.spin_sessions.filter((w) => w.closed).reverse();
  const [open, setOpen] = useState<string | null>(
    closed.find((w) => w.entries.some((e) => !e.verdict))?.id ?? closed[0]?.id ?? null,
  );

  const strip = (w: SpinSession) => {
    const t = sessionSeconds(desk, w) || 1;
    return (
      <span className="strip">
        {w.entries.map((e) => {
          const a = desk.albums[e.album_id];
          return a ? (
            <i key={e.album_id} style={{ flex: a.seconds / t, background: genreColor(a.genre) }} />
          ) : null;
        })}
      </span>
    );
  };

  const entryPath = (w: SpinSession, albumId: string) =>
    `/spin-sessions/${w.id}/entries/${albumId}`;

  return (
    <main className="v-book">
      <section className="pane">
        <div className="ph">
          <h2>Log book</h2>
        </div>
        <a className="wk draft" href="#/">
          <span className="w">{sessionTitle(wk)}</span>
          <span className="dim">{dayLabel(wk.starts_on)}</span>
          <span className="mono">{fmtClock(sessionSeconds(desk, wk))}</span>
          <span>{wk.entries.length} albums</span>
          {strip(wk)}
          <span className="vc">
            <span>
              <span className={`lamp ${wk.sent ? "air" : "amber"}`} />
              {wk.sent ? "On air" : "Open"}
            </span>
          </span>
          <span className="chev">›</span>
        </a>
        {closed.map((w) => {
          const isOpen = open === w.id;
          const c = (v: Verdict) => w.entries.filter((e) => e.verdict === v).length;
          const un = w.entries.filter((e) => !e.verdict).length;
          return (
            <div key={w.id}>
              <button
                type="button"
                className="wk"
                aria-expanded={isOpen}
                onClick={() => setOpen(isOpen ? null : w.id)}
              >
                <span className="w">{sessionTitle(w)}</span>
                <span className="dim">{dayLabel(w.starts_on)}</span>
                <span className="mono">{fmtClock(sessionSeconds(desk, w))}</span>
                <span>{w.entries.length} albums</span>
                {strip(w)}
                <span className="vc">
                  {(
                    [
                      ["favourite", "favourite"],
                      ["keep", "kept"],
                      ["neutral", "neutral"],
                      ["not_for_me", "not for me"],
                    ] as const
                  ).map(([v, word]) =>
                    c(v) > 0 ? (
                      <span key={v}>
                        {c(v)} {word}
                      </span>
                    ) : null,
                  )}
                  {un > 0 && <span className="unrated">{un} unrated</span>}
                </span>
                <span className="chev">›</span>
              </button>
              {isOpen && (
                <div className="wk-items">
                  {w.sent && <p className="sent">Sent to Spotify on {shortDate(w.sent.at)}</p>}
                  {w.entries.map((e) => {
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
                                void act("PATCH", entryPath(w, a.id), { note: ev.target.value });
                            }}
                          />
                        </div>
                        <i
                          className="dot"
                          style={{ background: genreColor(a.genre) }}
                          title={genreName(a.genre)}
                        />
                        <span className="mono dim">{fmtDur(a.seconds)}</span>
                        <fieldset className="vs" aria-label="Verdict">
                          {VERDICTS.map(([v, l]) => (
                            <button
                              type="button"
                              key={v}
                              className={v === "not_for_me" ? "not_for_me" : ""}
                              aria-pressed={e.verdict === v}
                              onClick={() =>
                                act(
                                  "PATCH",
                                  entryPath(w, a.id),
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
        {!closed.length && <p className="empty">No sent sessions yet.</p>}
      </section>

      <section className="pane rot">
        <div className="ph">
          <h2>Ratings book</h2>
        </div>
        <RatingsBook desk={desk} />
        <h2 className="rb-standing">Standing</h2>
        {rotationGroups(desk).map((g) => (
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
