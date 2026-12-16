import { useQueryClient } from "@tanstack/react-query";
import { Moon, Sun } from "lucide-react";
import { useEffect, useState, useSyncExternalStore } from "react";
import { Logo } from "../../components/Logo";
import { toRate } from "../../lib/desk";
import { useStore } from "../../lib/store";
import { type Discover, DiscoverView } from "../discover/DiscoverView";
import { HistoryView } from "../history/HistoryView";
import { LibraryView } from "../library/LibraryView";
import { MaestroPanel } from "../maestro/MaestroPanel";
import { SessionView } from "../session/SessionView";
import { SettingsView } from "../settings/SettingsView";

export type Screen = "session" | "discover" | "history" | "library" | "settings";
export const SCREENS: [Screen, string, string][] = [
  ["session", "Session", "#/"],
  ["discover", "Discover", "#/discover"],
  ["history", "History", "#/history"],
  ["library", "Library", "#/library"],
  ["settings", "Settings", "#/settings"],
];
export const ROUTES: Screen[] = SCREENS.map(([s]) => s);
/** Addresses from before History, so an old bookmark still lands on it. */
export const MOVED: Record<string, Screen> = { book: "history", aircheck: "history" };

/** The header and the current screen. */
export function Shell({
  screen,
  albumId,
  day,
  timeZone,
}: { screen: Screen; albumId?: string; day?: string; timeZone: string }) {
  const { desk, workspaceId, toast, dismiss } = useStore();
  const connected = desk.spotify.state === "connected";
  const today = new Date().toLocaleDateString("sv-SE", { timeZone });
  const unrated = toRate(desk, today).unrated;
  // Discover's own read, once that screen has loaded it, is fresher than the
  // desk's. Read from the cache, so the header never fetches it or sets its options.
  const client = useQueryClient();
  const discover = useSyncExternalStore(
    (changed) => client.getQueryCache().subscribe(changed),
    () => client.getQueryData<Discover>(["discover", workspaceId]),
  );
  const waiting = discover?.waiting.length ?? desk.discover_waiting;

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(dismiss, toast.error ? 9000 : 4500);
    return () => clearTimeout(t);
  }, [toast, dismiss]);

  // The Maestro drawer, open across screens; Cmd/Ctrl+J toggles it.
  const [maestro, setMaestro] = useState(false);
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (e.key === "j" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        setMaestro((open) => !open);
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
          : screen === "history" || screen === "discover"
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
              {s === "history" && unrated > 0 && (
                <b title={`${unrated} ${unrated === 1 ? "album" : "albums"} to rate`}>{unrated}</b>
              )}
              {s === "discover" && waiting > 0 && (
                <b title={`${waiting} ${waiting === 1 ? "album" : "albums"} waiting`}>{waiting}</b>
              )}
            </a>
          ))}
        </nav>
        <div className="outs">
          <a href="#/settings">
            <span
              className={`lamp${connected ? " on" : desk.spotify.state === "error" ? " err" : ""}`}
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
            className="btn maestro-toggle"
            aria-expanded={maestro}
            title="Maestro (Cmd+J)"
            onClick={() => setMaestro((open) => !open)}
          >
            Maestro
          </button>
        </div>
      </header>

      {screen === "discover" ? (
        <DiscoverView />
      ) : screen === "history" ? (
        <HistoryView today={today} />
      ) : screen === "library" ? (
        <LibraryView albumId={albumId} />
      ) : screen === "settings" ? (
        <SettingsView />
      ) : (
        <SessionView day={day} today={today} />
      )}

      {maestro && <MaestroPanel onClose={() => setMaestro(false)} />}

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
