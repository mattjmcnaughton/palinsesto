import { SlidersHorizontal, X } from "lucide-react";
import { useRef, useState } from "react";
import { type DayTune, type Rules, type Tune as TuneSettings, openSession } from "../../lib/desk";
import { useStore } from "../../lib/store";
import { LIMITS, SLIDERS, sliderWords } from "../../lib/tune";
import "./tune.css";

/** Tune: the sliders, the limits and the guidance, saved together. On a
 *  `day` ahead, only that day's sliders. */
export function Tune({ day }: { day?: string }) {
  const { desk, act, busy } = useStore();
  const dialog = useRef<HTMLDialogElement>(null);
  // The day's own sliders, written ahead or set on the open session.
  const own = day
    ? (desk.upcoming_sessions.find((u) => u.starts_on === day)?.tune ?? null)
    : openSession(desk).tune;
  const shown: TuneSettings = { ...desk.usual_tune, ...own };
  const [draft, setDraft] = useState<TuneSettings>(shown);
  const [rules, setRules] = useState<Rules>(desk.rules);
  const [error, setError] = useState("");
  return (
    <>
      <button
        type="button"
        className="tune"
        disabled={busy}
        aria-label="Tune"
        onClick={() => {
          setDraft(shown);
          setRules(desk.rules);
          setError("");
          dialog.current?.showModal();
        }}
      >
        <SlidersHorizontal />
        Tune
      </button>
      <dialog className="controls" ref={dialog} aria-labelledby="tune-title">
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            const sliders = Object.fromEntries(SLIDERS.map(([k]) => [k, draft[k]])) as DayTune;
            let saved: boolean;
            if (day) {
              saved = await act(
                "PUT",
                `/upcoming-sessions/${day}`,
                { tune: sliders },
                "Tune saved.",
              );
            } else {
              if (rules.min_hours >= rules.max_hours) {
                setError("The minimum length must be shorter than the maximum.");
                return;
              }
              // A day with its own sliders keeps them there; the rest is the Workspace's.
              saved = own
                ? (await act("PUT", "/spin-session/tune", { tune: sliders })) &&
                  (await act(
                    "PUT",
                    "/tune",
                    { ...desk.usual_tune, guidance: draft.guidance, rules },
                    "Tune saved.",
                  ))
                : await act("PUT", "/tune", { ...draft, rules }, "Tune saved.");
            }
            if (saved) dialog.current?.close();
            else setError("Could not save. Try again.");
          }}
        >
          <div className="control-heading">
            <h2 id="tune-title">Tune</h2>
            <button type="button" aria-label="Close" onClick={() => dialog.current?.close()}>
              <X />
            </button>
          </div>
          <div className="sliders">
            {SLIDERS.map(([key, title, left, right]) => {
              const hours = key === "hours";
              const value = draft[key];
              const description = sliderWords(key, value);
              return (
                <label key={key} className="slider">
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
          {!day && (
            <>
              <h3 className="guide-heading">Limits</h3>
              <div className="fields limits">
                {LIMITS.map(([key, label, unit, min, max]) => {
                  const pct = key === "max_genre_share";
                  return (
                    <label key={key} className="field">
                      <span className="fl">{label}</span>
                      <input
                        type="number"
                        inputMode="numeric"
                        min={min}
                        max={max}
                        step={pct ? 5 : 1}
                        value={pct ? Math.round(rules[key] * 100) : rules[key]}
                        onChange={(e) => {
                          const v = Number(e.target.value);
                          if (!Number.isFinite(v) || v < min || v > max) return;
                          setRules({ ...rules, [key]: pct ? v / 100 : v });
                        }}
                      />
                      <span className="fh">{unit}</span>
                    </label>
                  );
                })}
                <label className="field check">
                  <input
                    type="checkbox"
                    checked={rules.no_repeat_artist}
                    onChange={(e) => setRules({ ...rules, no_repeat_artist: e.target.checked })}
                  />
                  <span className="fl">No artist twice in one session</span>
                </label>
              </div>
              <div className="guide-heading">
                <label htmlFor="guidance">Guidance</label>
                <a
                  download="AGENTS.md"
                  href={`data:text/markdown;charset=utf-8,${encodeURIComponent(draft.guidance)}`}
                >
                  Download
                </a>
              </div>
              <textarea
                id="guidance"
                maxLength={8000}
                rows={5}
                placeholder={
                  "# Workdays\n- Start with an instrumental album.\n- Try a new label after lunch."
                }
                value={draft.guidance}
                onChange={(e) => setDraft({ ...draft, guidance: e.target.value })}
              />
            </>
          )}
          {error && <p role="alert">{error}</p>}
          <div className="control-actions">
            {own && (
              <button
                type="button"
                disabled={busy}
                onClick={async () => {
                  const cleared = day
                    ? await act("PUT", `/upcoming-sessions/${day}`, { tune: null }, "Usual Tune.")
                    : await act("PUT", "/spin-session/tune", { tune: null }, "Usual Tune.");
                  if (cleared) dialog.current?.close();
                }}
              >
                Use usual Tune
              </button>
            )}
            <button type="button" onClick={() => dialog.current?.close()}>
              Cancel
            </button>
            <button type="submit" disabled={busy}>
              {busy ? "Saving…" : "Save"}
            </button>
          </div>
        </form>
      </dialog>
    </>
  );
}
