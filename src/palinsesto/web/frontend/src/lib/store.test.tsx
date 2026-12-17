import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  act as settle,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Screen } from "../features/shell/Shell";
import { App } from "../routes/__root";
import {
  SCHEDULES,
  WORKSPACE,
  demoDesk,
  session,
  setup,
  withSync,
  withToRate,
} from "../stories/mocks/api";
import { type Desk, type SyncRun, openSession } from "./desk";
import { DeskProvider, useStore } from "./store";

const base = `/api/workspaces/${WORKSPACE}`;

/** A fake server. It applies each write when it arrives, like Postgres would,
 *  and answers with the desk as it was then; while `hold` is on, the test
 *  decides when each answer reaches the browser. */
function fakeServer(start: Desk) {
  const s = {
    desk: structuredClone(start),
    hold: false,
    held: [] as { what: string; release: () => Promise<void> }[],
    requests: [] as string[],
    /** Runs on each write before the desk is answered. */
    onWrite: (_method: string, _path: string, _body: Record<string, unknown>) => {},
  };
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const path = url.replace(base, "");
    s.requests.push(`${method} ${path}`);
    let body: unknown;
    if (url === "/api/auth/session") body = session;
    else if (url === "/api/api-keys") body = [];
    else if (method !== "GET") {
      const input = init?.body ? JSON.parse(String(init.body)) : {};
      const entry = path.match(/^\/spin-sessions\/([^/]+)\/entries\/([^/]+)$/);
      if (entry) {
        const e = s.desk.spin_sessions
          .find((x) => x.id === entry[1])
          ?.entries.find((x) => x.album_id === entry[2]);
        if (!e) throw new Error(`No entry ${path}`);
        if ("note" in input) e.note = input.note;
        if (input.clear_rating) Object.assign(e, { stars: null, missed: false });
        else if (input.missed) Object.assign(e, { stars: null, missed: true });
        else if (input.stars) Object.assign(e, { stars: input.stars, missed: false });
      }
      const mark = path.match(/^\/artists\/([^/]+)\/mark$/);
      if (mark) s.desk.artists[mark[1]].mark = input.mark;
      const again = path.match(/^\/albums\/([^/]+)\/again$/);
      if (again) s.desk.albums[again[1]].again = input.again;
      s.onWrite(method, path, input);
      body = structuredClone(s.desk);
    } else if (path === "/desk") body = structuredClone(s.desk);
    else if (path === "/jobs") {
      const { sync, tagging, trails } = s.desk;
      body = structuredClone({ sync, tagging, trails });
    } else if (path === "/spotify/setup") body = setup;
    else if (path === "/schedules") body = SCHEDULES;
    else if (path.startsWith("/spotify/sync/imports")) body = [];
    else return Response.json({ detail: "Not found" }, { status: 404 });
    const answer = Response.json(body);
    if (!s.hold) return answer;
    return new Promise<Response>((resolve) => {
      s.held.push({
        what: `${method} ${path}`,
        release: () => settle(async () => resolve(answer)),
      });
    });
  });
  return s;
}

const reads = (s: { requests: string[] }, path: string) =>
  s.requests.filter((r) => r === `GET ${path}`).length;

function open(name: Screen) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <App screen={name} />
    </QueryClientProvider>,
  );
}

const running = (): Desk =>
  withSync({ state: "running", steps: 2, counts: { saved_albums: 10 }, phase: "saved" });

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("keeps the newest rating when quick taps and a note are answered out of order", async () => {
  const s = fakeServer(withToRate());
  open("history");
  const card = within(await screen.findByRole("region", { name: "To rate" })).getAllByRole(
    "article",
  )[0];
  const key = (name: string) => within(card).getByRole("button", { name });
  const pressed = (name: string) => key(name).getAttribute("aria-pressed");
  const note = within(card).getByRole("textbox");

  s.hold = true;
  fireEvent.change(note, { target: { value: "Late night only" } });
  fireEvent.blur(note);
  fireEvent.click(key("5 stars"));
  fireEvent.click(key("4 stars"));
  expect(pressed("4 stars")).toBe("true");
  expect(s.held.map((h) => h.what)).toHaveLength(3);

  // The five-star tap is answered while four stars is still on its way.
  s.hold = false;
  await s.held[1].release();
  expect(pressed("4 stars")).toBe("true");
  expect(pressed("5 stars")).toBe("false");
  await s.held[2].release();
  expect(pressed("4 stars")).toBe("true");
  // The note, sent first, is answered last, with a desk from before either tap.
  const before = reads(s, "/desk");
  await s.held[0].release();
  expect(pressed("4 stars")).toBe("true");
  // Stale answers came back, so the desk is read once more after the last one.
  await waitFor(() => expect(reads(s, "/desk")).toBe(before + 1));
  expect(pressed("4 stars")).toBe("true");
  expect((note as HTMLInputElement).value).toBe("Late night only");

  // Tapping the lit top star clears it; Missed replaces stars.
  fireEvent.click(key("4 stars"));
  await waitFor(() => expect(pressed("4 stars")).toBe("false"));
  fireEvent.click(key("Missed"));
  await waitFor(() => expect(pressed("Missed")).toBe("true"));
  expect(s.desk.spin_sessions.flatMap((x) => x.entries).some((e) => e.missed)).toBe(true);
});

it("marks the lead artist, the newest tap winning", async () => {
  const s = fakeServer(withToRate());
  open("history");
  const card = within(await screen.findByRole("region", { name: "To rate" })).getAllByRole(
    "article",
  )[0];
  const key = (name: RegExp) => within(card).getByRole("button", { name });

  s.hold = true;
  fireEvent.click(key(/^Favourite /));
  fireEvent.click(key(/^Block /));
  expect(key(/^Block /).getAttribute("aria-pressed")).toBe("true");
  expect(key(/^Favourite /).getAttribute("aria-pressed")).toBe("false");
  const id = s.held[0].what.match(/^PUT \/artists\/(.+)\/mark$/)?.[1] ?? "";

  s.hold = false;
  await s.held[0].release();
  expect(key(/^Block /).getAttribute("aria-pressed")).toBe("true");
  await s.held[1].release();
  await waitFor(() => expect(key(/^Block /).getAttribute("aria-pressed")).toBe("true"));
  expect(s.desk.artists[id].mark).toBe("blocked");
});

it("asks for an album again: Must include replaces Play again soon, and a second tap clears", async () => {
  const s = fakeServer(withToRate());
  open("history");
  const cards = within(await screen.findByRole("region", { name: "To rate" })).getAllByRole(
    "article",
  );
  // The demo's latest session opens with an album already Must include.
  const card = cards.find(
    (c) =>
      within(c).getByRole("button", { name: "Must include" }).getAttribute("aria-pressed") ===
      "false",
  );
  if (!card) throw new Error("No card without Must include");
  const key = (name: string) => within(card).getByRole("button", { name });
  const pressed = (name: string) => key(name).getAttribute("aria-pressed");
  const id = (card.querySelector("a.t")?.getAttribute("href") ?? "").split("/").pop() ?? "";

  fireEvent.click(key("Play again soon"));
  await waitFor(() => expect(s.desk.albums[id].again).toBe("soon"));
  fireEvent.click(key("Must include"));
  await waitFor(() => expect(s.desk.albums[id].again).toBe("must"));
  expect([pressed("Play again soon"), pressed("Must include")]).toEqual(["false", "true"]);
  fireEvent.click(key("Must include"));
  await waitFor(() => expect(s.desk.albums[id].again).toBe(null));
  expect(pressed("Must include")).toBe("false");
});

it("stays busy until every overlapping write has settled", async () => {
  const s = fakeServer(demoDesk);
  const client = new QueryClient();
  function Probe() {
    const { act, busy } = useStore();
    return (
      <button type="button" onClick={() => void act("PUT", "/brief", {})}>
        {busy ? "Busy" : "Idle"}
      </button>
    );
  }
  render(
    <QueryClientProvider client={client}>
      <DeskProvider workspaceId={WORKSPACE} fallback={() => null}>
        <Probe />
      </DeskProvider>
    </QueryClientProvider>,
  );
  const button = await screen.findByRole("button", { name: "Idle" });
  s.hold = true;
  fireEvent.click(button);
  fireEvent.click(button);
  expect(button.textContent).toBe("Busy");
  await s.held[0].release();
  expect(button.textContent).toBe("Busy");
  await s.held[1].release();
  expect(button.textContent).toBe("Idle");
});

it("follows a running sync with its progress alone, then reads the desk once it fails", async () => {
  const s = fakeServer(running());
  open("settings");
  await screen.findByRole("button", { name: "Stop sync" });
  expect(reads(s, "/desk")).toBe(1);

  await vi.advanceTimersByTimeAsync(3000);
  await waitFor(() => expect(reads(s, "/jobs")).toBe(1));
  expect(reads(s, "/desk")).toBe(1);

  const failed: SyncRun = {
    ...(s.desk.sync as SyncRun),
    state: "failed",
    error_code: "spotify_token_revoked",
    finished_at: "2026-12-15T10:00:00+00:00",
  };
  s.desk = { ...s.desk, sync: failed };
  await vi.advanceTimersByTimeAsync(3000);
  await waitFor(() => expect(reads(s, "/desk")).toBe(2));
  expect(reads(s, "/jobs")).toBe(2);
  await screen.findByRole("button", { name: "Sync now" });

  // Nothing runs, so an open tab reads nothing more.
  await vi.advanceTimersByTimeAsync(15000);
  expect(reads(s, "/jobs")).toBe(2);
  expect(reads(s, "/desk")).toBe(2);
});

it("does not let a progress read sent before Stop sync bring the run back", async () => {
  const s = fakeServer(running());
  s.onWrite = (method, path) => {
    if (method === "DELETE" && path === "/spotify/sync")
      s.desk.sync = { ...(s.desk.sync as SyncRun), state: "cancelled", finished_at: "x" };
  };
  open("settings");
  const stop = await screen.findByRole("button", { name: "Stop sync" });

  s.hold = true;
  await vi.advanceTimersByTimeAsync(3000);
  await waitFor(() => expect(s.held.map((h) => h.what)).toEqual(["GET /jobs"]));
  fireEvent.click(stop);
  expect(s.held.map((h) => h.what)).toEqual(["GET /jobs", "DELETE /spotify/sync"]);

  s.hold = false;
  await s.held[1].release();
  await screen.findByRole("button", { name: "Sync now" });
  // The progress read answered "running" before the sync stopped; it arrives late.
  await s.held[0].release();
  screen.getByRole("button", { name: "Sync now" });
  expect(screen.queryByRole("button", { name: "Stop sync" })).toBeNull();
  await vi.advanceTimersByTimeAsync(9000);
  expect(reads(s, "/jobs")).toBe(1);
});

it("reads the desk again when a phone comes back to it after a lost answer or a few minutes", async () => {
  const s = fakeServer(demoDesk);
  // The phone locks mid-Generate: the server finishes, but no answer or read gets back.
  let offline = false;
  const server = globalThis.fetch;
  vi.stubGlobal("fetch", async (...args: Parameters<typeof fetch>) => {
    const lost = () => new TypeError("Failed to fetch");
    if (offline) throw lost();
    const answer = await server(...args);
    if (offline) throw lost();
    return answer;
  });
  s.onWrite = () => {
    openSession(s.desk).entries.pop();
    offline = true;
  };
  const back = () => settle(async () => void window.dispatchEvent(new Event("visibilitychange")));
  const lineup = (n: number) => `Lineup (${n})`;
  const n = openSession(s.desk).entries.length;
  open("session");
  await screen.findByRole("button", { name: lineup(n) });

  // A quick look at another app reads nothing.
  await back();
  expect(reads(s, "/desk")).toBe(1);

  fireEvent.click(screen.getAllByRole("button", { name: "Generate" })[0]);
  await screen.findByText("Could not reach Palinsesto. Try again.");
  screen.getByRole("button", { name: lineup(n) });
  offline = false;
  await back();
  await screen.findByRole("button", { name: lineup(n - 1) });
  expect(reads(s, "/desk")).toBe(2);

  // Another device changed the lineup meanwhile.
  openSession(s.desk).entries.pop();
  await vi.advanceTimersByTimeAsync(5 * 60_000 + 1);
  expect(reads(s, "/desk")).toBe(2);
  await back();
  await screen.findByRole("button", { name: lineup(n - 2) });
});

it("never polls while nothing runs", async () => {
  const s = fakeServer(demoDesk);
  open("session");
  await waitFor(() => expect(reads(s, "/desk")).toBe(1));
  await vi.advanceTimersByTimeAsync(15000);
  expect(reads(s, "/jobs")).toBe(0);
  expect(reads(s, "/desk")).toBe(1);
});
