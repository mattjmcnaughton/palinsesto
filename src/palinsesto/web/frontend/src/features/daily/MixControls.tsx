import { SlidersHorizontal, X } from "lucide-react";
import { useRef, useState } from "react";
import { useStore } from "../../lib/store";
import "./controls.css";

const controls = [
  ["discovery", "Discovery", "Familiar", "Experimental"],
  ["era", "Release date", "Older", "Newer"],
  ["variety", "Genre variety", "Focused", "Eclectic"],
  ["album_length", "Album length", "Short", "Long"],
  ["track_length", "Avg. track length", "Short", "Long"],
  ["hours", "Target length", "1 hour", "12 hours"],
] as const;

export function MixControls() {
  const { desk, act, busy } = useStore();
  const dialog = useRef<HTMLDialogElement>(null);
  const [draft, setDraft] = useState(desk.mix_settings);
  const [error, setError] = useState("");
  return (
    <>
      <button
        type="button"
        className="tune"
        disabled={busy}
        aria-label="Tune mix and edit AGENTS.md"
        onClick={() => {
          setDraft(desk.mix_settings);
          setError("");
          dialog.current?.showModal();
        }}
      >
        <SlidersHorizontal />
        Tune
      </button>
      <dialog className="controls" ref={dialog} aria-labelledby="mix-title">
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            if (await act("PUT", "/mix-settings", draft, "Mix settings saved."))
              dialog.current?.close();
            else setError("Could not save your settings. Try again.");
          }}
        >
          <div className="control-heading">
            <h2 id="mix-title">Tune your mix</h2>
            <button type="button" aria-label="Close" onClick={() => dialog.current?.close()}>
              <X />
            </button>
          </div>
          <p>
            Auto-fill uses these settings across all days. Experimental favors artists you haven’t
            programmed before.
          </p>
          <div className="faders">
            {controls.map(([key, title, left, right]) => {
              const hours = key === "hours";
              const value = draft[key];
              const description = hours
                ? `${value} h`
                : value === 50
                  ? "Balanced"
                  : `${value < 50 ? left : right} ${Math.abs(value - 50) * 2}%`;
              return (
                <label key={key} className="fader">
                  <strong>
                    {title}
                    <span>{description}</span>
                  </strong>
                  <input
                    aria-label={title}
                    aria-valuetext={description}
                    type="range"
                    min={hours ? 1 : 0}
                    max={hours ? 12 : 100}
                    step={hours ? 1 : 5}
                    value={value}
                    onChange={(e) => setDraft({ ...draft, [key]: e.target.valueAsNumber })}
                  />
                  <span>
                    {left}
                    <span>{right}</span>
                  </span>
                </label>
              );
            })}
          </div>
          <div className="guide-heading">
            <label htmlFor="guidance">AGENTS.md</label>
            <a
              download="AGENTS.md"
              href={`data:text/markdown;charset=utf-8,${encodeURIComponent(draft.guidance)}`}
            >
              Download
            </a>
          </div>
          <p>Playlist guidance for the Producer. Auto-fill uses the sliders only.</p>
          <textarea
            id="guidance"
            maxLength={8000}
            rows={5}
            placeholder={
              "# Workdays\n- Start with an instrumental record.\n- Try a new label after lunch."
            }
            value={draft.guidance}
            onChange={(e) => setDraft({ ...draft, guidance: e.target.value })}
          />
          {error && <p role="alert">{error}</p>}
          <div className="control-actions">
            <button type="button" onClick={() => dialog.current?.close()}>
              Cancel
            </button>
            <button type="submit" disabled={busy}>
              {busy ? "Saving…" : "Save settings"}
            </button>
          </div>
        </form>
      </dialog>
    </>
  );
}
