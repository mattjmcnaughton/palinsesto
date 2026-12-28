// Stars, Missed, the artist marks and Play again soon, Must include or Keep all week,
// shared by To rate, Past sessions, the album page and Find.
import { type ReactNode, useRef, useState } from "react";
import type { Again, ArtistMark, Entry, Stars } from "../../lib/desk";
import { useStore } from "../../lib/store";
import "./rating.css";

export type Rating = Pick<Entry, "stars" | "missed">;
const STARS: Stars[] = [1, 2, 3, 4, 5];
const NONE: Rating = { stars: null, missed: false };

/** Shows a tap at once; the desk the write returns confirms it. Each tap gets a
 *  number, so an earlier tap's answer leaves a later one showing. */
function usePending<T>() {
  const [pending, setPending] = useState<Record<string, { value: T; tap: number }>>({});
  const taps = useRef(0);
  const shown = (key: string, value: T) => (key in pending ? pending[key].value : value);
  const send = async (key: string, value: T, write: () => Promise<unknown>) => {
    const tap = ++taps.current;
    setPending((p) => ({ ...p, [key]: { value, tap } }));
    await write();
    setPending((p) => {
      if (p[key]?.tap !== tap) return p;
      const { [key]: _, ...rest } = p;
      return rest;
    });
  };
  return { shown, send };
}

/** Entry ratings as tapped: `shown` gives what to draw, `rate` sends a new one
 *  to the entry's PATCH path. */
export function useRatings() {
  const { act } = useStore();
  const { shown, send } = usePending<Rating>();
  return {
    shown: (path: string, e: Rating) => shown(path, { stars: e.stars, missed: e.missed }),
    rate: (path: string, next: Rating) =>
      send(path, next, () =>
        act(
          "PATCH",
          path,
          next.missed
            ? { missed: true }
            : next.stars
              ? { stars: next.stars }
              : { clear_rating: true },
        ),
      ),
  };
}

const Star = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <path d="M12 2.8l2.8 5.8 6.4.8-4.7 4.4 1.2 6.3L12 17l-5.7 3.1 1.2-6.3-4.7-4.4 6.4-.8z" />
  </svg>
);

/** Five star keys and Missed. Tapping the lit top star, or Missed again, clears. */
export function StarKeys({
  title,
  value,
  onRate,
  compact = false,
}: {
  title: string;
  value: Rating;
  onRate: (next: Rating) => void;
  compact?: boolean;
}) {
  const stars = value.stars ?? 0;
  return (
    <fieldset
      className={`star-keys${compact ? " compact" : ""}${value.missed ? " missed" : ""}`}
      aria-label={`Rating of ${title}`}
    >
      {STARS.map((n) => (
        <button
          type="button"
          key={n}
          className={`star${n <= stars ? " lit" : ""}`}
          aria-label={n === 1 ? "1 star" : `${n} stars`}
          aria-pressed={value.stars === n}
          onClick={() => onRate(value.stars === n ? NONE : { stars: n, missed: false })}
        >
          <Star />
        </button>
      ))}
      <button
        type="button"
        className="missed-key"
        aria-pressed={value.missed}
        onClick={() => onRate(value.missed ? NONE : { stars: null, missed: true })}
      >
        Missed
      </button>
    </fieldset>
  );
}

/** Stars as read-only text, such as "4 stars", or Missed. */
export const ratingText = (e: Rating) =>
  e.missed ? "Missed" : e.stars === 1 ? "1 star" : e.stars ? `${e.stars} stars` : null;

const MARKS: { mark: ArtistMark; label: string; icon: ReactNode }[] = [
  {
    mark: "favourite",
    label: "Favourite",
    icon: (
      <path d="M12 20s-7.5-4.6-7.5-10.1A4.2 4.2 0 0 1 12 7.4a4.2 4.2 0 0 1 7.5 2.5C19.5 15.4 12 20 12 20z" />
    ),
  },
  {
    mark: "blocked",
    label: "Block",
    icon: (
      <>
        <circle cx="12" cy="12" r="8" />
        <path d="M6.4 6.4l11.2 11.2" />
      </>
    ),
  },
];

/** Favourite and Block keys for one artist. Tapping the set one clears it;
 *  setting one replaces the other. */
export function ArtistMarks({ artistId }: { artistId: string }) {
  const { desk, act } = useStore();
  const { shown, send } = usePending<ArtistMark | null>();
  const artist = desk.artists[artistId];
  if (!artist) return null;
  const mark = shown(artistId, artist.mark);
  return (
    <span className="artist-marks">
      {MARKS.map((m) => (
        <button
          type="button"
          key={m.mark}
          className={`mark-key ${m.mark}`}
          aria-label={`${m.label} ${artist.name}`}
          aria-pressed={mark === m.mark}
          onClick={() => {
            const next = mark === m.mark ? null : m.mark;
            void send(artistId, next, () =>
              act("PUT", `/artists/${artistId}/mark`, { mark: next }),
            );
          }}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            {m.icon}
          </svg>
        </button>
      ))}
    </span>
  );
}

const AGAIN: { again: Again; label: string }[] = [
  { again: "soon", label: "Play again soon" },
  { again: "must", label: "Must include" },
  { again: "week", label: "Keep all week" },
];

/** Play again soon, Must include and Keep all week for one album. Tapping the set one
 *  clears it; setting one replaces the others. */
export function AgainKeys({ albumId, compact = false }: { albumId: string; compact?: boolean }) {
  const { desk, act } = useStore();
  const { shown, send } = usePending<Again | null>();
  const album = desk.albums[albumId];
  if (!album) return null;
  const again = shown(albumId, album.again ?? null);
  return (
    <fieldset
      className={`again-keys${compact ? " compact" : ""}`}
      aria-label={`Ask for ${album.title} again`}
    >
      {AGAIN.map((k) => (
        <button
          type="button"
          key={k.again}
          className={`again-key ${k.again}`}
          aria-pressed={again === k.again}
          onClick={() => {
            const next = again === k.again ? null : k.again;
            void send(albumId, next, () => act("PUT", `/albums/${albumId}/again`, { again: next }));
          }}
        >
          {k.label}
        </button>
      ))}
    </fieldset>
  );
}
