// The Maestro as the API returns it, and its streamed turns.
import { ApiError, csrfToken } from "./api";

export interface Proposal {
  id: string;
  tool: "propose_pick" | "propose_feature" | "propose_genre" | "propose_include" | "propose_tune";
  state: "pending" | "applied" | "dismissed";
  interface: "producer" | "mcp" | "api" | "trails";
  error: string | null;
  created_at: string;
  album_id: string | null;
  spotify_ref: string | null;
  title: string;
  artists: string[];
  year: number | null;
  genre: string | null;
  image_url: string | null;
  reason: string;
  /** Which trail drafted it, for proposals from Trails. */
  trail?: "label" | "player" | "similar" | "year" | null;
  /** A Feature's albums; its `title` is the Feature's name. */
  albums?: FeatureAlbum[] | null;
  /** A Tune change: each part it sets, from and to. */
  changes?: TuneChange[] | null;
  /** propose_include: Must include once, or Keep all week. */
  keep?: "must_include" | "keep_all_week" | null;
}
export interface TuneChange {
  key: string;
  from: string | number | boolean;
  to: string | number | boolean;
}
export interface FeatureAlbum {
  album_id: string | null;
  spotify_ref: string | null;
  title: string;
  artists: string[];
  year: number | null;
  image_url: string | null;
}
export interface Memory {
  id: string;
  text: string;
  state: "proposed" | "kept" | "dismissed";
  interface: "producer" | "mcp" | "api";
  created_at: string;
}
export interface ModelKey {
  state: "missing" | "provisioned";
  hint?: string;
  limit_usd?: string | null;
  limit_reset?: string | null;
}
export interface Overview {
  proposals: Proposal[];
  memories: Memory[];
  model_key: ModelKey;
  provider: string;
  web_tools: boolean;
}
export type Card = ({ kind: "proposal" } & Proposal) | ({ kind: "memory" } & Memory);
export interface Message {
  role: "owner" | "producer";
  content: string;
  cards: Card[];
  /** Tool lines while a reply streams; never stored. */
  tools?: { name: string; status: "started" | "done" | "failed" }[];
  error?: string;
}

/** What each tool line says while it runs. */
export const TOOL_LABELS: Record<string, string> = {
  read_session: "Reading the session",
  search_library: "Searching your Library",
  read_taste: "Reading your guidance, memories and history",
  read_history: "Reading your history",
  search_spotify: "Matching on Spotify",
  list_proposals: "Checking open proposals",
  propose_pick: "Proposing a Pick",
  propose_feature: "Proposing a Feature",
  propose_genre: "Proposing a genre",
  propose_include: "Proposing an album",
  propose_tune: "Proposing a Tune change",
  propose_memory: "Proposing a memory",
};

export type TurnEvent =
  | { event: "delta"; data: { text: string } }
  | { event: "tool"; data: { name: string; status: "started" | "done" | "failed" } }
  | { event: "proposal"; data: Proposal }
  | { event: "memory"; data: Memory }
  | { event: "done"; data: { conversation_id: string } }
  | { event: "error"; data: { code: string; message: string } };

/** Send one message and call `on` for each server-sent event until the turn ends. */
export async function streamTurn(
  workspaceId: string,
  content: string,
  on: (event: TurnEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`/api/workspaces/${workspaceId}/maestro/messages`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken() },
      body: JSON.stringify({ content }),
      credentials: "same-origin",
      cache: "no-store",
      redirect: "error",
      signal,
    });
  } catch {
    throw new ApiError(null, "network_unavailable", "Could not reach Palinsesto. Try again.");
  }
  if (!response.ok || !response.body) {
    let code = `http_${response.status}`;
    let message = "The Maestro couldn't start.";
    try {
      const detail = (await response.json())?.detail;
      if (detail?.code) code = detail.code;
      if (detail?.message) message = detail.message;
    } catch {
      // Not JSON.
    }
    throw new ApiError(response.status, code, message);
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let end = buffer.indexOf("\n\n");
    while (end >= 0) {
      const frame = parseFrame(buffer.slice(0, end));
      buffer = buffer.slice(end + 2);
      if (frame) on(frame);
      end = buffer.indexOf("\n\n");
    }
  }
}

export function parseFrame(frame: string): TurnEvent | null {
  let event = "";
  let data = "";
  for (const line of frame.split("\n")) {
    if (line.startsWith("event: ")) event = line.slice(7);
    else if (line.startsWith("data: ")) data = line.slice(6);
  }
  if (!event || !data) return null;
  return { event, data: JSON.parse(data) } as TurnEvent;
}

/** The Monday prep the Maestro writes overnight (GET /maestro/prep). */
export interface PrepSheet {
  id: string;
  starts_on: string;
  week: number;
  state: "preparing" | "ready" | "failed";
  /** A safe code: model_key_required, timeout, upstream_error, musicbrainz_busy… */
  error: string | null;
  note: string;
  picks: {
    proposal_id: string;
    title: string;
    artists: string[];
    reason: string;
    state: "pending" | "applied" | "dismissed";
  }[];
  new_releases: {
    mbid: string;
    title: string;
    artists: string[];
    first_release: string;
    spotify_ref?: string;
    image_url?: string | null;
  }[];
  favourites: { album_id: string; reason: string; back_this_week: boolean }[];
  anniversaries: { album_id: string; first_release: string; day: string; years: number }[];
  scanned_artists: number;
  model: string | null;
  cost_usd: number | null;
  ready_at: string | null;
}
export interface Prep {
  sheet: PrepSheet | null;
  run: { state: string; error_code: string | null } | null;
  prep_hour: number;
}
