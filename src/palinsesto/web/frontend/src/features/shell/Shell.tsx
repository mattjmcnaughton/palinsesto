import { Moon, Sun } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import {
  aircheck,
  artistNames,
  currentWeek,
  fmtClock,
  fmtDur,
  shortDate,
  spotifyLink,
  weekNumber,
  weekSeconds,
} from "../../lib/desk";
import { useStore } from "../../lib/store";
import { AircheckView } from "../aircheck/AircheckView";
import { LogBookView } from "../book/LogBookView";
import { DailyMix } from "../daily/DailyMix";
import { LibraryView } from "../library/LibraryView";
import { LogView } from "../log/LogView";
import { ProducerPanel } from "../producer/ProducerPanel";
import { SettingsView } from "../settings/SettingsView";

export type Screen = "daily" | "log" | "book" | "library" | "settings" | "aircheck";
export const SCREENS: [Screen, string, string][] = [
  ["daily", "Daily mixes", "#/"],
  ["log", "Weekly log", "#/log"],
  ["book", "Log book", "#/book"],
  ["library", "Library", "#/library"],
  ["settings", "Settings", "#/settings"],
];
/** Every address, including the aircheck, which the header lamp opens. */
export const ROUTES: Screen[] = [...SCREENS.map(([s]) => s), "aircheck"];

/** The desk: header, the current screen, and the command line with Send. */
export function Shell({
  screen,
  albumId,
  timeZone,
}: { screen: Screen; albumId?: string; timeZone: string }) {
  const { desk, act, busy, toast, dismiss } = useStore();
  const wk = currentWeek(desk);
  const total = weekSeconds(desk, wk);
  const sentIds = wk.sent?.album_ids.join();
  const linkedIds = wk.entries
    .filter((e) => desk.albums[e.album_id] && spotifyLink(desk.albums[e.album_id]))
    .map((e) => e.album_id)
    .join();
  const onAir = !!wk.sent && sentIds === linkedIds;
  const connected = desk.spotify.state === "connected";
  const today = new Date().toLocaleDateString("sv-SE", { timeZone });
  const air = aircheck(desk, today);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(dismiss, toast.error ? 9000 : 4500);
    return () => clearTimeout(t);
  }, [toast, dismiss]);

  const send = () =>
    act(
      "POST",
      "/spotify/send",
      undefined,
      `On air. Week ${weekNumber(desk, wk)} is a private Spotify playlist, ${fmtClock(total)}.`,
    );

  // Command line: find an album in the catalog and add it.
  // The Producer drawer, open across screens; Cmd/Ctrl+J toggles it.
  const [producer, setProducer] = useState(false);
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (e.key === "j" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        setProducer((open) => !open);
      }
    };
    document.addEventListener("keydown", on);
    return () => document.removeEventListener("keydown", on);
  }, []);

  // Light or dark: the system's until the header button picks one, kept on this device.
  const [dark, setDark] = useState(
    () =>
      document.documentElement.dataset.theme === "dark" ||
      (!document.documentElement.dataset.theme &&
        window.matchMedia("(prefers-color-scheme: dark)").matches),
  );
  const flipTheme = () => {
    const next = dark ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("palinsesto-theme", next);
    setDark(!dark);
  };

  const [q, setQ] = useState("");
  const [hit, setHit] = useState(0);
  const cmd = useRef<HTMLInputElement>(null);
  const matches = q.trim()
    ? Object.values(desk.albums)
        .filter(
          (a) =>
            !wk.entries.some((e) => e.album_id === a.id) &&
            `${artistNames(desk, a)} ${a.title}`.toLowerCase().includes(q.trim().toLowerCase()),
        )
        .slice(0, 7)
    : [];
  const addFromCmd = (id: string) => {
    void act("POST", "/log/entries", { album_id: id }, `Added ${desk.albums[id].title}.`);
    setQ("");
    setHit(0);
  };
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (e.key === "/" && !(e.target as HTMLElement).matches("input, textarea")) {
        e.preventDefault();
        cmd.current?.focus();
      }
    };
    document.addEventListener("keydown", on);
    return () => document.removeEventListener("keydown", on);
  }, []);

  return (
    <div className={screen === "daily" ? "app page" : screen === "aircheck" ? "app bare" : "app"}>
      <header>
        <a className="mark" href="#/">
          <svg width="34" height="34" viewBox="0 0 34 34" aria-hidden="true">
            <path
              d="M3 14v6M10 8v18M17 3v28M24 7v20M31 13v8"
              stroke="currentColor"
              strokeWidth="4.6"
              strokeLinecap="round"
            />
          </svg>
          Palinsesto
        </a>
        <nav>
          {SCREENS.map(([s, label, href]) => (
            <a key={s} href={href} aria-current={screen === s ? "page" : undefined}>
              {label}
            </a>
          ))}
        </nav>
        <div className="outs">
          <a
            href="#/aircheck"
            className="air-lamp"
            aria-current={screen === "aircheck" ? "page" : undefined}
            title={
              air.unrated
                ? `${air.unrated} aired ${air.unrated === 1 ? "album" : "albums"} to rate`
                : "Every aired album is rated"
            }
          >
            <span className={`lamp ${air.unrated ? "amber" : "on"}`} />
            <span className="air-label">Aircheck</span>
            {air.unrated > 0 && <b>{air.unrated}</b>}
          </a>
          <a href="#/settings">
            <span
              className={`lamp${connected ? " on" : desk.spotify.state === "error" ? " air" : ""}`}
            />
            <span className="out-label">{connected ? "Spotify connected" : "Connect Spotify"}</span>
          </a>
          <button
            type="button"
            className="theme-toggle"
            aria-label={dark ? "Use light mode" : "Use dark mode"}
            title={dark ? "Light mode" : "Dark mode"}
            onClick={flipTheme}
          >
            {dark ? <Sun aria-hidden="true" /> : <Moon aria-hidden="true" />}
          </button>
          <button
            type="button"
            className="btn producer-toggle"
            aria-expanded={producer}
            title="Producer (Cmd+J)"
            onClick={() => setProducer((open) => !open)}
          >
            Producer
          </button>
        </div>
      </header>

      {screen === "daily" ? (
        <DailyMix timeZone={timeZone} />
      ) : screen === "aircheck" ? (
        <AircheckView today={today} />
      ) : screen === "book" ? (
        <LogBookView />
      ) : screen === "library" ? (
        <LibraryView albumId={albumId} />
      ) : screen === "settings" ? (
        <SettingsView />
      ) : (
        <LogView key={wk.id} />
      )}

      {screen !== "daily" && screen !== "aircheck" && (
        <footer>
          <label className="cmd">
            <span>&gt;</span>
            <input
              ref={cmd}
              value={q}
              placeholder="Find an album in your library and press Enter to add"
              autoComplete="off"
              aria-label="Find an album"
              onChange={(e) => {
                setQ(e.target.value);
                setHit(0);
              }}
              onKeyDown={(e) => {
                if (e.key === "ArrowDown") {
                  e.preventDefault();
                  setHit((h) => Math.min(matches.length - 1, h + 1));
                } else if (e.key === "ArrowUp") {
                  e.preventDefault();
                  setHit((h) => Math.max(0, h - 1));
                } else if (e.key === "Enter" && matches[hit]) addFromCmd(matches[hit].id);
                else if (e.key === "Escape") {
                  setQ("");
                  cmd.current?.blur();
                }
              }}
            />
          </label>
          <div className="keys">
            <span>
              <kbd>J</kbd>
              <kbd>K</kbd>move
            </span>
            <span>
              <kbd>A</kbd>add
            </span>
            <span>
              <kbd>S</kbd>skip
            </span>
            <span>
              <kbd>X</kbd>pull
            </span>
            <span>
              <kbd>/</kbd>find
            </span>
          </div>
          <span className="send-state">
            {wk.sent
              ? onAir
                ? `On air since ${shortDate(wk.sent.at)}`
                : "Log changed since it was sent"
              : connected
                ? ""
                : "Connect Spotify in Settings to send"}
          </span>
          <button
            type="button"
            className="btn primary send"
            onClick={send}
            disabled={busy || !connected || !wk.entries.length}
          >
            {busy
              ? "Working"
              : wk.sent && !onAir
                ? "Update the Spotify playlist"
                : onAir
                  ? "Sent to Spotify"
                  : "Send to Spotify"}
          </button>
          {q.trim() && (
            <div className="results">
              {matches.length ? (
                matches.map((a, i) => (
                  <button
                    type="button"
                    key={a.id}
                    className="row"
                    aria-current={i === hit}
                    onMouseDown={(e) => {
                      e.preventDefault();
                      addFromCmd(a.id);
                    }}
                  >
                    <span className="t">
                      {artistNames(desk, a)}
                      <em>{a.title}</em>
                    </span>
                    <span className="d">{fmtDur(a.seconds)}</span>
                  </button>
                ))
              ) : (
                <p>
                  No album in your library matches “{q}”. Search Spotify from First plays to import
                  one.
                </p>
              )}
            </div>
          )}
        </footer>
      )}

      {producer && <ProducerPanel onClose={() => setProducer(false)} />}

      {toast && (
        <output className={`toast${toast.error ? " err" : ""}`} key={toast.id}>
          <span>{toast.msg}</span>
          <button type="button" onClick={dismiss}>
            Dismiss
          </button>
        </output>
      )}
    </div>
  );
}
