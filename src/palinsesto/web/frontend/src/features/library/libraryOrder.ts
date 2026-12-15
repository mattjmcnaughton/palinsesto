// How the Library's albums are ordered. It reads the whole desk, so any
// screen that lists them can use it.
import { type Album, type Desk, type Verdict, artistNames, genreName, hash } from "../../lib/desk";

export const LIBRARY_ORDERS = [
  ["added", "Recently added"],
  ["artist", "Artist"],
  ["title", "Title"],
  ["newest", "Newest release"],
  ["oldest", "Oldest release"],
  ["genre", "Genre"],
  ["played", "Recently played"],
  ["unplayed", "Least recently played"],
  ["verdict", "Verdict"],
  ["shuffle", "Shuffle"],
] as const;
export type LibraryOrder = (typeof LIBRARY_ORDERS)[number][0];

const KEY = "palinsesto-library-order";
export const savedLibraryOrder = (): LibraryOrder => {
  const saved = globalThis.localStorage?.getItem(KEY);
  return LIBRARY_ORDERS.find(([id]) => id === saved)?.[0] ?? "added";
};
export const saveLibraryOrder = (order: LibraryOrder) => localStorage.setItem(KEY, order);

/** Each album's latest play: its day, and the verdict it got then, if any. */
function lastPlays(d: Desk) {
  const last = new Map<string, { day: string; verdict: Verdict | null }>();
  const played = (id: string, day: string, verdict: Verdict | null) => {
    const seen = last.get(id);
    if (!seen || day >= seen.day) last.set(id, { day, verdict: verdict ?? null });
  };
  for (const s of d.spin_sessions)
    if (s.closed) for (const e of s.entries) played(e.album_id, s.starts_on, e.verdict);
  return last;
}

const VERDICT_RANK: Record<Verdict | "none", number> = {
  favourite: 0,
  keep: 1,
  neutral: 2,
  none: 3,
  not_for_me: 4,
};

/** The albums in this order. Desk albums arrive oldest added first.
 *  Shuffle is stable for one seed, so adding an album doesn't reshuffle. */
export function orderLibrary(d: Desk, albums: Album[], order: LibraryOrder, seed = 0): Album[] {
  const added = new Map(Object.keys(d.albums).map((id, i) => [id, i]));
  const artist = new Map(albums.map((a) => [a.id, artistNames(d, a)]));
  const text = (a: string, b: string) => a.localeCompare(b, undefined, { sensitivity: "base" });
  const byArtist = (a: Album, b: Album) =>
    text(artist.get(a.id) ?? "", artist.get(b.id) ?? "") ||
    a.released.localeCompare(b.released) ||
    text(a.title, b.title);
  const plays =
    order === "played" || order === "unplayed" || order === "verdict" ? lastPlays(d) : null;
  const day = (a: Album) => plays?.get(a.id)?.day ?? "";
  const verdict = (a: Album) => VERDICT_RANK[plays?.get(a.id)?.verdict ?? "none"];
  const compare: Record<LibraryOrder, (a: Album, b: Album) => number> = {
    added: (a, b) => (added.get(b.id) ?? 0) - (added.get(a.id) ?? 0),
    artist: byArtist,
    title: (a, b) => text(a.title, b.title) || byArtist(a, b),
    newest: (a, b) => b.released.localeCompare(a.released) || byArtist(a, b),
    oldest: (a, b) => a.released.localeCompare(b.released) || byArtist(a, b),
    genre: (a, b) => text(genreName(a.genre), genreName(b.genre)) || byArtist(a, b),
    // Never played sorts as "", so it comes last here and first below.
    played: (a, b) => day(b).localeCompare(day(a)) || byArtist(a, b),
    unplayed: (a, b) => day(a).localeCompare(day(b)) || byArtist(a, b),
    verdict: (a, b) => verdict(a) - verdict(b) || byArtist(a, b),
    shuffle: (a, b) => hash(`${seed}:${a.id}`) - hash(`${seed}:${b.id}`),
  };
  return [...albums].sort(compare[order]);
}
