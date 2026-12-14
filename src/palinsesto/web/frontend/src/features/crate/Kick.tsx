// Kicking an album out of the crate, for a while or for good, and bringing it back.
import { X } from "lucide-react";
import { useEffect, useRef } from "react";
import { type Album, artistNames, shortDate } from "../../lib/desk";
import { useStore } from "../../lib/store";
import "./kick.css";

/** How long a kick lasts, in weeks; null is for good. */
export const KICKS = [
  [2, "2 weeks"],
  [4, "1 month"],
  [13, "3 months"],
  [26, "6 months"],
  [null, "For good"],
] as const;

export const kickedFor = (a: Album) =>
  a.kicked && (a.kicked.until ? `Out until ${shortDate(a.kicked.until)}` : "Out for good");

/** Asks how long to kick `album` out; closes on a choice, Escape or Cancel. */
export function KickDialog({ album, onClose }: { album: Album | null; onClose: () => void }) {
  const { desk, act, busy } = useStore();
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (album) dialog.current?.showModal();
    else if (dialog.current?.open) dialog.current.close();
  }, [album]);
  async function kick(weeks: number | null, label: string) {
    if (!album) return;
    const how = weeks ? `for ${label.toLowerCase()}` : "for good";
    if (
      await act("PUT", `/albums/${album.id}/kick`, { weeks }, `Kicked out ${album.title} ${how}.`)
    )
      onClose();
  }
  return (
    <dialog className="kick" ref={dialog} aria-labelledby="kick-title" onClose={onClose}>
      {album && (
        <>
          <div className="kick-head">
            <h2 id="kick-title">
              Kick out
              <span>
                {album.title} · {artistNames(desk, album)}
              </span>
            </h2>
            <button type="button" aria-label="Close" onClick={onClose}>
              <X />
            </button>
          </div>
          <div className="kick-options">
            {KICKS.map(([weeks, label]) => (
              <button
                type="button"
                key={label}
                className={weeks ? "btn" : "btn danger"}
                disabled={busy}
                onClick={() => void kick(weeks, label)}
              >
                {label}
              </button>
            ))}
          </div>
        </>
      )}
    </dialog>
  );
}

/** Bring a kicked album back into the crate now. */
export function useBringBack() {
  const { act } = useStore();
  return (a: Album) =>
    act("DELETE", `/albums/${a.id}/kick`, undefined, `${a.title} is back in the crate.`);
}
