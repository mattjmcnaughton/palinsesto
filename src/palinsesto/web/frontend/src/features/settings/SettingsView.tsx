import { useState } from "react";
import type { Rules } from "../../lib/desk";
import { useStore } from "../../lib/store";
import { ApiKeys } from "./ApiKeys";
import { PlaylistNames } from "./PlaylistNames";
import { PublicProfile } from "./PublicProfile";
import { SchedulesPanel } from "./Schedules";
import { Sources } from "./Sources";
import { SpotifySetup } from "./SpotifySetup";

type NumKey = { [K in keyof Rules]: Rules[K] extends number ? K : never }[keyof Rules];
const FIELDS: {
  key: NumKey;
  label: string;
  help: string;
  min: number;
  max: number;
  step?: number;
  pct?: boolean;
}[] = [
  {
    key: "min_hours",
    label: "Minimum length",
    help: "Hours",
    min: 1,
    max: 12,
  },
  {
    key: "max_hours",
    label: "Maximum length",
    help: "Hours",
    min: 2,
    max: 16,
  },
  {
    key: "min_new_releases",
    label: "New releases each session",
    help: "New releases by your artists",
    min: 0,
    max: 10,
  },
  {
    key: "min_first_plays",
    label: "First plays each session",
    help: "Artists never played",
    min: 0,
    max: 10,
  },
  {
    key: "min_favourites",
    label: "Five-star albums each session",
    help: "Albums rated five stars",
    min: 0,
    max: 10,
  },
  {
    key: "max_genre_share",
    label: "Largest genre share",
    help: "Percent of the session",
    min: 10,
    max: 100,
    step: 5,
    pct: true,
  },
  {
    key: "favourite_cooldown_weeks",
    label: "Five-star cooldown",
    help: "Weeks before it returns",
    min: 1,
    max: 52,
  },
  {
    key: "new_release_window_days",
    label: "New release window",
    help: "Days a release stays new",
    min: 7,
    max: 90,
  },
];

/** The logo's spines that can be the accent; jazz stays out because amber means waiting on you. */
const ACCENTS = [
  ["electronic", "Blue"],
  ["rock", "Pink"],
  ["rnb", "Coral"],
  ["ambient", "Green"],
] as const;

export function SettingsView() {
  const { desk, act } = useStore();
  const [draft, setDraft] = useState<Rules>(desk.rules);
  // Kept on this device, like light or dark; index.html applies it before the first paint.
  const [accent, setAccent] = useState(document.documentElement.dataset.accent ?? "electronic");
  const pickAccent = (key: string) => {
    document.documentElement.dataset.accent = key;
    localStorage.setItem("palinsesto-accent", key);
    setAccent(key);
  };
  const dirty = JSON.stringify(draft) !== JSON.stringify(desk.rules);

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

          <h2>Rules</h2>
          <div className="fields">
            {FIELDS.map((f) => (
              <label key={f.key} className="field">
                <span className="fl">{f.label}</span>
                <input
                  type="number"
                  min={f.min}
                  max={f.max}
                  step={f.step ?? 1}
                  value={f.pct ? Math.round(draft[f.key] * 100) : draft[f.key]}
                  onChange={(e) => {
                    const v = Number(e.target.value);
                    if (!Number.isFinite(v) || v < f.min || v > f.max) return;
                    setDraft({ ...draft, [f.key]: f.pct ? v / 100 : v });
                  }}
                />
                <span className="fh">{f.help}</span>
              </label>
            ))}
            <label className="field check">
              <input
                type="checkbox"
                checked={draft.no_repeat_artist}
                onChange={(e) => setDraft({ ...draft, no_repeat_artist: e.target.checked })}
              />
              <span className="fl">No artist twice in one session</span>
            </label>
          </div>
          <div className="row-btns pad-top">
            <button
              type="button"
              className="btn primary"
              disabled={!dirty}
              onClick={() => act("PUT", "/rules", draft, "Rules saved.")}
            >
              Save rules
            </button>
            {dirty && (
              <button type="button" className="btn" onClick={() => setDraft(desk.rules)}>
                Discard changes
              </button>
            )}
          </div>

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
