import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { type Desk, type SpinSession, nextPlaylistName, sessionTitle } from "../../lib/desk";
import { DeskProvider, useStore } from "../../lib/store";
import { WORKSPACE, demoDesk, withOpenSession } from "../../stories/mocks/api";
import type { RefineConversation, RefineTurn } from "./Refine";
import { SessionView } from "./SessionView";

const base = `/api/workspaces/${WORKSPACE}`;
const LINEUP = openOf(demoDesk).entries.map((e) => e.album_id);
const OTHER = Object.keys(demoDesk.albums).find((id) => !LINEUP.includes(id)) as string;
const title = (id: string) => demoDesk.albums[id].title;

function openOf(desk: Desk): SpinSession {
  return desk.spin_sessions.find((s) => s.id === desk.open_spin_session_id) as SpinSession;
}

/** A fake server for the Session screen: it keeps the desk and the Refine
 *  conversation, logs each write, and can hold or fail one. The Maestro
 *  answers a turn by swapping the lineup's last album for `OTHER`. */
function fakeServer(start: Desk) {
  let desk = start;
  let talk: RefineConversation = { turns: [] };
  const writes: string[] = [];
  const held = new Map<string, () => void>();
  const failing = new Set<string>();
  // True while a Send is under way, as the server reports it.
  let sending = false;
  const open = () => openOf(desk);
  const change = (edit: (s: SpinSession) => SpinSession) => {
    desk = withOpenSession(edit, desk);
  };
  const lineup = () => {
    const s = open();
    return { album_ids: s.entries.map((e) => e.album_id), pinned: s.pinned };
  };
  const entry = (album_id: string) =>
    LINEUP.includes(album_id)
      ? (openOf(demoDesk).entries.find((e) => e.album_id === album_id) as SpinSession["entries"][0])
      : {
          album_id,
          lane: "manual" as const,
          reason: "",
          stars: null,
          missed: false,
          note: "",
          feature: null,
        };

  const answer = async (route: string, body: Record<string, unknown>) => {
    if (route.startsWith("PUT /upcoming-sessions/")) {
      const day = route.split("/").pop() as string;
      const others = desk.upcoming_sessions.filter((u) => u.starts_on !== day);
      const was = desk.upcoming_sessions.find((u) => u.starts_on === day) ?? {
        starts_on: day,
        brief: "",
        tune: null,
      };
      desk = { ...desk, upcoming_sessions: [...others, { ...was, ...body }] };
      return;
    }
    switch (route) {
      case "PUT /spin-session/brief":
        return change((s) => ({ ...s, brief: String(body.brief) }));
      case "POST /spin-session/generate":
        return change((s) => ({
          ...s,
          entries: [...new Set([...s.entries.map((e) => e.album_id), ...LINEUP])].map(entry),
        }));
      case "PUT /spin-session/lineup": {
        const ids = body.album_ids as string[];
        return change((s) => ({
          ...s,
          entries: ids.map(entry),
          // Left out, the pins of the albums that stay are kept.
          pinned: ((body.pinned as string[] | undefined) ?? s.pinned).filter((id) =>
            ids.includes(id),
          ),
        }));
      }
      case "PUT /spin-session/finalize":
        return change((s) => ({ ...s, finalized: Boolean(body.final) }));
      case "POST /spotify/send": {
        const ids = open().entries.map((e) => e.album_id);
        return change((s) => ({
          ...s,
          finalized: true,
          sent: {
            at: "2026-12-15T12:00:00+00:00",
            service: "spotify",
            playlist_ref: "spotify:playlist:synthetic",
            // As the server records it: the name the template gives today.
            name: nextPlaylistName(desk, s),
            album_ids: ids,
            tracks: 40,
            left_out: 0,
          },
        }));
      }
    }
  };

  const fetch = async (path: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET";
    const route = `${method} ${path.slice(base.length)}`;
    if (route === "GET /desk") return Response.json({ ...desk, sending });
    if (route === "GET /jobs")
      return Response.json({
        sync: desk.sync,
        tagging: desk.tagging,
        trails: desk.trails,
        sending,
      });
    if (route.endsWith(" /spin-session/refine")) {
      if (method === "POST") {
        writes.push(route);
        const n = talk.turns.length;
        const owner: RefineTurn = {
          id: `t${n}`,
          role: "owner",
          text: JSON.parse(String(init.body)).message,
          state: "done",
          error: null,
        };
        const reply: RefineTurn = {
          id: `t${n + 1}`,
          role: "producer",
          text: "",
          state: "pending",
          error: null,
          base: lineup(),
        };
        talk = { turns: [...talk.turns, owner, reply] };
      } else if (method === "GET") {
        // The job run answers while the screen checks back.
        talk = {
          turns: talk.turns.map((t) => {
            if (t.state !== "pending" || !t.base) return t;
            const ids = [...t.base.album_ids.slice(0, -1), OTHER];
            return {
              ...t,
              state: "done",
              text: "Swapped *the closer*.",
              album_ids: ids,
              pinned: (t.base.pinned ?? []).filter((id) => ids.includes(id)),
              changes: [{ album_id: OTHER, change: "added", why: "Ends softer." }],
              seconds: 0,
            };
          }),
        };
      }
      return Response.json(talk);
    }
    writes.push(route);
    const wait = held.get(route);
    if (route === "POST /spotify/send") sending = true;
    if (wait) await new Promise<void>((resolve) => held.set(route, resolve));
    sending = false;
    if (failing.delete(route))
      return Response.json(
        { detail: { code: "unavailable", message: "Try again." } },
        { status: 503 },
      );
    await answer(route, init.body ? JSON.parse(String(init.body)) : {});
    return Response.json(desk);
  };

  return {
    fetch,
    writes,
    desk: () => desk,
    lineup,
    /** Hold the next `route` until release() is called. */
    hold(route: string) {
      held.set(route, () => {});
      return () => {
        const resolve = held.get(route);
        held.delete(route);
        resolve?.();
      };
    },
    failNext: (route: string) => failing.add(route),
  };
}

/** The toast, which the app shell shows. */
function Toast() {
  return <output>{useStore().toast?.msg}</output>;
}

// The demo desk's open session is Monday 16 November; weeks 40 to 46 are closed.
const TODAY = "2026-11-16";

function show(start: Desk, day?: string) {
  const server = fakeServer(start);
  mount(server, day);
  return server;
}

/** The screen on `server`, with a way to leave it and come back while the
 *  app stays open. */
function mount(server: ReturnType<typeof fakeServer>, day?: string) {
  vi.stubGlobal("fetch", server.fetch);
  function App() {
    const [here, setHere] = useState(true);
    return (
      <DeskProvider workspaceId={WORKSPACE} fallback={() => null}>
        <button type="button" onClick={() => setHere(!here)}>
          {here ? "Elsewhere" : "Back"}
        </button>
        {here && <SessionView day={day} today={TODAY} />}
        <Toast />
      </DeskProvider>
    );
  }
  render(
    <QueryClientProvider client={new QueryClient()}>
      <App />
    </QueryClientProvider>,
  );
}

/** A step button; the first of its name is the step's own. */
const step = (name: string) =>
  screen.getAllByRole("button", { name: new RegExp(`^(\\d|Done)?\\s*${name}$`) })[0];
const pin = (verb: "Pin" | "Unpin", id: string) =>
  screen.getByRole("button", { name: `${verb} ${title(id)}` });
const settle = () => act(() => new Promise((r) => setTimeout(r, 0)));

beforeEach(() => {
  // Where the panel choice is kept; Node's own localStorage shadows jsdom's.
  const kept = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => kept.get(k) ?? null,
    setItem: (k: string, v: string) => kept.set(k, v),
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("generates, refines, applies and undoes with the pins, then finalizes and sends", async () => {
  const empty = withOpenSession((s) => ({ ...s, entries: [], pinned: [] }));
  const server = show(empty);

  await screen.findByText("Generate, or add an album from your Library.");
  fireEvent.click(step("Generate"));
  await waitFor(() => expect(server.lineup().album_ids).toEqual(LINEUP));

  // Pin the first and the last album on their rows.
  const last = LINEUP[LINEUP.length - 1];
  fireEvent.click(await waitFor(() => pin("Pin", LINEUP[0])));
  await waitFor(() => expect(server.lineup().pinned).toEqual([LINEUP[0]]));
  fireEvent.click(await waitFor(() => pin("Pin", last)));
  await waitFor(() => expect(server.lineup().pinned).toEqual([LINEUP[0], last]));
  expect(pin("Unpin", last).getAttribute("aria-pressed")).toBe("true");
  const pinned = server.lineup();

  // Why? on a row opens the Maestro and asks there.
  fireEvent.click(screen.getByRole("button", { name: `Why ${title(LINEUP[2])}?` }));
  expect(await screen.findByText(`Why is ${title(LINEUP[2])}`, { exact: false })).toBeTruthy();
  // While the reply is on its way, the dots show in its place.
  expect(await screen.findByRole("img", { name: "Thinking" })).toBeTruthy();
  // The reply's Markdown renders, with no stray asterisks.
  const closer = await screen.findByText("the closer", { selector: "em" }, { timeout: 4000 });
  expect(closer.closest("li")?.textContent).toContain("Swapped the closer.");

  // Using the revision drops the last album's pin with it and says so in the
  // conversation; Undo there brings both back.
  fireEvent.click(await screen.findByRole("button", { name: "Apply" }));
  await waitFor(() => expect(server.lineup().album_ids).toContain(OTHER));
  expect(server.lineup().pinned).toEqual([LINEUP[0]]);
  expect(await screen.findByText("Lineup updated")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Undo last edit" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Undo" }));
  await waitFor(() => expect(server.lineup()).toEqual(pinned));
  expect(screen.queryByText("Lineup updated")).toBeNull();

  // Applied again, the lineup's own Undo brings it back too.
  fireEvent.click(await screen.findByRole("button", { name: "Apply" }));
  await waitFor(() => expect(server.lineup().album_ids).toContain(OTHER));
  fireEvent.click(await screen.findByRole("button", { name: "Undo last edit" }));
  await waitFor(() => expect(server.lineup()).toEqual(pinned));

  // The revision grew from this lineup, pins and all, so it is offered again;
  // unpinning an album makes it another lineup.
  expect(await screen.findByRole("button", { name: "Apply" })).toBeTruthy();
  fireEvent.click(pin("Unpin", LINEUP[0]));
  await waitFor(() => expect(server.lineup().pinned).toEqual([last]));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Apply" })).toBeNull());

  // Generate fills a short lineup around its albums, and Undo takes that back.
  fireEvent.click(screen.getByRole("button", { name: `Remove ${title(LINEUP[1])}` }));
  await waitFor(() => expect(server.lineup().album_ids).not.toContain(LINEUP[1]));
  const short = server.lineup();
  fireEvent.click(step("Generate"));
  await waitFor(() => expect(server.lineup().album_ids).toContain(LINEUP[1]));
  expect(await screen.findByText("Filled from Tune.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Undo last edit" }));
  await waitFor(() => expect(server.lineup()).toEqual(short));

  // On a full lineup, a Generate that finds few other albums says so.
  fireEvent.click(step("Generate"));
  await waitFor(() => expect(server.lineup().album_ids).toContain(LINEUP[1]));
  fireEvent.click(step("Generate"));
  expect(await screen.findByText("Few other albums fit, so most stayed.")).toBeTruthy();

  // Finalize, then a Send that fails, then one that works.
  fireEvent.click(step("Finalize"));
  await waitFor(() => expect(openOf(server.desk()).finalized).toBe(true));
  server.failNext("POST /spotify/send");
  fireEvent.click(screen.getByRole("button", { name: "Send to Spotify" }));
  await waitFor(() => expect(server.writes[server.writes.length - 1]).toBe("POST /spotify/send"));
  await settle();
  expect(openOf(server.desk()).sent).toBeNull();
  fireEvent.click(await screen.findByRole("button", { name: "Send to Spotify" }));
  expect(await screen.findByRole("button", { name: "Start next session" })).toBeTruthy();
  expect(server.writes.filter((w) => w === "POST /spotify/send")).toHaveLength(2);
}, 20000);

it("shows a revision's albums in the lineup, used one at a time or all, in step with Refine", async () => {
  const server = show(withOpenSession((s) => ({ ...s, entries: [], pinned: [] })));
  await screen.findByText("Generate, or add an album from your Library.");
  fireEvent.click(step("Generate"));
  await waitFor(() => expect(server.lineup().album_ids).toEqual(LINEUP));
  const last = LINEUP[LINEUP.length - 1];
  const row = (id: string) =>
    screen.getAllByText(title(id), { selector: "strong" })[0].closest(".lineup-row") as HTMLElement;
  // OTHER in the place the revision gives it, before the album it replaces.
  const oneUsed = [...LINEUP.slice(0, -1), OTHER, last];
  const chatApply = () => screen.queryByRole("button", { name: "Apply" });

  // The Maestro's revision swaps the last album for OTHER.
  fireEvent.click(screen.getAllByRole("tab", { name: "Maestro" })[0]);
  fireEvent.change(await screen.findByLabelText("Message the Maestro"), {
    target: { value: "softer ending" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  await waitFor(() => expect(chatApply()).toBeTruthy(), { timeout: 4000 });
  expect(row(OTHER).dataset.proposed).toBe("added");
  expect(within(row(OTHER)).getByText("Proposed")).toBeTruthy();
  expect(row(last).dataset.proposed).toBe("removed");
  // Nothing changed yet.
  expect(server.lineup().album_ids).toEqual(LINEUP);

  // One album from the lineup: OTHER comes in, the last album stays, and the
  // rest is still proposed in both places.
  fireEvent.click(screen.getByRole("button", { name: `Apply ${title(OTHER)}` }));
  await waitFor(() => expect(server.lineup().album_ids).toEqual(oneUsed));
  expect(row(OTHER).dataset.proposed).toBeUndefined();
  expect(row(last).dataset.proposed).toBe("removed");
  expect(chatApply()).toBeTruthy();

  // Then the other: the lineup is the revision, and the chat offers nothing.
  fireEvent.click(screen.getByRole("button", { name: `Apply ${title(last)}` }));
  await waitFor(() => expect(server.lineup().album_ids).toEqual([...LINEUP.slice(0, -1), OTHER]));
  await waitFor(() => expect(chatApply()).toBeNull());
  expect(document.querySelector("[data-proposed]")).toBeNull();

  // Undo takes back the one album, and it is proposed again.
  fireEvent.click(screen.getByRole("button", { name: "Undo last edit" }));
  await waitFor(() => expect(server.lineup().album_ids).toEqual(oneUsed));
  await waitFor(() => expect(row(last).dataset.proposed).toBe("removed"));

  // Apply all from the lineup, undone from the chat.
  fireEvent.click(screen.getByRole("button", { name: "Apply all" }));
  await waitFor(() => expect(server.lineup().album_ids).toEqual([...LINEUP.slice(0, -1), OTHER]));
  expect(await screen.findByText("Lineup updated")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Undo" }));
  await waitFor(() => expect(server.lineup().album_ids).toEqual(oneUsed));
}, 20000);

it("drags an album to another place, with a pointer or the keyboard, and its pin goes along", async () => {
  // jsdom has no scrolling.
  vi.stubGlobal("scrollBy", () => {});
  const server = show(withOpenSession((s) => ({ ...s, pinned: [] })));
  const first = LINEUP[0];
  fireEvent.click(await screen.findByRole("button", { name: `Pin ${title(first)}` }));
  await waitFor(() => expect(server.lineup().pinned).toEqual([first]));

  // Rows have no layout here, so any pointer position past them is the end.
  const grip = screen.getByRole("button", { name: `Drag ${title(first)}` });
  const pointer = (type: string, clientY: number) =>
    act(() => {
      grip.dispatchEvent(new MouseEvent(type, { bubbles: true, clientY, button: 0 }));
    });
  pointer("pointerdown", 0);
  pointer("pointermove", 500);
  // Meanwhile the lineup shows where it would land, and nothing is saved.
  const titles = () =>
    [...document.querySelectorAll(".lineup-row .credit > strong")].map((e) => e.textContent);
  expect(titles()[titles().length - 1]).toBe(title(first));
  expect(server.lineup().album_ids[0]).toBe(first);
  pointer("pointerup", 500);
  await waitFor(() => expect(server.lineup().album_ids).toEqual([...LINEUP.slice(1), first]));
  expect(server.lineup().pinned).toEqual([first]);

  // A cancelled drag saves nothing.
  const writes = server.writes.length;
  const again = screen.getByRole("button", { name: `Drag ${title(first)}` });
  act(() => {
    again.dispatchEvent(new MouseEvent("pointerdown", { bubbles: true, clientY: 500 }));
    again.dispatchEvent(new MouseEvent("pointermove", { bubbles: true, clientY: -500 }));
    again.dispatchEvent(new MouseEvent("pointercancel", { bubbles: true }));
  });
  await settle();
  expect(server.writes.length).toBe(writes);

  // The keyboard moves it one place at a time from its grip.
  fireEvent.keyDown(screen.getByRole("button", { name: `Drag ${title(first)}` }), {
    key: "ArrowUp",
  });
  await waitFor(() => expect(server.lineup().album_ids.slice(-2)[0]).toBe(first));
});

it("shows a Send is heard at once and until Spotify answers, also after coming back", async () => {
  const server = show(withOpenSession((s) => ({ ...s, finalized: true, sent: null })));
  const button = () => screen.getByRole("button", { name: "Send to Spotify" });
  const release = server.hold("POST /spotify/send");
  fireEvent.click(await screen.findByRole("button", { name: "Send to Spotify" }));
  // At once, before the server answers: busy, and a second press sends nothing.
  expect(button().getAttribute("aria-busy")).toBe("true");
  expect(button().hasAttribute("disabled")).toBe(true);
  expect(step("Send").getAttribute("aria-busy")).toBe("true");
  fireEvent.click(button());
  await settle();
  expect(server.writes.filter((w) => w === "POST /spotify/send")).toHaveLength(1);

  // Another screen and back, with the app still open.
  fireEvent.click(screen.getByRole("button", { name: "Elsewhere" }));
  fireEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(
    (await screen.findByRole("button", { name: "Send to Spotify" })).getAttribute("aria-busy"),
  ).toBe("true");

  // Opened again from scratch, as after a reload or on another device.
  cleanup();
  mount(server);
  await waitFor(() => expect(button().getAttribute("aria-busy")).toBe("true"));

  // Spotify answers: the reopened screen follows it to Sent.
  release();
  expect(
    await screen.findByRole("button", { name: "Start next session" }, { timeout: 6000 }),
  ).toBeTruthy();
  expect(server.writes.filter((w) => w === "POST /spotify/send")).toHaveLength(1);
}, 15000);

it("calls the session by its playlist name, and once sent by the name Spotify has", async () => {
  const day = openOf(demoDesk).starts_on;
  const named = (template: string, desk: Desk): Desk => ({
    ...desk,
    playlist_names: { session: template },
  });
  const server = show(
    named(
      "YYYY-MM-DD-weekly",
      withOpenSession((s) => ({ ...s, finalized: true, sent: null })),
    ),
  );
  const heading = () => screen.getByRole("heading", { level: 1 });
  await waitFor(() => expect(heading().textContent).toBe(`${day}-weekly`));

  fireEvent.click(await screen.findByRole("button", { name: "Send to Spotify" }));
  expect(
    await screen.findByText(`Sent. ${day}-weekly is a private Spotify playlist.`),
  ).toBeTruthy();
  cleanup();

  // A template changed after Send renames the playlist only on the next Send.
  show(named("YYYY MM DD Palinsesto Mix", server.desk()));
  await waitFor(() => expect(heading().textContent).toBe(`${day}-weekly`));
});

it("saves an edited brief before a step clicked while it saves, once, and not after a failed save", async () => {
  const server = show(demoDesk);
  const brief = await screen.findByLabelText("Brief");
  const finalize = step("Finalize");

  // Edit, then click Finalize: the click blurs the field, whose save is slow.
  const release = server.hold("PUT /spin-session/brief");
  server.failNext("PUT /spin-session/brief");
  fireEvent.change(brief, { target: { value: "long  drives" } });
  act(() => brief.focus());
  act(() => finalize.focus());
  fireEvent.click(finalize);
  fireEvent.click(finalize);
  await settle();
  expect(server.writes).toEqual(["PUT /spin-session/brief"]);
  // The save fails: the step waits for the owner.
  release();
  await settle();
  await settle();
  expect(server.writes).toEqual(["PUT /spin-session/brief"]);
  expect(openOf(server.desk()).finalized).toBe(false);

  // Clicking again saves the brief first, then finalizes on it.
  fireEvent.click(step("Finalize"));
  await waitFor(() => expect(openOf(server.desk()).finalized).toBe(true));
  expect(server.writes).toEqual([
    "PUT /spin-session/brief",
    "PUT /spin-session/brief",
    "PUT /spin-session/finalize",
  ]);
  expect(openOf(server.desk()).brief).toBe("long drives");
  expect(within(document.body).getByLabelText("Brief")).toHaveProperty("value", "long drives");
});

it("shows a past day as it played, with its name and whether it was sent", async () => {
  const past = demoDesk.spin_sessions.find((s) => s.name === "Week 45") as SpinSession;
  const server = show(
    {
      ...demoDesk,
      spin_sessions: demoDesk.spin_sessions.map((s) =>
        s.id === past.id ? { ...s, sent: null } : s,
      ),
    },
    past.starts_on,
  );
  const name = sessionTitle(demoDesk, past);
  expect(await screen.findByRole("heading", { name })).toBeTruthy();
  expect(screen.getByText("Not sent")).toBeTruthy();
  for (const e of past.entries) expect(screen.getByText(title(e.album_id))).toBeTruthy();
  // Nothing on a past day changes it.
  expect(screen.queryByRole("button", { name: /Generate|Finalize|Remove/ })).toBeNull();
  expect(screen.queryByLabelText("Brief")).toBeNull();
  // Back to the week before, on to the week after.
  expect(screen.getByRole("link", { name: /^Previous day/ }).getAttribute("href")).toBe(
    "#/?day=2026-10-26",
  );
  expect(screen.getByRole("link", { name: /^Next day/ }).getAttribute("href")).toBe(
    "#/?day=2026-11-09",
  );
  expect(server.writes).toEqual([]);
});

it("writes the brief of a day ahead without touching the open session", async () => {
  const server = show(demoDesk, "2026-11-17");
  const brief = await screen.findByLabelText("Brief");
  expect(screen.getByRole("link", { name: /^Previous day/ }).getAttribute("href")).toBe("#/");
  fireEvent.change(brief, { target: { value: " slow   morning " } });
  fireEvent.blur(brief);
  await waitFor(() =>
    expect(server.desk().upcoming_sessions).toEqual([
      { starts_on: "2026-11-17", brief: "slow morning", tune: null },
    ]),
  );
  expect(server.writes).toEqual(["PUT /upcoming-sessions/2026-11-17"]);

  // Its Tune: the sliders only, kept beside the brief; guidance and limits stay the Workspace's.
  // jsdom has no modal dialogs: open it as a browser would.
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  fireEvent.click(screen.getByRole("button", { name: "Tune" }));
  expect(screen.queryByLabelText("Guidance")).toBeNull();
  fireEvent.change(screen.getByLabelText("Target length"), { target: { value: "2" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(server.desk().upcoming_sessions[0].tune?.hours).toBe(2));
  expect(server.desk().upcoming_sessions[0].brief).toBe("slow morning");
  expect(server.writes).not.toContain("PUT /tune");
  expect(server.desk().tune).toEqual(demoDesk.tune);
  expect(openOf(server.desk()).brief).toBe(openOf(demoDesk).brief);
});
