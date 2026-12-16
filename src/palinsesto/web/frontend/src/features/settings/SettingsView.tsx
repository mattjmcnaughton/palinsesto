import { useState } from "react";
import { useStore } from "../../lib/store";
import { ApiKeys } from "./ApiKeys";
import { PlaylistNames } from "./PlaylistNames";
import { PublicProfile } from "./PublicProfile";
import { SchedulesPanel } from "./Schedules";
import { Sources } from "./Sources";
import { SpotifySetup } from "./SpotifySetup";

/** The logo's spines that can be the accent; jazz stays out because amber means waiting on you. */
const ACCENTS = [
  ["electronic", "Blue"],
  ["rock", "Pink"],
  ["rnb", "Coral"],
  ["ambient", "Green"],
] as const;

export function SettingsView() {
  const { desk } = useStore();
  // Kept on this device, like light or dark; index.html applies it before the first paint.
  const [accent, setAccent] = useState(document.documentElement.dataset.accent ?? "electronic");
  const pickAccent = (key: string) => {
    document.documentElement.dataset.accent = key;
    localStorage.setItem("palinsesto-accent", key);
    setAccent(key);
  };

  const exportJson = () => {
    const { artists, albums, spin_sessions } = desk;
    const blob = new Blob([JSON.stringify({ artists, albums, spin_sessions }, null, 2)], {
      type: "application/json",
    });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "palinsesto-library.json";
    a.click();
    URL.revokeObjectURL(a.href);
  };

  return (
    <main className="v-settings">
      <section className="pane">
        <div className="settings">
          <h1>Settings</h1>

          <h2>Services</h2>
          <SpotifySetup />

          <h2>Schedules</h2>
          <SchedulesPanel />

          <h2>Playlist names</h2>
          <PlaylistNames />

          <h2>Public profile</h2>
          <PublicProfile />

          <h2>Genre tagging</h2>
          <Sources />

          <h2>Agents</h2>
          <ApiKeys />

          <h2 id="accent-h">Accent</h2>
          <div className="accents" role="radiogroup" aria-labelledby="accent-h">
            {ACCENTS.map(([key, name]) => (
              <label key={key}>
                <input
                  type="radio"
                  name="accent"
                  value={key}
                  checked={accent === key}
                  onChange={() => pickAccent(key)}
                  style={{ "--sw": `var(--g-${key})` } as React.CSSProperties}
                />
                {name}
              </label>
            ))}
          </div>

          <h2>Data</h2>
          <div className="row-btns">
            <button type="button" className="btn" onClick={exportJson}>
              Export library and history
            </button>
          </div>
        </div>
      </section>
    </main>
  );
}
