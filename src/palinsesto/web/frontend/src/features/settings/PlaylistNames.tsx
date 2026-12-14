import { useRef, useState } from "react";
import { openSession } from "../../lib/desk";
import {
  DEFAULT_NAME,
  TOKENS,
  hasToken,
  playlistName,
  sessionTemplate,
} from "../../lib/playlistNames";
import { useStore } from "../../lib/store";

/** Settings > Playlist names: the template for what Send calls a session's playlist. */
export function PlaylistNames() {
  const { desk, act, busy } = useStore();
  const saved = sessionTemplate(desk.playlist_names);
  const [draft, setDraft] = useState(saved);
  const input = useRef<HTMLInputElement>(null);
  const day = openSession(desk).starts_on;
  const valid = hasToken(draft);
  const dirty = draft !== saved;

  // Put a token at the caret, with a space if needed.
  const insert = (token: string) => {
    const start = input.current?.selectionStart ?? draft.length;
    const end = input.current?.selectionEnd ?? draft.length;
    const before = draft.slice(0, start);
    const gap = before && /[A-Za-z]$/.test(before) ? " " : "";
    setDraft(before + gap + token + draft.slice(end));
    const caret = start + gap.length + token.length;
    requestAnimationFrame(() => {
      input.current?.focus();
      input.current?.setSelectionRange(caret, caret);
    });
  };

  return (
    <div className="names">
      <label className="name-field">
        <span className="fl">Session playlist</span>
        <input
          ref={input}
          className="name-in"
          value={draft}
          maxLength={100}
          autoCapitalize="off"
          autoCorrect="off"
          autoComplete="off"
          spellCheck={false}
          enterKeyHint="done"
          onChange={(e) => setDraft(e.target.value)}
        />
        <span className="name-preview" aria-live="polite">
          {valid ? (
            <>
              <span className="dim">Spotify shows </span>
              <strong>{playlistName(draft, day).trim()}</strong>
            </>
          ) : (
            <span className="warn">Add a date token, such as YYYY.</span>
          )}
        </span>
      </label>
      <div className="tokens">
        <span className="fh">Add to the name</span>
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
              <span>{playlistName(t.token, day)}</span>
            </button>
          ))}
        </div>
      </div>
      <div className="row-btns">
        <button
          type="button"
          className="btn primary"
          disabled={!dirty || !valid || busy}
          onClick={() => act("PUT", "/playlist-names", { session: draft }, "Playlist name saved.")}
        >
          Save name
        </button>
        {dirty && (
          <button type="button" className="btn" onClick={() => setDraft(saved)}>
            Discard changes
          </button>
        )}
        {draft !== DEFAULT_NAME && (
          <button type="button" className="btn" onClick={() => setDraft(DEFAULT_NAME)}>
            Use the default
          </button>
        )}
      </div>
    </div>
  );
}
