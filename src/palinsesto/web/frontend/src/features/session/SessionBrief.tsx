import { type Ref, useEffect, useId, useImperativeHandle, useRef, useState } from "react";
import { openSession } from "../../lib/desk";
import { useStore } from "../../lib/store";

/** Saves what the field holds, after any save under way; false when a save
 *  failed. A step waits for it, so it runs on the brief the owner wrote. */
export interface BriefHandle {
  flush: () => Promise<boolean>;
}

const tidy = (brief: string) => brief.split(/\s+/).filter(Boolean).join(" ");

/** The open session's brief: one line of mood the Producer reads beside the guidance. */
export function SessionBrief({
  disabled = false,
  onSaving,
  ref,
}: {
  disabled?: boolean;
  /** True from a save's start to its end, so a step clicked meanwhile can wait for it. */
  onSaving?: (saving: boolean) => void;
  ref?: Ref<BriefHandle>;
}) {
  const { desk, act } = useStore();
  const wk = openSession(desk);
  const id = useId();
  const [draft, setDraft] = useState(wk.brief);
  const typed = useRef(draft);
  typed.current = draft;
  const stored = useRef(wk.brief);
  const queue = useRef<Promise<boolean> | null>(null);

  // Follow the stored brief unless the owner is editing this session's.
  const shown = useRef({ id: wk.id, brief: wk.brief });
  useEffect(() => {
    const was = shown.current;
    shown.current = { id: wk.id, brief: wk.brief };
    stored.current = wk.brief;
    setDraft((d) =>
      was.id !== wk.id || tidy(d) === was.brief || tidy(d) === wk.brief ? wk.brief : d,
    );
  }, [wk.id, wk.brief]);

  const save = () => {
    const put = async () => {
      const brief = tidy(typed.current);
      if (brief === stored.current) return true;
      const ok = await act(
        "PUT",
        "/spin-session/brief",
        { brief },
        brief ? "Brief set." : "Brief cleared.",
      );
      if (ok) stored.current = brief;
      return ok;
    };
    // After a failed save, wait for the owner instead of trying again at once.
    const mine = (queue.current ?? Promise.resolve(true)).then((ok) => ok && put());
    queue.current = mine;
    onSaving?.(true);
    void mine.finally(() => {
      if (queue.current !== mine) return;
      queue.current = null;
      onSaving?.(false);
    });
    return mine;
  };
  useImperativeHandle(ref, () => ({ flush: save }));

  return (
    <form
      className="brief"
      onSubmit={(e) => {
        e.preventDefault();
        e.currentTarget.querySelector("input")?.blur();
      }}
    >
      <label htmlFor={id}>Brief</label>
      <input
        id={id}
        value={draft}
        maxLength={200}
        disabled={disabled}
        enterKeyHint="done"
        autoComplete="off"
        placeholder="Such as long drives, nothing after 1990"
        onChange={(e) => setDraft(e.target.value)}
        onBlur={() => {
          setDraft(tidy(draft));
          void save();
        }}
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
