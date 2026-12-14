import { useEffect, useId, useState } from "react";
import { currentWeek, weekNumber } from "../../lib/desk";
import { useStore } from "../../lib/store";

/** The open week's brief: one line of mood the Producer reads beside the guidance. */
export function WeekBrief() {
  const { desk, act } = useStore();
  const wk = currentWeek(desk);
  const id = useId();
  const [draft, setDraft] = useState(wk.brief);
  useEffect(() => setDraft(wk.brief), [wk.brief]);

  const save = () => {
    const brief = draft.split(/\s+/).filter(Boolean).join(" ");
    setDraft(brief);
    if (brief !== wk.brief)
      void act(
        "PUT",
        "/log/brief",
        { brief },
        brief ? "Brief set. The Producer reads it." : "Brief cleared.",
      );
  };

  return (
    <form
      className="brief"
      onSubmit={(e) => {
        e.preventDefault();
        e.currentTarget.querySelector("input")?.blur();
      }}
    >
      <label htmlFor={id}>Week {weekNumber(desk, wk)} brief</label>
      <input
        id={id}
        value={draft}
        maxLength={200}
        enterKeyHint="done"
        autoComplete="off"
        placeholder="Such as long drives, nothing after 1990"
        onChange={(e) => setDraft(e.target.value)}
        onBlur={save}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            // Undo the edit without closing the Producer drawer around it.
            e.stopPropagation();
            const input = e.currentTarget;
            setDraft(wk.brief);
            requestAnimationFrame(() => input.blur());
          }
        }}
      />
    </form>
  );
}
