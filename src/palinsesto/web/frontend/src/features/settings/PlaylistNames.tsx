import { useRef, useState } from "react";
import {
  DEFAULT_NAMES,
  type PlaylistNames as Names,
  type PlaylistKind,
  TOKENS,
  hasToken,
  playlistName,
} from "../../lib/playlistNames";
import { useStore } from "../../lib/store";

const KINDS: { kind: PlaylistKind; label: string; help: string }[] = [
  { kind: "weekly", label: "Weekly playlist", help: "Dated by the Monday the week starts." },
  { kind: "daily", label: "Daily playlist", help: "Dated by its day." },
];
const same = (a: Names, b: Names) => a.weekly === b.weekly && a.daily === b.daily;

/** Settings > Playlist names: templates for what Send calls each playlist. */
export function PlaylistNames() {
  const { desk, act, busy } = useStore();
  const saved = desk.playlist_names;
  const [draft, setDraft] = useState<Names>(saved);
  const [focus, setFocus] = useState<PlaylistKind>("weekly");
  const inputs = useRef<Partial<Record<PlaylistKind, HTMLInputElement | null>>>({});
  const week = desk.weeks[desk.weeks.length - 1].starts_on;
  const today = new Date().toLocaleDateString("sv-SE");
  const dates: Record<PlaylistKind, string> = { weekly: week, daily: today };
  const valid = hasToken(draft.weekly) && hasToken(draft.daily);
  const dirty = !same(draft, saved);

  // Put a token at the caret of the field last used, with a space if needed.
  const insert = (token: string) => {
    const input = inputs.current[focus];
    const value = draft[focus];
    const start = input?.selectionStart ?? value.length;
    const end = input?.selectionEnd ?? value.length;
    const before = value.slice(0, start);
    const gap = before && /[A-Za-z]$/.test(before) ? " " : "";
    const next = before + gap + token + value.slice(end);
    setDraft({ ...draft, [focus]: next });
    const caret = start + gap.length + token.length;
    requestAnimationFrame(() => {
      input?.focus();
      input?.setSelectionRange(caret, caret);
    });
  };

  return (
    <div className="names">
      {KINDS.map(({ kind, label, help }) => {
        const template = draft[kind];
        const dated = hasToken(template);
        return (
          <label key={kind} className="name-field">
            <span className="fl">{label}</span>
            <input
              ref={(el) => {
                inputs.current[kind] = el;
              }}
              className="name-in"
              value={template}
              maxLength={100}
              autoCapitalize="off"
              autoCorrect="off"
              autoComplete="off"
              spellCheck={false}
              enterKeyHint="done"
              onFocus={() => setFocus(kind)}
              onChange={(e) => setDraft({ ...draft, [kind]: e.target.value })}
            />
            <span className="name-preview" aria-live="polite">
              {dated ? (
                <>
                  <span className="dim">Spotify shows </span>
                  <strong>{playlistName(template, dates[kind]).trim()}</strong>
                </>
              ) : (
                <span className="warn">
                  Add a date, such as YYYY or DD, so each one is named apart.
                </span>
              )}
            </span>
            <span className="fh">{help}</span>
          </label>
        );
      })}
      <div className="tokens">
        <span className="fh">
          Tap to add to the {focus === "weekly" ? "weekly" : "daily"} name. Tokens count only as
          whole words, so “Mix” stays as written.
        </span>
        <div className="token-row">
          {TOKENS.map((t) => (
            <button
              key={t.token}
              type="button"
              className="token"
              title={t.label}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => insert(t.token)}
            >
              <code>{t.token}</code>
              <span>{playlistName(t.token, dates[focus])}</span>
            </button>
          ))}
        </div>
      </div>
      <div className="row-btns">
        <button
          type="button"
          className="btn primary"
          disabled={!dirty || !valid || busy}
          onClick={() => act("PUT", "/playlist-names", draft, "Playlist names saved.")}
        >
          Save names
        </button>
        {dirty && (
          <button type="button" className="btn" onClick={() => setDraft(saved)}>
            Discard changes
          </button>
        )}
        {!same(draft, DEFAULT_NAMES) && (
          <button type="button" className="btn" onClick={() => setDraft(DEFAULT_NAMES)}>
            Use the defaults
          </button>
        )}
      </div>
    </div>
  );
}
