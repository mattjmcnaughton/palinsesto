/**
 * One set of MSW handlers for every story. The desk fixture (desk.json) was read
 * from the real backend by `just storybook-fixture`, so its candidates and policy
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
import type { Schedule, Schedules } from "../../features/settings/Schedules";
import type {
  Desk,
  RefineDraft,
  SequenceDraft,
  SpotifyErrorCode,
  SpotifyStatus,
  SyncRun,
  TagRun,
} from "../../lib/desk";
import type { Message, Overview, Prep } from "../../lib/producer";
import fixture from "./desk.json";

/** Monday, Wednesday and Friday mixes at 6; tagging nightly; sync off. */
export const SCHEDULES: Schedules = {
  time_zone: "America/New_York",
  schedules: [
    {
      kind: "daily_mix",
      enabled: true,
      days: [0, 2, 4],
      time: "06:00",
      next_run: "2026-12-16T06:00:00-05:00",
      last: {
        on: "2026-12-14",
        outcome: "sent",
        error: null,
        detail: { albums: 6, minutes: 248 },
      },
    },
    {
      kind: "library_sync",
      enabled: false,
      days: [0, 1, 2, 3, 4, 5, 6],
      time: "04:00",
      next_run: null,
      last: null,
    },
    {
      kind: "genre_tagging",
      enabled: true,
      days: [0, 1, 2, 3, 4, 5, 6],
      time: "05:00",
      next_run: "2026-12-15T05:00:00-05:00",
      last: { on: "2026-12-14", outcome: "started", error: null, detail: {} },
    },
  ],
};

export const WORKSPACE = "7f0c2a52-0000-4000-8000-000000000001";
export const demoDesk = fixture as unknown as Desk;
export const session = {
  user: { id: "7f0c2a52-0000-4000-8000-000000000002" },
  workspace: { id: WORKSPACE, name: "My desk", time_zone: "America/New_York" },
  csrf_token: "synthetic-storybook-csrf",
};
export const setup = {
  redirect_uri: "https://palinsesto.example/api/spotify/callback",
  redirect_problem: null as string | null,
};

type Choice<T> = T | "loading" | "failed" | "signed_out";
interface Options {
  desk?: Choice<Desk>;
  producer?: Choice<Overview>;
  conversation?: Message[];
  prep?: Prep;
  schedules?: Schedules;
  discover?: Choice<Discover>;
  session?: Choice<typeof session>;
  setup?: Choice<typeof setup>;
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

const SEARCH = [
  {
    ref: "spotify:album:4synthetic0000000000aa",
    title: "Tidal Lamps",
    artists: ["Marisol Vane"],
    released: "2026-11-13",
    tracks: 9,
    image_url: null,
    in_catalog: false,
  },
  {
    ref: "spotify:album:4synthetic0000000000ab",
    title: "Low Orbit",
    artists: ["Marisol Vane"],
    released: "2021-03-05",
    tracks: 11,
    image_url: null,
    in_catalog: false,
  },
];

const albumNamed = (title: string) =>
  Object.values(demoDesk.albums).find((a) => a.title === title) ??
  Object.values(demoDesk.albums)[0];
const proposed = albumNamed("Promises");

/** The Producer with Matt's own model key, one Pick and one memory waiting. */
export const producer: Overview = {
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
      text: "Likes one long ambient record to close the week.",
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
/** Monday's prep sheet, ready, with the Pick above among its drafts. */
export const prepSheet: Prep = {
  prep_hour: 3,
  run: { state: "succeeded", error_code: null },
  sheet: {
    id: "7f0c2a52-0000-4000-8000-0000000000s1",
    starts_on: "2026-12-14",
    week: 51,
    state: "ready",
    error: null,
    note: "A strong week for long records: two returning favourites and a new album from an artist you keep. The brief points late and quiet.",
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
        reason: "Synthetic reason: back from heavy rotation in week 40.",
        state: "applied",
      },
    ],
    currents: [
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
    gold: [
      {
        album_id: albums[3].id,
        reason: "Heavy rotation in week 45. Off the log 6 weeks.",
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

/** A finished turn: the owner's ask and the Producer's reply with its drafts. */
export const conversation: Message[] = [
  { role: "owner", content: "Find one pick for this week from my Library.", cards: [] },
  {
    role: "producer",
    content:
      "From your Library, **Promises** fits the late slot you keep for quiet records. I drafted it as a Pick, and noted that you like to close the week with something long.",
    cards: [
      { kind: "proposal", ...producer.proposals[0] },
      { kind: "memory", ...producer.memories[0] },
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
): DiscoverCard => ({
  id: `7f0c2a52-0000-4000-8000-0000000000d${n}`,
  title,
  artists: [artist],
  year: 2026,
  first_release: "2026-10-03",
  genre,
  minutes: 38 + n * 3,
  image_url: null,
  reason,
  source,
  source_url,
  state: "waiting",
});
/** Discover with invented albums waiting: two from a web search, one from ListenBrainz. */
export const discover: Discover = {
  waiting: [
    card(
      1,
      "Odile Marchetti",
      "Lanterns for the Ferry",
      "jazz",
      "Synthetic Review calls it spiritual jazz with strings, like Paper Harbour, which you marked Heavy in week 44.",
      "Synthetic Review",
      "https://reviews.example/lanterns",
    ),
    card(
      2,
      "Kofi Ashdown",
      "Harmattan Tapes",
      "afrobeat",
      "ListenBrainz listeners play Kofi Ashdown alongside Calder Moss, whom you kept in rotation in week 47.",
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
  const base = "/api/workspaces/:workspace";
  return [
    http.get("/api/auth/session", () =>
      answer(options.session ?? (desk === "signed_out" ? "signed_out" : session)),
    ),
    http.get(`${base}/desk`, () => answer(desk)),
    http.get(`${base}/spotify/setup`, () => answer(options.setup ?? setup)),
    http.post(`${base}/spotify/search`, () => HttpResponse.json(SEARCH)),
    http.get(`${base}/producer`, () => answer(options.producer ?? producer)),
    http.get(`${base}/producer/usage`, () => HttpResponse.json({ usd_month: 0.42, limit_usd: 10 })),
    http.get(`${base}/producer/conversation`, () =>
      HttpResponse.json({
        id: options.conversation?.length ? "7f0c2a52-0000-4000-8000-0000000000c1" : null,
        messages: options.conversation ?? [],
      }),
    ),
    http.get(`${base}/producer/prep`, () =>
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
    http.get("/api/api-keys", () => HttpResponse.json(API_KEYS)),
    http.all(`${base}/*`, async ({ request }) => {
      const path = new URL(request.url).pathname.replace(/^\/api\/workspaces\/[^/]+/, "");
      console.info("[storybook write]", request.method, path);
      const custom = options.writes?.[path];
      if (custom) return custom();
      await delay(300);
      const body = typeof desk === "string" ? demoDesk : desk;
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

/** The demo desk after MusicBrainz tagging: the open week's first albums get
 *  genres beyond the original seven, and a few others are still Unsorted. */
/** Drafted Picks in the Picks lane: three from Trails, one from the Producer. */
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
          "An Impulse! block: Jewels of Thought, which you marked Heavy in week 47, with Karma (1969) from the same label in the same years.",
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
          "Led by Tom Verlaine, who played guitar on Marquee Moon, which you marked Heavy in week 46.",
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
          "Cleo Sol is played in the same listening sessions as Little Simz (ListenBrainz). You marked Little Simz's Lotus Heavy in week 45.",
      },
      {
        ...base,
        id: "p-producer",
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

/** A Feature on the open week's log: its second and third albums air as a block. */
export function withFeature(): Desk {
  const desk = withTrailPicks();
  const weeks = desk.weeks.map((w) =>
    w.id === desk.current_week_id
      ? {
          ...w,
          entries: w.entries.map((e, i) =>
            i === 1 || i === 2 ? { ...e, feature: "Late-night soul, 1992 and after" } : e,
          ),
        }
      : w,
  );
  return { ...desk, weeks };
}

/** Promises kicked out until late January, and one more album out for good. */
export function withKicked(): Desk {
  const other = Object.values(demoDesk.albums).find((a) => a.id !== proposed.id);
  const albums = { ...demoDesk.albums };
  albums[proposed.id] = { ...proposed, kicked: { on: "2026-12-14", until: "2027-01-25" } };
  if (other) albums[other.id] = { ...other, kicked: { on: "2026-12-01", until: null } };
  return { ...demoDesk, albums };
}

export function withTagging(tagging: Partial<TagRun> & Pick<TagRun, "state">): Desk {
  const week = demoDesk.weeks[demoDesk.weeks.length - 1];
  const retagged: Record<string, string> = {};
  for (const [i, genre] of ["reggae", "afrobeat", "city-pop"].entries()) {
    const entry = week.entries[i];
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

/** The demo desk with the week on the desk replaced. */
export function withCurrentWeek(change: (w: Desk["weeks"][number]) => Desk["weeks"][number]): Desk {
  const weeks = demoDesk.weeks.map((w, i) => (i === demoDesk.weeks.length - 1 ? change(w) : w));
  return { ...demoDesk, weeks };
}

/** The demo desk with two daily mixes sent this week, waiting on their aircheck
 *  beside the latest closed week. `rated` gives every aired album a verdict. */
export function withAircheck(rated = false): Desk {
  const tz = session.workspace.time_zone;
  const today = new Date().toLocaleDateString("sv-SE", { timeZone: tz });
  const before = (n: number) => {
    const d = new Date(`${today}T12:00:00`);
    d.setDate(d.getDate() - n);
    return d.toLocaleDateString("sv-SE");
  };
  const ids = Object.keys(demoDesk.albums);
  const verdicts = ["heavy", "keep", "neutral", "pulled"] as const;
  const mix = (day: string, albums: string[], marked: number) => ({
    album_ids: albums,
    sent: {
      at: `${day}T07:00:00+00:00`,
      service: "spotify" as const,
      playlist_ref: "spotify:playlist:0000000000000000000000",
      album_ids: albums,
      tracks: 30,
      left_out: 0,
    },
    marks: Object.fromEntries(
      albums
        .slice(0, rated ? albums.length : marked)
        .map((id, i) => [id, { verdict: verdicts[i % 4], note: i ? "" : "Better at night." }]),
    ),
    opener: null,
    closer: null,
    flow: [],
  });
  const weeks = demoDesk.weeks.map((w, i) =>
    i === demoDesk.weeks.length - 2 && rated
      ? { ...w, entries: w.entries.map((e) => ({ ...e, verdict: e.verdict ?? "keep" })) }
      : w,
  );
  return {
    ...demoDesk,
    weeks,
    daily: {
      [before(1)]: mix(before(1), ids.slice(10, 13), 1),
      [before(3)]: mix(before(3), ids.slice(14, 18), 0),
    },
  };
}

/** The demo desk with today's daily mix pinned and three jazz albums in a row,
 *  so the run lamp is red. Flow checks come from the server; these are typed in. */
export function withDailyMix(): Desk {
  const today = new Date().toLocaleDateString("sv-SE", { timeZone: session.workspace.time_zone });
  const albums = Object.values(demoDesk.albums);
  const jazz = albums.filter((a) => a.genre === "jazz").slice(0, 3);
  const other = albums.filter((a) => a.genre !== "jazz" && a.genre !== "unsorted").slice(0, 2);
  const ids = [other[0], ...jazz, other[1]].map((a) => a.id);
  return {
    ...demoDesk,
    daily: {
      [today]: {
        album_ids: ids,
        sent: null,
        marks: {},
        opener: ids[0],
        closer: null,
        flow: [
          {
            id: "run",
            label: "No more than 2 of a genre in a row",
            ok: false,
            value: "Jazz, 2 to 4",
          },
          {
            id: "opener",
            label: "Opener airs first",
            ok: true,
            value: demoDesk.albums[ids[0]].title,
          },
          { id: "closer", label: "Closer airs last", ok: false, value: "Not set" },
        ],
      },
    },
  };
}

const SEGUES = [
  "Both lean on long, patient builds, so the room stays still.",
  "A deliberate lift: brighter tempo after the slow opener.",
  "Same label and era; the horns carry straight across.",
  "Drops the energy for a breather before the peak.",
  "The peak of the show: the most driving record here.",
  "Eases down with warm, unhurried grooves.",
  "Lands the night on its quietest, longest record.",
];

/** What Sequence answers for the open week: its log reversed, with synthetic
 *  segues and energy, as the Producer would draft it. */
export function sequenceDraft(): SequenceDraft {
  const week = demoDesk.weeks[demoDesk.weeks.length - 1];
  const ids = week.entries.map((e) => e.album_id).reverse();
  return {
    source: "producer",
    note: null,
    steps: ids.map((album_id, i) => ({
      album_id,
      segue: i ? SEGUES[(i - 1) % SEGUES.length] : null,
      energy: [2, 3, 4, 2, 5, 4, 1][i % 7],
    })),
    opener: ids[0],
    closer: ids[ids.length - 1],
    flow: [
      { id: "run", label: "No more than 2 of a genre in a row", ok: true, value: "" },
      { id: "opener", label: "Opener airs first", ok: true, value: demoDesk.albums[ids[0]].title },
      {
        id: "closer",
        label: "Closer airs last",
        ok: true,
        value: demoDesk.albums[ids[ids.length - 1]].title,
      },
    ],
  };
}
/** Refine's first turn on withDailyMix's lineup: the middle jazz album out,
 *  an album from the crate in, and the last album moved up. */
export function refineDraft(): RefineDraft {
  const ids = Object.values(withDailyMix().daily)[0].album_ids;
  const extra = Object.values(demoDesk.albums).find(
    (a) => !ids.includes(a.id) && a.genre !== "jazz" && a.genre !== "unsorted",
  );
  const after = [ids[0], ids[1], ids[4], extra?.id ?? "", ids[3]].filter(Boolean);
  return {
    reply: "I took one jazz record out and lifted the middle, keeping to your older-leaning Tune.",
    album_ids: after,
    opener: ids[0],
    closer: null,
    changes: [
      { album_id: ids[4], change: "moved", why: "Brighter, so it lifts the middle." },
      ...(extra
        ? [{ album_id: extra.id, change: "added" as const, why: "Breaks the jazz run." }]
        : []),
      { album_id: ids[2], change: "removed", why: "Third jazz record in a row." },
    ],
    seconds: after.reduce((t, id) => t + demoDesk.albums[id].seconds, 0),
    cost_usd: 0.0011,
  };
}
/** Refine's answer to "why?": an explanation that leaves the lineup as it is. */
export function refineAnswer(): RefineDraft {
  const first = refineDraft();
  return {
    ...first,
    reply:
      "It's a Gold record off the log for seven weeks, and its warm, slow open eases out of the opener.",
    changes: [],
    cost_usd: 0.0007,
  };
}
/** The demo desk's ratings book with an artist and a genre wearing out and
 *  daily mixes rated, so every section of the report has rows. */
export function withWornRatings(): Desk {
  const [artist] = Object.values(demoDesk.artists);
  return {
    ...demoDesk,
    ratings: {
      ...demoDesk.ratings,
      daily: { plays: 9, heavy: 2, keep: 2, neutral: 2, pulled: 1, unrated: 2 },
      worn_artists: [
        { id: artist.id, name: artist.name, plays: 4, verdicts: ["heavy", "keep", "neutral"] },
      ],
      worn_genres: [{ genre: "jazz", name: "Jazz", before: 83, after: 40 }],
    },
  };
}
