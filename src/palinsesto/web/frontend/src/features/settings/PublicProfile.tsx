import { useState } from "react";
import type { PublicProfile as Profile, ProfileSection } from "../../lib/desk";
import { useStore } from "../../lib/store";
import { CopyField } from "./SpotifySetup";

const SECTIONS: [ProfileSection, string][] = [
  ["session", "Latest session"],
  ["five_stars", "Five stars"],
  ["most_played", "Most played"],
];
const HANDLE = /^[a-z0-9][a-z0-9-]{0,28}[a-z0-9]$/;

/** Settings > Public profile: the page at /p/{handle}, off until the owner turns it on. */
export function PublicProfile() {
  const { desk, act, busy } = useStore();
  const saved = desk.public_profile;
  const [draft, setDraft] = useState<Profile>(saved);
  const dirty = JSON.stringify(draft) !== JSON.stringify(saved);
  const valid = HANDLE.test(draft.handle) || (!draft.on && !draft.handle);
  const link = `${window.location.origin}/p/${saved.handle}`;
  const toggle = (id: ProfileSection, on: boolean) =>
    setDraft({
      ...draft,
      sections: SECTIONS.map(([s]) => s).filter((s) =>
        s === id ? on : draft.sections.includes(s),
      ),
    });

  return (
    <div className="names profile">
      <label className="field check">
        <input
          type="checkbox"
          checked={draft.on}
          onChange={(e) => setDraft({ ...draft, on: e.target.checked })}
        />
        <span className="fl">Public profile on</span>
      </label>
      <label className="name-field">
        <span className="fl">Address</span>
        <input
          className="name-in"
          value={draft.handle}
          maxLength={30}
          placeholder="your-name"
          autoCapitalize="off"
          autoCorrect="off"
          autoComplete="off"
          spellCheck={false}
          onChange={(e) => setDraft({ ...draft, handle: e.target.value.toLowerCase() })}
        />
        <span className="name-preview" aria-live="polite">
          {!valid ? (
            <span className="warn">Use 2 to 30 lowercase letters, digits or hyphens.</span>
          ) : (
            draft.handle && <span className="dim">/p/{draft.handle}</span>
          )}
        </span>
      </label>
      <label className="name-field">
        <span className="fl">Name</span>
        <input
          className="name-in"
          value={draft.name}
          maxLength={60}
          autoComplete="off"
          onChange={(e) => setDraft({ ...draft, name: e.target.value })}
        />
      </label>
      <fieldset className="profile-sections">
        <legend className="fl">Sections</legend>
        {SECTIONS.map(([id, label]) => (
          <label key={id} className="field check">
            <input
              type="checkbox"
              checked={draft.sections.includes(id)}
              onChange={(e) => toggle(id, e.target.checked)}
            />
            <span className="fl">{label}</span>
          </label>
        ))}
      </fieldset>
      {saved.on && !dirty && <CopyField value={link} label="Public profile address" />}
      <div className="row-btns">
        <button
          type="button"
          className="btn primary"
          disabled={!dirty || !valid || busy}
          onClick={() =>
            act(
              "PUT",
              "/public-profile",
              draft,
              draft.on ? "Public profile saved." : "Public profile off.",
            )
          }
        >
          Save profile
        </button>
        {dirty && (
          <button type="button" className="btn" onClick={() => setDraft(saved)}>
            Discard changes
          </button>
        )}
      </div>
    </div>
  );
}
