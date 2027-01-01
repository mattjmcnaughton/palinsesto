/**
 * One set of MSW handlers for every story. The desk fixture (desk.json) was read
 * from the real backend by `just storybook-fixture`, so its candidates and rule
 * checks are the engine's own. A story picks a state, or edits the desk:
 *
 *   parameters: { msw: mockApi() }                          // the demo desk
 *   parameters: { msw: mockApi({ desk: "loading" }) }       // or "failed", "signed_out"
 *   parameters: { msw: mockApi({ desk: withSpotify({ state: "not_set_up" }) }) }
 *
 * Writes answer with the same desk, so buttons work without changing anything,
 * and are logged to the browser console.
 */
import { http, HttpResponse, delay } from "msw";
import type { Discover, DiscoverCard } from "../../features/discover/DiscoverView";
import type { FoundAlbum } from "../../features/library/FindAlbum";
import type { RefineConversation, RefineTurn } from "../../features/session/Refine";
import type { Lineup } from "../../features/session/revision";
import type { Schedule, Schedules } from "../../features/settings/Schedules";
import type {
  Album,
  Desk,
  SequenceDraft,
  SpotifyErrorCode,
  SpotifyStatus,
  SyncRun,
  TagRun,
} from "../../lib/desk";
import { nextPlaylistName, openSession } from "../../lib/desk";
import type { Message, Overview, Prep } from "../../lib/maestro";
import fixture from "./desk.json";

/** Monday, Wednesday and Friday sessions generated at 6 and sent at 9; tagging nightly; sync off. */
export const SCHEDULES: Schedules = {
  time_zone: "America/New_York",
  schedules: [
    {
      kind: "daily_mix",
      enabled: true,
      days: [0, 2, 4],
      time: "06:00",
      next_run: "2026-12-16T06:00:00-05:00",
      send_time: "09:00",
      next_send: "2026-12-16T09:00:00-05:00",
      last: {
        on: "2026-12-14",
        outcome: "sent",
        error: null,
        detail: { albums: 6, minutes: 248 },
      },
    },
    {
      kind: "discover",
      enabled: true,
      days: [3],
      time: "20:00",
      next_run: "2026-12-17T20:00:00-05:00",
      send_time: null,
      next_send: null,
      last: { on: "2026-12-10", outcome: "started", error: null, detail: {} },
    },
    {
      kind: "library_sync",
      enabled: false,
      days: [0, 1, 2, 3, 4, 5, 6],
      time: "04:00",
      next_run: null,
      send_time: null,
      next_send: null,
      last: null,
    },
    {
      kind: "genre_tagging",
      enabled: true,
      days: [0, 1, 2, 3, 4, 5, 6],
      time: "05:00",
      next_run: "2026-12-15T05:00:00-05:00",
      send_time: null,
      next_send: null,
      last: { on: "2026-12-14", outcome: "started", error: null, detail: {} },
    },
  ],
};

export const WORKSPACE = "7f0c2a52-0000-4000-8000-000000000001";
/** The fixture, with the three albums `discover` below shows waiting on Discover. */
export const demoDesk: Desk = { ...(fixture as unknown as Desk), discover_waiting: 3 };
export const session = {
  user: { id: "7f0c2a52-0000-4000-8000-000000000002" },
  workspace: { id: WORKSPACE, name: "My library", time_zone: "America/New_York" },
  csrf_token: "synthetic-storybook-csrf",
};
export const setup = {
  redirect_uri: "https://palinsesto.example/api/spotify/callback",
  redirect_problem: null as string | null,
};

type Choice<T> = T | "loading" | "failed" | "signed_out";
interface Options {
  desk?: Choice<Desk>;
  maestro?: Choice<Overview>;
  conversation?: Message[];
  /** The owner's message of a drawer turn still running on the server. */
  pending?: string;
  prep?: Prep;
  schedules?: Schedules;
  discover?: Choice<Discover>;
  /** The open session's Refine conversation; empty by default. */
  refine?: RefineConversation;
  session?: Choice<typeof session>;
  setup?: Choice<typeof setup>;
  /** What Find answers; a synthetic album by default, null for none. */
  found?: FoundAlbum | null;
  /** Answers for writes by path suffix, such as { "/spotify/credentials": failure(...) }. */
  writes?: Record<string, () => Response | Promise<Response>>;
}

export const failure = (status: number, code: string, message: string) => () =>
  HttpResponse.json({ detail: { code, message } }, { status });

async function answer<T>(choice: Choice<T>) {
  if (choice === "loading") await delay("infinite");
  if (choice === "failed")
    return HttpResponse.json(
      { detail: { code: "unavailable", message: "Synthetic outage." } },
      { status: 503 },
    );
  if (choice === "signed_out")
    return HttpResponse.json(
      { detail: { code: "invalid_credential", message: "Sign in to continue." } },
      { status: 401 },
    );
  return HttpResponse.json(choice as object);
}

/** What Find answers by default: a synthetic album the Library lacks. */
const FOUND: FoundAlbum = {
  musicbrainz_id: "00000000-0000-4000-8000-0000000000e1",
  spotify_ref: null,
  title: "Harbour Lights",
  artists: ["Tidewater Rockers"],
  year: 2026,
  image_url: null,
  album_id: null,
};

const SEARCH = [
  {
    ref: "spotify:album:4synthetic0000000000aa",
    title: "Tidal Lamps",
    artists: ["Marisol Vane"],
    released: "2026-11-13",
    tracks: 9,
    image_url: null,
    in_library: false,
  },
  {
    ref: "spotify:album:4synthetic0000000000ab",
    title: "Low Orbit",
    artists: ["Marisol Vane"],
    released: "2021-03-05",
    tracks: 11,
    image_url: null,
    in_library: false,
  },
];

const albumNamed = (title: string) =>
  Object.values(demoDesk.albums).find((a) => a.title === title) ??
  Object.values(demoDesk.albums)[0];
const proposed = albumNamed("Promises");

/** The Maestro on the owner's own model key, one Pick and one memory waiting. */
export const maestro: Overview = {
  model_key: { state: "provisioned", hint: "…a1b2", limit_usd: "10", limit_reset: "monthly" },
  provider: "openai/gpt-6-luna",
  web_tools: false,
  proposals: [
    {
      id: "7f0c2a52-0000-4000-8000-0000000000p1",
      tool: "propose_pick",
      state: "pending",
      interface: "producer",
      error: null,
      created_at: "2026-12-12T21:04:00+00:00",
      album_id: proposed.id,
      spotify_ref: null,
      title: proposed.title,
      artists: ["Synthetic Artist"],
      year: 2021,
      genre: null,
      image_url: null,
      reason: "Synthetic reason: slow and spacious, it suits a late Sunday hour.",
    },
  ],
  memories: [
    {
      id: "7f0c2a52-0000-4000-8000-0000000000m1",
      text: "Likes one long ambient album to close the week.",
      state: "proposed",
      interface: "producer",
      created_at: "2026-12-12T21:04:00+00:00",
    },
    {
      id: "7f0c2a52-0000-4000-8000-0000000000m2",
      text: "Skips live albums unless asked.",
      state: "kept",
      interface: "producer",
      created_at: "2026-12-01T10:00:00+00:00",
    },
  ],
};

const albums = Object.values(demoDesk.albums);
/** Monday's prep, ready, with the Pick above among its drafts. */
export const prepReady: Prep = {
  prep_hour: 3,
  run: { state: "succeeded", error_code: null },
  sheet: {
    id: "7f0c2a52-0000-4000-8000-0000000000s1",
    starts_on: "2026-12-14",
    week: 51,
    state: "ready",
    error: null,
    note: "A strong week for long albums: two returning favourites and a new album from an artist you keep. The brief points late and quiet.",
    picks: [
      {
        proposal_id: "7f0c2a52-0000-4000-8000-0000000000p1",
        title: proposed.title,
        artists: ["Synthetic Artist"],
        reason: "Synthetic reason: slow and spacious, it suits a late Sunday hour.",
        state: "pending",
      },
      {
        proposal_id: "7f0c2a52-0000-4000-8000-0000000000p2",
        title: albums[3].title,
        artists: ["Synthetic Artist"],
        reason: "Synthetic reason: back as a Favourite after six weeks.",
        state: "applied",
      },
    ],
    new_releases: [
      {
        mbid: "00000000-0000-4000-8000-00000000c001",
        title: "Harbour Lights",
        artists: ["Synthetic Artist"],
        first_release: "2026-12-11",
        spotify_ref: "spotify:album:0000000000000000000001",
      },
      {
        mbid: "00000000-0000-4000-8000-00000000c002",
        title: "Night Signals",
        artists: ["Another Synthetic Artist"],
        first_release: "2026-11-27",
      },
    ],
    favourites: [
      {
        album_id: albums[3].id,
        reason: "Favourite on Mon 2 Nov. Last played 6 weeks ago.",
        back_this_week: true,
      },
    ],
    anniversaries: [
      { album_id: albums[5].id, first_release: "1996-12-17", day: "2026-12-17", years: 30 },
    ],
    scanned_artists: 42,
    model: "openai/gpt-6-luna",
    cost_usd: 0.0004,
    ready_at: "2026-12-14T08:04:00+00:00",
  },
};

/** A finished turn: the owner's ask and the Maestro's reply with its drafts. */
export const conversation: Message[] = [
  { role: "owner", content: "Find one pick for this week from my Library.", cards: [] },
  {
    role: "producer",
    content:
      "From your Library, **Promises** fits the late slot you keep for quiet albums. I proposed it as a Pick, and noted that you like to close the week with something long.",
    cards: [
      { kind: "proposal", ...maestro.proposals[0] },
      { kind: "memory", ...maestro.memories[0] },
    ],
  },
];

/** A wish to keep for every session: the Maestro proposes a Tune change. */
export const tuneConversation: Message[] = [
  {
    role: "owner",
    content: "Remember I always want a worship opener, and keep sessions under six hours.",
    cards: [],
  },
  {
    role: "producer",
    content: "I drafted that as a Tune change. Apply it and every session starts that way.",
    cards: [
      {
        kind: "proposal",
        id: "7f0c2a52-0000-4000-8000-0000000000t1",
        tool: "propose_tune",
        state: "pending",
        interface: "producer",
        error: null,
        created_at: "2026-12-16T09:00:00+00:00",
        album_id: null,
        spotify_ref: null,
        title: "Tune",
        artists: [],
        year: null,
        genre: null,
        image_url: null,
        reason: "A worship opener, and shorter sessions",
        changes: [
          { key: "max_hours", from: 8, to: 6 },
          { key: "discovery", from: 50, to: 30 },
          {
            key: "guidance",
            from: "# Workdays\n- Start with an instrumental album.",
            to: "# Workdays\n- Start with an instrumental album.\n- Open every session with a worship album.",
          },
        ],
      },
    ],
  },
];

/** An album the Library lacks, proposed for every session this week. */
export const includeConversation: Message[] = [
  {
    role: "owner",
    content: "Add Harbour Lights by Tidewater Rockers every day this week",
    cards: [],
  },
  {
    role: "producer",
    content: "Apply this and Harbour Lights joins your Library, kept all week.",
    cards: [
      {
        kind: "proposal",
        id: "7f0c2a52-0000-4000-8000-0000000000i1",
        tool: "propose_include",
        state: "pending",
        interface: "producer",
        error: null,
        created_at: "2026-12-28T09:00:00+00:00",
        album_id: null,
        spotify_ref: null,
        title: "Harbour Lights",
        artists: ["Tidewater Rockers"],
        year: 2026,
        genre: null,
        image_url: null,
        reason: "Every day this week",
        keep: "keep_all_week",
      },
    ],
  },
];

const API_KEYS = [
  {
    id: "7f0c2a52-0000-4000-8000-0000000000k1",
    name: "Claude Code",
    hint: "9f3c",
    created_at: "2026-12-10T18:00:00+00:00",
    last_used_at: "2026-12-12T20:15:00+00:00",
  },
];

const card = (
  n: number,
  artist: string,
  title: string,
  genre: string,
  reason: string,
  source: string,
  source_url: string | null,
  section: DiscoverCard["section"] = "new_artists",
): DiscoverCard => ({
  id: `7f0c2a52-0000-4000-8000-0000000000d${n}`,
  title,
  artists: [artist],
  year: 2026,
  first_release: "2026-10-03",
  genre,
  minutes: 38 + n * 3,
  image_url: null,
  // The example album in Spotify's own embed documentation.
  spotify_ref: "spotify:album:4aawyAB9vmqN3uQ7FjRGTy",
  reason,
  source,
  source_url,
  state: "waiting",
  section,
});
/** Discover with invented albums waiting: two from a web search, one from ListenBrainz. */
export const discover: Discover = {
  waiting: [
    card(
      1,
      "Odile Marchetti",
      "Lanterns for the Ferry",
      "jazz",
      "Synthetic Review calls it spiritual jazz with strings, like Paper Harbour, which you marked Favourite on Mon 26 Oct.",
      "Synthetic Review",
      "https://reviews.example/lanterns",
    ),
    card(
      2,
      "Kofi Ashdown",
      "Harmattan Tapes",
      "afrobeat",
      "ListenBrainz listeners play Kofi Ashdown alongside Calder Moss, whom you kept on Mon 16 Nov.",
      "ListenBrainz",
      "https://listenbrainz.org/artist/00000000-0000-4000-8000-000000000001/",
    ),
    card(
      3,
      "Mira Holt",
      "Low Tide Choir",
      "ambient",
      "On Synthetic Weekly's best of the autumn; slow and wide, like the long closers you keep.",
      "Synthetic Weekly",
      "https://weekly.example/autumn",
    ),
  ],
  run: null,
  guidance: "Spiritual jazz and afrobeat, nothing too loud",
};
/** Discover with albums waiting in both sections. */
export const discoverBoth: Discover = {
  ...discover,
  waiting: [
    ...discover.waiting,
    card(
      4,
      "Calder Moss",
      "Second Ferry",
      "afrobeat",
      "New from Calder Moss, whose album you gave 5 stars on Mon 16 Nov.",
      "ListenBrainz",
      "https://listenbrainz.org/album/00000000-0000-4000-8000-000000000004/",
      "your_artists",
    ),
  ],
};
const finding: Discover = {
  waiting: [],
  run: {
    id: "00000000-0000-4000-8000-0000000000d0",
    state: "running",
    steps: 3,
    counts: { searched: 1 },
    error_code: null,
    created_at: "2026-12-14T12:00:00+00:00",
    finished_at: null,
  },
  guidance: "",
};
export const discoverEmpty: Discover = { waiting: [], run: null, guidance: "" };
/** Two albums marked Interested, waiting for the next lineup. */
export const withUpNext: Desk = {
  ...demoDesk,
  up_next: Object.keys(demoDesk.albums).slice(5, 7),
};
export const discoverFinding = finding;

export function mockApi(options: Options = {}) {
  const desk = options.desk ?? demoDesk;
  let talk: RefineConversation = options.refine ?? { turns: [] };
  const base = "/api/workspaces/:workspace";
  return [
    http.get("/api/auth/session", () =>
      answer(options.session ?? (desk === "signed_out" ? "signed_out" : session)),
    ),
    http.get(`${base}/desk`, () => answer(desk)),
    http.get(`${base}/jobs`, () => {
      const { sync, tagging, trails, sending } = typeof desk === "string" ? demoDesk : desk;
      return HttpResponse.json({ sync, tagging, trails, sending });
    }),
    http.get(`${base}/spotify/setup`, () => answer(options.setup ?? setup)),
    http.post(`${base}/spotify/search`, () => HttpResponse.json(SEARCH)),
    http.get(`${base}/spotify/sync/imports`, ({ request }) => {
      // Every album in the desk, newest first, as if the last sync imported it.
      const ids = typeof desk === "string" ? [] : Object.keys(desk.albums);
      const url = new URL(request.url);
      const before = Number(url.searchParams.get("before") ?? ids.length + 1);
      const limit = Number(url.searchParams.get("limit") ?? 20);
      const rows = ids
        .map((album_id, i) => ({
          cursor: i + 1,
          album_id,
          source: i % 3 === 0 ? "saved" : "playlist",
          imported_at: "2026-12-14T12:30:00+00:00",
        }))
        .filter((r) => r.cursor < before)
        .reverse()
        .slice(0, limit);
      return HttpResponse.json(rows);
    }),
    http.get(`${base}/maestro`, () => answer(options.maestro ?? maestro)),
    http.get(`${base}/maestro/conversation`, () =>
      HttpResponse.json({
        id: options.conversation?.length ? "7f0c2a52-0000-4000-8000-0000000000c1" : null,
        messages: options.conversation ?? [],
        pending: options.pending ?? null,
      }),
    ),
    http.get(`${base}/maestro/prep`, () =>
      HttpResponse.json(options.prep ?? { sheet: null, run: null, prep_hour: 3 }),
    ),
    http.get(`${base}/schedules`, () => HttpResponse.json(options.schedules ?? SCHEDULES)),
    http.put(`${base}/schedules/:kind`, async ({ request, params }) => {
      const body = (await request.json()) as Schedule;
      const current = options.schedules ?? SCHEDULES;
      return HttpResponse.json({
        ...current,
        schedules: current.schedules.map((s) =>
          s.kind === params.kind
            ? { ...s, ...body, next_run: body.enabled ? "2026-12-16T06:00:00-05:00" : null }
            : s,
        ),
      });
    }),
    http.get(`${base}/discover`, () => answer(options.discover ?? discover)),
    http.post(`${base}/discover`, () => HttpResponse.json(finding)),
    http.put(`${base}/discover/guidance`, async ({ request }) =>
      HttpResponse.json({ ...discover, ...((await request.json()) as object) }),
    ),
    http.delete(`${base}/discover/up-next/:album`, ({ params }) =>
      typeof desk === "string"
        ? answer(desk)
        : HttpResponse.json({
            ...desk,
            up_next: desk.up_next.filter((id) => id !== params.album),
          }),
    ),
    http.get(`${base}/spin-session/refine`, () => {
      // A reply asked here is answered on the next read, as the job run would;
      // one pending in the story's own conversation stays pending.
      talk = {
        ...talk,
        turns: talk.turns.map((t) =>
          t.state === "pending" && t.id.includes("-0000000002")
            ? { ...t, state: "done", text: "Here's my answer.", changes: [] }
            : t,
        ),
      };
      return HttpResponse.json(talk);
    }),
    http.post(`${base}/spin-session/refine`, async ({ request }) => {
      const { message } = (await request.json()) as { message: string };
      const n = talk.turns.length;
      const id = (i: number) => `00000000-0000-4000-8000-0000000002${String(i).padStart(2, "0")}`;
      talk = {
        ...talk,
        turns: [
          ...talk.turns,
          { id: id(n), role: "owner", text: message, state: "done", error: null },
          { id: id(n + 1), role: "producer", text: "", state: "pending", error: null },
        ],
      };
      return HttpResponse.json(talk, { status: 202 });
    }),
    http.delete(`${base}/spin-session/refine`, () => {
      talk = { turns: [] };
      return HttpResponse.json(talk);
    }),
    http.get("/api/api-keys", () => HttpResponse.json(API_KEYS)),
    http.post(`${base}/albums/find`, async () => {
      await delay(400);
      return HttpResponse.json({ album: options.found === undefined ? FOUND : options.found });
    }),
    // The found album joins the Library with the mark asked for.
    http.post(`${base}/albums`, async ({ request }) => {
      const { again } = (await request.json()) as { again: Album["again"] };
      const body = typeof desk === "string" ? demoDesk : desk;
      const id = "00000000-0000-4000-8000-0000000000f1";
      const album: Album = {
        id,
        title: FOUND.title,
        artist_ids: Object.keys(body.artists).slice(0, 1),
        released: "2026-10-23",
        label: null,
        tracks: 9,
        seconds: 2760,
        genre: "unsorted",
        upc: null,
        image_url: null,
        note: "",
        links: [{ service: "musicbrainz", ref: FOUND.musicbrainz_id ?? "", matched_by: "search" }],
        kicked: null,
        again,
        again_on: daysBefore(0),
      };
      return HttpResponse.json({ ...body, albums: { ...body.albums, [id]: album } });
    }),
    http.all(`${base}/*`, async ({ request }) => {
      const path = new URL(request.url).pathname.replace(/^\/api\/workspaces\/[^/]+/, "");
      console.info("[storybook write]", request.method, path);
      const custom = options.writes?.[path];
      if (custom) return custom();
      await delay(300);
      const body = typeof desk === "string" ? demoDesk : desk;
      // A saved lineup, such as a dragged row or an applied revision, shows.
      if (path === "/spin-session/lineup" && request.method === "PUT") {
        const { album_ids, pinned } = (await request.json()) as Lineup;
        return HttpResponse.json(
          withOpenSession(
            (s) => ({
              ...s,
              pinned: pinned ?? s.pinned,
              entries: album_ids.map(
                (album_id) =>
                  s.entries.find((e) => e.album_id === album_id) ?? {
                    ...s.entries[0],
                    album_id,
                    lane: "manual",
                    reason: "",
                    feature: null,
                  },
              ),
            }),
            body,
          ),
        );
      }
      return HttpResponse.json(
        (path === "/spotify/sync" || path === "/sources/tags") && request.method === "POST"
          ? { job: { id: "00000000-0000-4000-8000-000000000001", created: true }, desk: body }
          : body,
      );
    }),
  ];
}

/** The demo desk with its latest library sync in another state. */
export function withSync(sync: Partial<SyncRun> & Pick<SyncRun, "state">): Desk {
  return {
    ...demoDesk,
    sync: {
      id: "00000000-0000-4000-8000-000000000001",
      steps: 0,
      counts: {},
      error_code: null,
      created_at: "2026-11-20T07:40:00+00:00",
      finished_at: null,
      ...sync,
    },
  };
}

/** Proposed Picks in the Picks lane: three from Trails, one from the Maestro. */
export function withTrailPicks(): Desk {
  const at = "2026-12-14T09:00:00Z";
  const base = {
    state: "pending" as const,
    error: null,
    created_at: at,
    genre: null,
    image_url: null,
  };
  return {
    ...demoDesk,
    trails: {
      id: "trail-run",
      state: "succeeded",
      steps: 4,
      counts: { followed: 3, drafted: 3 },
      error_code: null,
      created_at: at,
      finished_at: at,
    },
    proposals: [
      {
        ...base,
        id: "p-label",
        tool: "propose_feature",
        interface: "trails",
        trail: "label",
        album_id: null,
        spotify_ref: null,
        title: "Impulse!, 1970",
        artists: [],
        year: null,
        reason:
          "An Impulse! block: Jewels of Thought, which you marked Favourite on Mon 16 Nov, with Karma (1969) from the same label in the same years.",
        albums: [
          {
            album_id: "c7ea30b9-a895-514a-92c7-487bb05f28ef",
            spotify_ref: null,
            title: "Jewels of Thought",
            artists: ["Pharoah Sanders"],
            year: 1970,
            image_url: null,
          },
          {
            album_id: null,
            spotify_ref: "spotify:album:0000000000000000000001",
            title: "Karma",
            artists: ["Pharoah Sanders"],
            year: 1969,
            image_url: null,
          },
        ],
      },
      {
        ...base,
        id: "p-player",
        tool: "propose_pick",
        interface: "trails",
        trail: "player",
        album_id: "1f151e20-87b6-50af-ae02-c39959f7d419",
        spotify_ref: null,
        title: "Marquee Moon",
        artists: ["Television"],
        year: 1977,
        reason:
          "Led by Tom Verlaine, who played guitar on Marquee Moon, which you marked Favourite on Mon 9 Nov.",
      },
      {
        ...base,
        id: "p-similar",
        tool: "propose_pick",
        interface: "trails",
        trail: "similar",
        album_id: "261fe5b8-8f6f-55d9-8a83-eb042691d37d",
        spotify_ref: null,
        title: "Mother",
        artists: ["Cleo Sol"],
        year: 2021,
        reason:
          "Cleo Sol is played in the same listening sessions as Little Simz (ListenBrainz). You marked Little Simz's Lotus Favourite on Mon 2 Nov.",
      },
      {
        ...base,
        id: "p-maestro",
        tool: "propose_pick",
        interface: "producer",
        trail: null,
        album_id: "2eb78d4a-8624-51a0-94ff-23cabb5ba6fc",
        spotify_ref: null,
        title: "Gaucho",
        artists: ["Steely Dan"],
        year: 1980,
        reason: "#38 on Pitchfork's best albums of the 1980s.",
      },
    ],
  };
}

/** A Feature on the open session: its second and third albums air as a block. */
export function withFeature(): Desk {
  return withOpenSession(
    (w) => ({
      ...w,
      entries: w.entries.map((e, i) =>
        i === 1 || i === 2 ? { ...e, feature: "Late-night soul, 1992 and after" } : e,
      ),
    }),
    withTrailPicks(),
  );
}

/** Promises kicked out until late January, and one more album out for good. */
export function withKicked(): Desk {
  const other = Object.values(demoDesk.albums).find((a) => a.id !== proposed.id);
  const albums = { ...demoDesk.albums };
  albums[proposed.id] = { ...proposed, kicked: { on: "2026-12-14", until: "2027-01-25" } };
  if (other) albums[other.id] = { ...other, kicked: { on: "2026-12-01", until: null } };
  return { ...demoDesk, albums };
}

/** The demo desk after Genre tagging: the open session's first albums get
 *  genres beyond the original seven, and a few others are still Unsorted. */
export function withTagging(tagging: Partial<TagRun> & Pick<TagRun, "state">): Desk {
  const open = openSession(demoDesk);
  const retagged: Record<string, string> = {};
  for (const [i, genre] of ["reggae", "afrobeat", "city-pop"].entries()) {
    const entry = open.entries[i];
    if (entry) retagged[entry.album_id] = genre;
  }
  const rest = Object.keys(demoDesk.albums).filter((id) => !retagged[id]);
  for (const id of rest.slice(-6)) retagged[id] = "unsorted";
  return {
    ...demoDesk,
    albums: Object.fromEntries(
      Object.entries(demoDesk.albums).map(([id, a]) => [
        id,
        { ...a, genre: retagged[id] ?? a.genre },
      ]),
    ),
    tagging: {
      id: "00000000-0000-4000-8000-000000000002",
      steps: 3,
      counts: {},
      error_code: null,
      created_at: "2026-12-14T07:40:00+00:00",
      finished_at: null,
      ...tagging,
    },
  };
}

/** The demo desk with a different Spotify connection. */
export function withSpotify(status: SpotifyStatus, base: Desk = demoDesk): Desk {
  return { ...base, spotify: status };
}

export const spotifyError = (error: SpotifyErrorCode): Desk =>
  withSpotify({
    state: "error",
    error,
    client_id: "0123456789abcdef0123456789abcdef",
    account_name:
      error === "premium_required" || error === "token_revoked" ? "Synthetic Listener" : null,
  });

type Spin = Desk["spin_sessions"][number];

/** The demo desk with the open session replaced. */
export function withOpenSession(change: (s: Spin) => Spin, base: Desk = demoDesk): Desk {
  const last = base.spin_sessions.length - 1;
  return {
    ...base,
    spin_sessions: base.spin_sessions.map((s, i) => (i === last ? change(s) : s)),
  };
}

const daysBefore = (n: number) => {
  const today = new Date().toLocaleDateString("sv-SE", { timeZone: session.workspace.time_zone });
  const d = new Date(`${today}T12:00:00`);
  d.setDate(d.getDate() - n);
  return d.toLocaleDateString("sv-SE");
};
const sent = (day: string, album_ids: string[]) => ({
  at: `${day}T14:00:00+00:00`,
  service: "spotify" as const,
  playlist_ref: "spotify:playlist:4synthetic0000000000pl",
  name: nextPlaylistName(demoDesk, { starts_on: day }),
  album_ids,
  tracks: 30,
  left_out: 0,
});

/** The demo desk with two sessions closed in the last few days, waiting to be rated
 *  after the latest closed one. `rated` gives every played album stars or Missed. */
export function withToRate(rated = false): Desk {
  const ids = Object.keys(demoDesk.albums);
  const ratings = [
    { stars: 5, missed: false },
    { stars: 4, missed: false },
    { stars: null, missed: true },
    { stars: 2, missed: false },
  ] as const;
  const none = { stars: null, missed: false };
  const closed = (day: string, albums: string[], marked: number): Spin => ({
    ...openSession(demoDesk),
    id: `00000000-0000-4000-8000-0000000000${day.slice(-2)}`,
    starts_on: day,
    name: "",
    closed: true,
    played: true,
    finalized: true,
    sent: sent(day, albums),
    brief: "",
    entries: albums.map((album_id, i) => ({
      album_id,
      lane: "manual",
      reason: "",
      ...(rated || i < marked ? ratings[i % 4] : none),
      note: i ? "" : "Better at night.",
    })),
  });
  const past = demoDesk.spin_sessions.slice(0, -1).map((w, i, all) =>
    i === all.length - 1 && rated
      ? {
          ...w,
          entries: w.entries.map((e) => (e.stars || e.missed ? e : { ...e, stars: 3 as const })),
        }
      : w,
  );
  // Asked back from History: the latest session's first album as Must
  // include, its last as Play again soon.
  const albums = {
    ...demoDesk.albums,
    [ids[10]]: { ...demoDesk.albums[ids[10]], again: "must" as const, again_on: daysBefore(0) },
    [ids[12]]: { ...demoDesk.albums[ids[12]], again: "soon" as const, again_on: daysBefore(0) },
  };
  return {
    ...demoDesk,
    albums,
    spin_sessions: [
      ...past,
      closed(daysBefore(3), ids.slice(14, 18), 0),
      closed(daysBefore(1), ids.slice(10, 13), 1),
      { ...openSession(demoDesk), starts_on: daysBefore(0) },
    ],
  };
}

/** A generated lineup on today's session with its first album pinned and three jazz
 *  albums in a row, so the run check fails. Order checks come from the server;
 *  these are typed in. */
export function withLineup(): Desk {
  const albums = Object.values(demoDesk.albums);
  const lanes = new Map(demoDesk.candidates.map((c) => [c.album_id, c]));
  const jazz = albums.filter((a) => a.genre === "jazz").slice(0, 3);
  const other = albums.filter((a) => a.genre !== "jazz" && a.genre !== "unsorted").slice(0, 2);
  const ids = [other[0], ...jazz, other[1]].map((a) => a.id);
  const desk = withOpenSession((s) => ({
    ...s,
    starts_on: daysBefore(0),
    pinned: [ids[0]],
    entries: ids.map((album_id) => ({
      album_id,
      lane: lanes.get(album_id)?.lane ?? "manual",
      reason: lanes.get(album_id)?.reason ?? "",
      stars: null,
      missed: false,
      note: "",
    })),
  }));
  return {
    ...desk,
    order_checks: [
      { id: "run", label: "No more than 2 of a genre in a row", ok: false, value: "Jazz, 2 to 4" },
    ],
  };
}

/** withLineup finalized: the playlist with Reopen and Send. */
export const withFinalized = (): Desk =>
  withOpenSession((s) => ({ ...s, finalized: true }), withLineup());

/** `desk` with the owner's playlist name template set to `template`, every
 *  session sent under it, so each is called as its playlist is on Spotify. */
export function withPlaylistName(template: string, desk = demoDesk): Desk {
  const named = { ...desk, playlist_names: { session: template } };
  return {
    ...named,
    spin_sessions: desk.spin_sessions.map((s) =>
      s.sent ? { ...s, sent: { ...s.sent, name: nextPlaylistName(named, s) } } : s,
    ),
  };
}

/** withFinalized after Send: sent, with Start next session. */
export const withSent = (): Desk =>
  withOpenSession(
    (s) => ({
      ...s,
      sent: sent(
        s.starts_on,
        s.entries.map((e) => e.album_id),
      ),
    }),
    withFinalized(),
  );

/** The demo desk with its latest closed session closed unsent and unrated:
 *  it shows on the Session screen's days, marked Not sent, and not in History. */
export function withNotSent(): Desk {
  const sessions = demoDesk.spin_sessions;
  const last = sessions.length - 2;
  return {
    ...demoDesk,
    spin_sessions: sessions.map((s, i) =>
      i === last
        ? {
            ...s,
            played: false,
            sent: null,
            entries: s.entries.map((e) => ({ ...e, stars: null, missed: false })),
          }
        : s,
    ),
  };
}

const SEGUES = [
  "Both lean on long, patient builds, so the room stays still.",
  "A deliberate lift: brighter tempo after the slow opener.",
  "Same label and era; the horns carry straight across.",
  "Drops the energy for a breather before the peak.",
  "The peak of the show: the most driving album here.",
  "Eases down with warm, unhurried grooves.",
  "Lands the night on its quietest, longest album.",
];

/** What Sequence answers for the open session: its lineup reversed, with
 *  synthetic segues and energy, as the Maestro would draft it. */
export function sequenceDraft(): SequenceDraft {
  const open = openSession(withLineup());
  const ids = open.entries.map((e) => e.album_id).reverse();
  return {
    source: "maestro",
    note: null,
    steps: ids.map((album_id, i) => ({
      album_id,
      segue: i ? SEGUES[(i - 1) % SEGUES.length] : null,
      energy: [2, 3, 4, 2, 5, 4, 1][i % 7],
    })),
    pinned: [],
    order_checks: [{ id: "run", label: "No more than 2 of a genre in a row", ok: true, value: "" }],
  };
}
/** A Refine conversation on withLineup's lineup, as the server keeps it:
 *  a revision (the middle jazz album out, one from the Library in, the last
 *  album moved up), then a question answered without changes. `pending`
 *  leaves a last question the Maestro is still answering. */
export function refineTalk(pending = false): RefineConversation {
  const s = openSession(withLineup());
  const ids = s.entries.map((e) => e.album_id);
  const base = { album_ids: ids, pinned: s.pinned };
  const extra = Object.values(demoDesk.albums).find(
    (a) => !ids.includes(a.id) && a.genre !== "jazz" && a.genre !== "unsorted",
  );
  const after = [ids[0], ids[1], ids[4], extra?.id ?? "", ids[3]].filter(Boolean);
  const seconds = after.reduce((t, id) => t + demoDesk.albums[id].seconds, 0);
  const revision = { base, album_ids: after, pinned: [ids[0]], seconds };
  const turn = (n: number, role: "owner" | "producer", text: string, more = {}) => ({
    id: `00000000-0000-4000-8000-0000000001${String(n).padStart(2, "0")}`,
    role,
    text,
    state: "done" as const,
    error: null,
    ...more,
  });
  const turns: RefineTurn[] = [
    turn(1, "owner", "less jazz"),
    turn(
      2,
      "producer",
      `I took *${demoDesk.albums[ids[2]].title}* out and lifted the middle, keeping to your older-leaning Tune.`,
      {
        ...revision,
        changes: [
          { album_id: ids[4], change: "moved", why: "Brighter, so it lifts the middle." },
          ...(extra
            ? [{ album_id: extra.id, change: "added" as const, why: "Breaks the jazz run." }]
            : []),
          { album_id: ids[2], change: "removed", why: "Third jazz album in a row." },
        ],
      },
    ),
    turn(3, "owner", `Why is ${demoDesk.albums[ids[3]].title} here?`),
    turn(
      4,
      "producer",
      "It's a Favourite coming back, and its warm, slow open eases out of the opener.",
      {
        ...revision,
        base: { ...base, album_ids: after },
        changes: [],
      },
    ),
  ];
  if (pending)
    turns.push(turn(5, "owner", "Something shorter to close?"), {
      ...turn(6, "producer", ""),
      state: "pending",
    });
  return { turns };
}
/** The demo desk's Stats with an artist and a genre wearing out, so
 *  every section of the report has rows. */
export function withWornStats(): Desk {
  const [artist] = Object.values(demoDesk.artists);
  return {
    ...demoDesk,
    stats: {
      ...demoDesk.stats,
      worn_artists: [{ id: artist.id, name: artist.name, plays: 4, stars: [5, 4, 2] }],
      worn_genres: [{ genre: "jazz", name: "Jazz", before: 83, after: 40 }],
    },
  };
}
