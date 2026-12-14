import { Moon, Sun } from "lucide-react";
import { useEffect, useState } from "react";
import { Logo } from "../../components/Logo";
import { aircheck } from "../../lib/desk";
import { useStore } from "../../lib/store";
import { AircheckView } from "../aircheck/AircheckView";
import { LogBookView } from "../book/LogBookView";
import { DiscoverView } from "../discover/DiscoverView";
import { LibraryView } from "../library/LibraryView";
import { ProducerPanel } from "../producer/ProducerPanel";
import { SessionView } from "../session/SessionView";
import { SettingsView } from "../settings/SettingsView";

export type Screen = "session" | "discover" | "book" | "library" | "settings" | "aircheck";
export const SCREENS: [Screen, string, string][] = [
  ["session", "Session", "#/"],
  ["discover", "Discover", "#/discover"],
  ["book", "Log book", "#/book"],
  ["library", "Library", "#/library"],
  ["settings", "Settings", "#/settings"],
];
/** Every address, including the aircheck, which the header lamp opens. */
export const ROUTES: Screen[] = [...SCREENS.map(([s]) => s), "aircheck"];

/** The desk: header and the current screen. */
export function Shell({
  screen,
  albumId,
  timeZone,
}: { screen: Screen; albumId?: string; timeZone: string }) {
  const { desk, toast, dismiss } = useStore();
  const connected = desk.spotify.state === "connected";
  const today = new Date().toLocaleDateString("sv-SE", { timeZone });
  const air = aircheck(desk, today);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(dismiss, toast.error ? 9000 : 4500);
    return () => clearTimeout(t);
  }, [toast, dismiss]);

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

  return (
    <div
      className={
        screen === "session"
          ? "app page"
          : screen === "aircheck" || screen === "discover"
            ? "app bare"
            : "app"
      }
    >
      <header>
        <a className="mark" href="#/">
          <Logo />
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

      {screen === "aircheck" ? (
        <AircheckView today={today} />
      ) : screen === "discover" ? (
        <DiscoverView />
      ) : screen === "book" ? (
        <LogBookView />
      ) : screen === "library" ? (
        <LibraryView albumId={albumId} />
      ) : screen === "settings" ? (
        <SettingsView />
      ) : (
        <SessionView />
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
