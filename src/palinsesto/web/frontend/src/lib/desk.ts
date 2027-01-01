// The desk as the API returns it, and the formatting the screens share.
// The candidate engine and the rules run on the server
// (palinsesto/domains/candidates.py); the browser only displays their results.
import type { Proposal } from "./maestro";
import { type PlaylistNames, playlistName, sessionTemplate } from "./playlistNames";

export type ServiceId = "spotify" | "apple" | "tidal" | "bandcamp" | "musicbrainz";
/** A lowercase slug such as "jazz" or "afrobeat". The list grows as albums are
 *  tagged from MusicBrainz; GENRES names the ones Palinsesto started with. */
export type GenreId = string;
export type Lane = "new_release" | "first_play" | "favourite" | "kept_artist" | "pick" | "manual";
/** An album's rating, 1 to 5 stars. */
export type Stars = 1 | 2 | 3 | 4 | 5;
/** A mark on an artist: Favourite, or Block keeps every lane off them. */
export type ArtistMark = "favourite" | "blocked";

export interface ServiceLink {
  service: ServiceId;
  ref: string;
  matched_by: "import" | "upc" | "search" | "manual";
}
export interface Artist {
  id: string;
  name: string;
  links: ServiceLink[];
  mark: ArtistMark | null;
  /** The day the mark was set, such as "2026-12-14"; null without one. */
  marked_on: string | null;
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
  /** Kicked out since `on`, until `until` (null: for good); null when in. */
  kicked: { on: string; until: string | null } | null;
  /** Play again soon or Must include, until the session it plays in closes, or Keep all
   *  week, through `again_until`. */
  again?: Again | null;
  again_on?: string | null;
  again_until?: string | null;
}
export type Again = "soon" | "must" | "week";
export interface Entry {
  album_id: string;
  lane: Lane;
  reason: string;
  /** Set on a closed session; null with Missed or before rating. */
  stars: Stars | null;
  /** The owner never got to it. Never together with stars. */
  missed: boolean;
  note: string;
  /** A Feature's title: adjacent entries with the same one stay together. */
  feature?: string | null;
}
export interface Sent {
  at: string;
  service: "spotify";
  playlist_ref: string;
  /** The playlist's name on Spotify; missing on sends before it was kept. */
  name?: string;
  album_ids: string[];
  tracks: number;
  left_out: number;
  /** Lineup albums the playlist left out because Spotify has no link for them yet. */
  left_out_ids?: string[];
}
/** A spin session: one lineup that goes out as one playlist. */
export interface SpinSession {
  id: string;
  /** Its day. */
  starts_on: string;
  /** Such as "Week 50" for a copied week, told in the playlist description;
   *  screens show `sessionTitle`. */
  name: string;
  closed: boolean;
  /** Closed after it was sent (or rated before): in History, its albums played.
   *  A session closed unsent shows only on the Session screen's days. */
  played: boolean;
  /** Locked for sending; Reopen unlocks it. */
  finalized: boolean;
  sent: Sent | null;
  skipped: string[];
  /** One line of mood the Maestro reads, or "". */
  brief: string;
  /** The day's own Tune, written ahead or set on it; null uses the Workspace's. */
  tune: DayTune | null;
  /** The pinned albums, in lineup order: each keeps its place. */
  pinned: string[];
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
/** One album in a drafted order, with how it follows the one before. */
export interface Step {
  album_id: string;
  segue: string | null;
  /** The Maestro's estimate, 1 (still) to 5 (driving); null from the rules. */
  energy: number | null;
}
/** What Sequence returns: a draft the owner applies or discards. */
export interface SequenceDraft {
  source: "maestro" | "rules";
  /** Set when it was drafted without the Maestro. */
  note: string | null;
  steps: Step[];
  pinned: string[];
  order_checks: Check[];
}
export interface RefineChange {
  album_id: string;
  change: "added" | "removed" | "moved";
  why: string | null;
}
/** The limits a lineup is checked against. */
export interface Rules {
  min_hours: number;
  max_hours: number;
  min_new_releases: number;
  min_first_plays: number;
  min_favourites: number;
  max_genre_share: number;
  no_repeat_artist: boolean;
  favourite_cooldown_weeks: number;
  new_release_window_days: number;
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
/** The latest run of Trails: five-star albums followed, Picks proposed. */
export type TrailRun = JobRun<"followed" | "drafted">;
/** The sliders and guidance that steer Generate and the Maestro. */
export interface Tune {
  guidance: string;
  discovery: number;
  era: number;
  variety: number;
  album_length: number;
  track_length: number;
  hours: number;
}
/** The Tune a day can set for itself: the sliders and target length. */
export type DayTune = Pick<
  Tune,
  "discovery" | "era" | "variety" | "album_length" | "track_length" | "hours"
>;
/** A day after the open session's, with the brief and Tune written ahead for it. */
export interface UpcomingSession {
  starts_on: string;
  brief: string;
  tune: DayTune | null;
}
export interface Tally {
  plays: number;
  /** How many got 1, 2, 3, 4 and 5 stars: index 0 is 1 star. */
  stars: [number, number, number, number, number];
  unrated: number;
}
/** The last twelve weeks of stars, Missed albums aside (palinsesto/domains/stats.py). */
export interface Stats {
  window_weeks: number;
  starts_on: string;
  closed_sessions: number;
  played: number;
  rated: number;
  lanes: (Tally & { lane: Lane })[];
  rules: { id: string; label: string; met: number; sessions: number; average: number | null }[];
  /** Stars in the order played, oldest first. */
  worn_artists: { id: string; name: string; plays: number; stars: Stars[] }[];
  worn_genres: { genre: GenreId; name: string; before: number; after: number }[];
  five_stars_due: { album_id: string; rated_on: string; off: number; due_in: number }[];
}
export type ProfileSection = "session" | "five_stars" | "most_played";
/** The public page at /p/{handle}, written as a file (palinsesto/domains/profile.py). */
export interface PublicProfile {
  on: boolean;
  handle: string;
  name: string;
  sections: ProfileSection[];
}
export interface Desk {
  /** The open session's Tune: the Workspace's, with the day's own over it. */
  tune: Tune;
  /** The Workspace's Tune, which a day without its own uses. */
  usual_tune: Tune;
  /** Days ahead with a brief or Tune written for them, soonest first. */
  upcoming_sessions: UpcomingSession[];
  /** Name templates for sent playlists (lib/playlistNames.ts). */
  playlist_names: PlaylistNames;
  /** Albums waiting on Discover for Interested or Not for me. */
  discover_waiting: number;
  public_profile: PublicProfile;
  artists: Record<string, Artist>;
  /** Oldest added first. */
  albums: Record<string, Album>;
  /** Oldest first; the last one is open. */
  spin_sessions: SpinSession[];
  rules: Rules;
  open_spin_session_id: string;
  candidates: Candidate[];
  /** Albums the owner approved from the Maestro, newest first. */
  picks: { album_id: string; reason: string; picked_on: string; up_next: boolean }[];
  /** Up next, oldest first: albums for the next lineup Generate builds. */
  up_next: string[];
  checks: Check[];
  /** The order rules, checked against the open session. */
  order_checks: Check[];
  stats: Stats;
  spotify: SpotifyStatus;
  sync: SyncRun | null;
  tagging: TagRun | null;
  trails: TrailRun | null;
  /** A Send is under way: from the press until Spotify answers. */
  sending?: boolean;
  /** Proposals waiting for the owner, from Trails or any agent, newest first. */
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

export const LANES: { id: Candidate["lane"]; name: string; desc: string }[] = [
  {
    id: "new_release",
    name: "New releases",
    desc: "New albums by your artists",
  },
  {
    id: "first_play",
    name: "First plays",
    desc: "Artists never played",
  },
  {
    id: "favourite",
    name: "Five stars",
    desc: "Five-star albums, back again",
  },
  {
    id: "kept_artist",
    name: "Favourite artists",
    desc: "More from favourite artists",
  },
  {
    id: "pick",
    name: "Picks",
    desc: "Approved Maestro finds",
  },
];
export const laneName = (l: Lane) =>
  l === "manual" ? "Manual" : (LANES.find((x) => x.id === l)?.name ?? l);

/** One played album to rate. */
export interface RateItem extends Entry {
  /** PATCH path under the workspace for its stars, Missed and note. */
  path: string;
}
export interface ToRate {
  /** Newest first. */
  sessions: { session: SpinSession; items: RateItem[] }[];
  unrated: number;
  total: number;
}

/** Rated: stars, or marked Missed. */
export const rated = (e: Pick<Entry, "stars" | "missed">) => e.stars !== null || e.missed;

/** What was played and wants rating: the sessions played in the seven days
 *  before today, and always the latest played one. */
export function toRate(d: Desk, today: string): ToRate {
  const closed = d.spin_sessions.filter((s) => s.played);
  const latest = closed[closed.length - 1];
  const from = addDays(today, -7);
  const sessions = closed
    .filter((s) => s === latest || (s.starts_on >= from && s.starts_on < today))
    .reverse()
    .map((session) => ({
      session,
      items: session.entries
        .filter((e) => d.albums[e.album_id])
        .map((e) => ({ ...e, path: `/spin-sessions/${session.id}/entries/${e.album_id}` })),
    }))
    .filter((x) => x.items.length);
  const all = sessions.flatMap((x) => x.items);
  return {
    sessions,
    unrated: all.filter((x) => !rated(x)).length,
    total: all.length,
  };
}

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
/** The desk's job runs, as GET /jobs returns them while one runs. */
export type JobRuns = Pick<Desk, "sync" | "tagging" | "trails" | "sending">;
export const working = (d: JobRuns) =>
  active(d.sync) || active(d.tagging) || active(d.trails) || !!d.sending;

/** The open session, always last. */
export const openSession = (d: Desk) => d.spin_sessions[d.spin_sessions.length - 1];
export const sessionSeconds = (d: Desk, s: SpinSession) =>
  s.entries.reduce((t, e) => t + (d.albums[e.album_id]?.seconds ?? 0), 0);
/** How far ahead an upcoming session can be written (services/desk.UPCOMING_DAYS). */
export const UPCOMING_DAYS = 60;
const DAY = /^\d{4}-\d{2}-\d{2}$/;
/** The day the Session screen shows: the asked one when it is a closed
 *  session's day or a day ahead within reach, otherwise the open session's. */
export function shownDay(d: Desk, asked: string | undefined, today: string): string {
  const open = openSession(d).starts_on;
  if (!asked || !DAY.test(asked) || addDays(asked, 0) !== asked) return open;
  if (asked > open) return asked <= addDays(today, UPCOMING_DAYS) ? asked : open;
  return d.spin_sessions.some((s) => s.closed && s.starts_on === asked) ? asked : open;
}
/** The day before or after `day` on the Session screen, or null: the closed
 *  sessions' days back to the first, then the open session's, then each day ahead. */
export function stepDay(d: Desk, day: string, by: -1 | 1, today: string): string | null {
  const open = openSession(d).starts_on;
  const past = [...new Set(d.spin_sessions.filter((s) => s.closed).map((s) => s.starts_on))]
    .filter((x) => x < open)
    .sort();
  if (by < 0) {
    if (day > open) return addDays(day, -1) > open ? addDays(day, -1) : open;
    return past.filter((x) => x < day).pop() ?? null;
  }
  if (day < open) return past.find((x) => x > day) ?? open;
  const next = addDays(day, 1);
  return next <= addDays(today, UPCOMING_DAYS) ? next : null;
}
/** The closed session played on `day`, the latest when more than one was. */
export const pastSession = (d: Desk, day: string) =>
  d.spin_sessions.filter((s) => s.closed && s.starts_on === day).pop();
const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
/** What Send names the session's playlist now, from the owner's template. */
export const nextPlaylistName = (
  d: Pick<Desk, "playlist_names">,
  s: Pick<SpinSession, "starts_on">,
) => playlistName(sessionTemplate(d.playlist_names), s.starts_on);
/** A session's title: the playlist name it was sent under, else the one Send
 *  gives it, so it reads as it does on Spotify (domains/playlist_names.session_name). */
export const sessionTitle = (
  d: Pick<Desk, "playlist_names">,
  s: Pick<SpinSession, "starts_on" | "sent">,
) => s.sent?.name || nextPlaylistName(d, s);
/** Such as "Mon 14 Dec". */
export const dayLabel = (iso: string) =>
  `${DAYS[new Date(`${iso}T12:00:00`).getDay()].slice(0, 3)} ${shortDate(iso)}`;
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
/** A generated cover for an album with no artwork. */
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
export const year = (iso: string) => iso.slice(0, 4);
