// The desk as the API returns it, and the formatting the screens share.
// The candidate engine and the weekly rules run on the server
// (palinsesto/domains/rotation.py); the browser only displays their results.
import type { PlaylistNames } from "./playlistNames";
import type { Proposal } from "./producer";

export type ServiceId = "spotify" | "apple" | "tidal" | "bandcamp" | "musicbrainz";
/** A lowercase slug such as "jazz" or "afrobeat". The list grows as albums are
 *  tagged from MusicBrainz; GENRES names the ones Palinsesto started with. */
export type GenreId = string;
export type Lane = "current" | "first" | "gold" | "recurrent" | "pick" | "manual";
export type Verdict = "heavy" | "keep" | "neutral" | "pulled";

export interface ServiceLink {
  service: ServiceId;
  ref: string;
  matched_by: "import" | "upc" | "search" | "manual";
}
export interface Artist {
  id: string;
  name: string;
  links: ServiceLink[];
}
export interface Album {
  id: string;
  title: string;
  artist_ids: string[];
  released: string;
  label: string | null;
  tracks: number;
  seconds: number;
  genre: GenreId;
  upc: string | null;
  image_url: string | null;
  note: string;
  links: ServiceLink[];
  /** Kicked out of the crate since `on`, until `until` (null: for good); null when in. */
  kicked: { on: string; until: string | null } | null;
}
export interface Entry {
  album_id: string;
  lane: Lane;
  reason: string;
  verdict: Verdict | null;
  note: string;
  /** A Feature's title: adjacent entries with the same one air as a block. */
  feature?: string | null;
}
export interface Sent {
  at: string;
  service: "spotify";
  playlist_ref: string;
  album_ids: string[];
  tracks: number;
  left_out: number;
}
export interface Week {
  id: string;
  starts_on: string;
  closed: boolean;
  sent: Sent | null;
  skipped: string[];
  /** One line of mood the Producer reads, or "". */
  brief: string;
  /** The pinned opener and closer, album IDs. */
  opener: string | null;
  closer: string | null;
  entries: Entry[];
}
export interface Candidate {
  album_id: string;
  lane: Exclude<Lane, "manual">;
  reason: string;
  rank: number;
}
export interface Check {
  id: string;
  label: string;
  ok: boolean;
  value: string;
}
/** One album in a drafted air order, with how it follows the one before. */
export interface Step {
  album_id: string;
  segue: string | null;
  /** The Producer's estimate, 1 (still) to 5 (driving); null from the rules. */
  energy: number | null;
}
/** What Sequence returns: a draft the owner applies or discards. */
export interface SequenceDraft {
  source: "producer" | "rules";
  /** Why the rules drafted it instead of the Producer. */
  note: string | null;
  steps: Step[];
  opener: string;
  closer: string;
  flow: Check[];
}
export interface RefineChange {
  album_id: string;
  change: "added" | "removed" | "moved";
  why: string | null;
}
/** What one Refine turn returns: the Producer's reply and the lineup it leaves. */
export interface RefineDraft {
  reply: string;
  album_ids: string[];
  opener: string | null;
  closer: string | null;
  changes: RefineChange[];
  seconds: number;
  cost_usd: number | null;
}
export interface Policy {
  min_hours: number;
  max_hours: number;
  min_currents: number;
  min_first_plays: number;
  min_gold: number;
  max_genre_share: number;
  no_repeat_artist: boolean;
  gold_cooldown_weeks: number;
  current_window_days: number;
}
export type SpotifyErrorCode =
  | "invalid_client"
  | "redirect_mismatch"
  | "access_denied"
  | "not_allowlisted"
  | "premium_required"
  | "token_revoked";
export interface SpotifyStatus {
  state: "not_set_up" | "credentials" | "connected" | "error";
  client_id?: string;
  error?: SpotifyErrorCode | null;
  account_name?: string | null;
  connected_at?: string | null;
  synced_at?: string | null;
  /** Connected before sync read saved albums and playlists: Connect again once. */
  needs_reconnect?: boolean;
}
/** The latest run of a background job. Counts grow as it runs. */
export interface JobRun<K extends string = string> {
  id: string;
  state: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  steps: number;
  counts: Partial<Record<K, number>>;
  /** A safe code such as "spotify_token_revoked" or "interrupted". */
  error_code: string | null;
  /** Where a multi-step run is, such as "playlists"; null for single-step jobs. */
  phase?: string | null;
  /** Not claimable before this, such as while Spotify asks Palinsesto to wait. */
  not_before?: string | null;
  created_at: string;
  /** When the run last moved: a step started or settled. */
  updated_at?: string;
  finished_at: string | null;
}
/** The latest library sync. */
export type SyncRun = JobRun<
  | "saved_total"
  | "saved_albums"
  | "playlists"
  | "playlists_unchanged"
  | "since_last_sync"
  | "playlists_read"
  | "pending_albums"
  | "carried_over"
  | "from_musicbrainz"
  | "playlist_albums"
  | "imported"
  | "already_in_library"
  | "one_track"
  | "not_your_playlists"
  | "palinsesto_playlists"
  | "local_or_episode"
  | "rate_limited"
>;
/** The latest MusicBrainz genre tagging of Unsorted albums. */
export type TagRun = JobRun<"checked" | "matched" | "sorted">;
/** The latest Trails from Heavy rotation: Heavy albums followed, Picks drafted. */
export type TrailRun = JobRun<"followed" | "drafted">;
export interface MixSettings {
  guidance: string;
  discovery: number;
  era: number;
  variety: number;
  album_length: number;
  track_length: number;
  hours: number;
}
export interface Mark {
  verdict: Verdict | null;
  note: string;
}
export interface DailyMix {
  album_ids: string[];
  sent: Sent | null;
  /** The aircheck: verdicts and notes by album, once the day is over. */
  marks: Record<string, Mark>;
  /** The pinned opener and closer, album IDs. */
  opener: string | null;
  closer: string | null;
  /** Flow checks: genre runs, opener and closer. */
  flow: Check[];
}
export interface Tally {
  plays: number;
  heavy: number;
  keep: number;
  neutral: number;
  pulled: number;
  unrated: number;
}
/** The last twelve weeks of verdicts (palinsesto/domains/ratings.py). */
export interface RatingsBook {
  window_weeks: number;
  starts_on: string;
  closed_weeks: number;
  aired: number;
  rated: number;
  lanes: (Tally & { lane: Lane })[];
  daily: Tally;
  policy: { id: string; label: string; met: number; weeks: number; average: number | null }[];
  worn_artists: { id: string; name: string; plays: number; verdicts: Verdict[] }[];
  worn_genres: { genre: GenreId; name: string; before: number; after: number }[];
  gold_due: { album_id: string; heavy_week: number; off: number; due_in: number }[];
}
export interface Desk {
  mix_settings: MixSettings;
  /** Name templates for sent playlists (lib/playlistNames.ts). */
  playlist_names: PlaylistNames;
  daily: Record<string, DailyMix>;
  artists: Record<string, Artist>;
  /** Oldest added first. */
  albums: Record<string, Album>;
  /** Oldest first; the last one is on the desk. */
  weeks: Week[];
  policy: Policy;
  current_week_id: string;
  week_numbers: Record<string, number>;
  candidates: Candidate[];
  /** Albums the owner approved from the Producer, newest first. */
  picks: { album_id: string; reason: string; picked_on: string; up_next: boolean }[];
  /** Up next, oldest first: albums for the next lineup Auto-fill builds. */
  up_next: string[];
  checks: Check[];
  /** Flow checks for the open week's air order. */
  flow: Check[];
  ratings: RatingsBook;
  spotify: SpotifyStatus;
  sync: SyncRun | null;
  tagging: TagRun | null;
  trails: TrailRun | null;
  /** Drafted Picks waiting for the owner, from Trails or any agent, newest first. */
  proposals: Proposal[];
}

export const GENRES: { id: GenreId; name: string }[] = [
  { id: "jazz", name: "Jazz" },
  { id: "electronic", name: "Electronic" },
  { id: "rnb", name: "R&B and soul" },
  { id: "rock", name: "Rock" },
  { id: "folk", name: "Folk" },
  { id: "ambient", name: "Ambient" },
  { id: "hiphop", name: "Hip-hop" },
  { id: "reggae", name: "Reggae" },
  { id: "unsorted", name: "Unsorted" },
];
const known = new Set(GENRES.map((g) => g.id));
export const genreName = (id: GenreId) => {
  const found = GENRES.find((g) => g.id === id)?.name;
  if (found) return found;
  const words = id.replace(/-/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
};
/** A genre's colour: the palette for the named genres, a stable hue for any
 *  other, so a new genre keeps its colour from screen to screen. The hue is
 *  deeper in light mode and lighter in dark, like the palette (src/index.css). */
export const genreColor = (id: GenreId) => {
  if (known.has(id)) return `var(--g-${id})`;
  let hue = 0;
  for (const ch of id) hue = (hue * 31 + ch.charCodeAt(0)) % 360;
  return `light-dark(hsl(${hue} 55% 45%), hsl(${hue} 45% 70%))`;
};
/** These genres without repeats: the named ones in their order, then the rest A to Z. */
export const genresOf = (genres: Iterable<GenreId>) => {
  const used = new Set(genres);
  const rest = [...used].filter((g) => !known.has(g)).sort();
  return [...GENRES.map((g) => g.id).filter((g) => used.has(g)), ...rest];
};

export const LANES: { id: Candidate["lane"]; name: string; code: string; desc: string }[] = [
  {
    id: "current",
    name: "Currents",
    code: "CUR",
    desc: "New albums by your artists",
  },
  {
    id: "first",
    name: "First plays",
    code: "ADD",
    desc: "Artists never logged",
  },
  {
    id: "gold",
    name: "Gold",
    code: "GLD",
    desc: "Heavy rotation, back again",
  },
  {
    id: "recurrent",
    name: "Recurrents",
    code: "REC",
    desc: "More from artists in rotation",
  },
  {
    id: "pick",
    name: "Picks",
    code: "PCK",
    desc: "Approved Producer finds",
  },
];
export const laneCode = (l: Lane) =>
  l === "manual" ? "SRC" : (LANES.find((x) => x.id === l)?.code ?? l);
export const laneName = (l: Lane) =>
  l === "manual" ? "Search" : (LANES.find((x) => x.id === l)?.name ?? l);

/** One aired album on the aircheck, from a closed week or a past daily mix. */
export interface AirItem extends Mark {
  album_id: string;
  /** PATCH path under the workspace for its verdict and note. */
  path: string;
  reason?: string;
  lane?: Lane;
}
export interface Aircheck {
  week: Week | null;
  days: { day: string; items: AirItem[] }[];
  weekItems: AirItem[];
  unrated: number;
  total: number;
}

/** What aired and wants a verdict: the latest closed week, and the daily mixes
 *  sent in the seven days before today. */
export function aircheck(d: Desk, today: string): Aircheck {
  const closed = d.weeks.filter((w) => w.closed);
  const week = closed[closed.length - 1] ?? null;
  const weekItems: AirItem[] = (week?.entries ?? [])
    .filter((e) => d.albums[e.album_id])
    .map((e) => ({ ...e, path: `/weeks/${week?.id}/entries/${e.album_id}` }));
  const from = addDays(today, -7);
  const days = Object.entries(d.daily)
    .filter(([day, mix]) => mix.sent && day >= from && day < today)
    .sort(([a], [b]) => b.localeCompare(a))
    .map(([day, mix]) => ({
      day,
      items: (mix.sent?.album_ids ?? [])
        .filter((id) => d.albums[id])
        .map((id) => ({
          album_id: id,
          verdict: mix.marks?.[id]?.verdict ?? null,
          note: mix.marks?.[id]?.note ?? "",
          path: `/daily/${day}/entries/${id}`,
        })),
    }))
    .filter((x) => x.items.length);
  const all = [...weekItems, ...days.flatMap((x) => x.items)];
  return {
    week,
    days,
    weekItems,
    unrated: all.filter((x) => !x.verdict).length,
    total: all.length,
  };
}

export const VERDICTS: [Verdict, string][] = [
  ["heavy", "Heavy rotation"],
  ["keep", "Keep in rotation"],
  ["neutral", "Neutral"],
  ["pulled", "Pulled"],
];

export const SERVICE_NAMES: Record<ServiceId, string> = {
  spotify: "Spotify",
  apple: "Apple Music",
  tidal: "Tidal",
  bandcamp: "Bandcamp",
  musicbrainz: "MusicBrainz",
};
export const SERVICE_ORDER: ServiceId[] = ["spotify", "apple", "tidal", "bandcamp"];

const active = (run: JobRun | null) => run?.state === "queued" || run?.state === "running";
export const syncing = (d: Desk) => active(d.sync);
export const tagging = (d: Desk) => active(d.tagging);
export const following = (d: Desk) => active(d.trails);

export const currentWeek = (d: Desk) => d.weeks[d.weeks.length - 1];
export const weekNumber = (d: Desk, w: Week) => d.week_numbers[w.id];
export const weekSeconds = (d: Desk, w: Week) =>
  w.entries.reduce((t, e) => t + (d.albums[e.album_id]?.seconds ?? 0), 0);
export const artistNames = (d: Desk, a: Album) =>
  a.artist_ids.map((id) => d.artists[id]?.name ?? "Unknown").join(", ");
export const spotifyLink = (a: Album) => a.links.find((l) => l.service === "spotify");

export function hash(s: string): number {
  let h = 2166136261;
  for (const c of s) {
    h ^= c.charCodeAt(0);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

export interface Art {
  c1: string;
  c2: string;
  motif: "disc" | "bars" | "grid" | "arc" | "split" | "dot";
}
const PALETTE: [string, string][] = [
  ["#1d3b8f", "#f2c14e"],
  ["#c8243c", "#f4d35e"],
  ["#0f2a33", "#9ad6b4"],
  ["#e8dcc2", "#6b3f2a"],
  ["#2e4a3a", "#e9d8a6"],
  ["#e86a33", "#f7e9d0"],
  ["#5b1f2b", "#f0a07a"],
  ["#9fd3c7", "#1f4e5f"],
  ["#efe6d2", "#2f5d8a"],
  ["#e9b44c", "#4a2c2a"],
  ["#1b1b1b", "#d6c6a8"],
  ["#d96c4f", "#f3e3c3"],
];
const MOTIFS: Art["motif"][] = ["disc", "bars", "grid", "arc", "split", "dot"];
/** A generated sleeve for an album with no artwork. */
export function artFor(seed: string): Art {
  const h = hash(seed);
  const [c1, c2] = PALETTE[h % PALETTE.length];
  return { c1, c2, motif: MOTIFS[(h >> 4) % MOTIFS.length] };
}

const pad = (n: number) => String(n).padStart(2, "0");
export const fmtClock = (seconds: number) => {
  const s = Math.max(0, Math.round(seconds));
  return `${Math.floor(s / 3600)}:${pad(Math.floor((s % 3600) / 60))}:${pad(s % 60)}`;
};
export const fmtDur = (s: number) =>
  s < 3600 ? `${Math.floor(s / 60)}:${pad(Math.round(s) % 60)}` : fmtClock(s);
export const fmtHM = (s: number) => {
  const m = Math.round(s / 60);
  const h = Math.floor(m / 60);
  return h ? `${h} h ${pad(m % 60)} min` : `${m} min`;
};

const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const toDate = (iso: string) => new Date(`${iso.slice(0, 10)}T12:00:00`);
const isoDate = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
export const addDays = (iso: string, n: number) => {
  const d = toDate(iso);
  d.setDate(d.getDate() + n);
  return isoDate(d);
};
export const shortDate = (iso: string) => {
  const d = toDate(iso);
  return `${d.getDate()} ${MON[d.getMonth()]}`;
};
export const weekRange = (iso: string) => {
  const a = toDate(iso);
  const b = toDate(addDays(iso, 6));
  return a.getMonth() === b.getMonth()
    ? `${a.getDate()} to ${b.getDate()} ${MON[b.getMonth()]}`
    : `${shortDate(iso)} to ${shortDate(addDays(iso, 6))}`;
};
export const year = (iso: string) => iso.slice(0, 4);
