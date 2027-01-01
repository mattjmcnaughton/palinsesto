import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Desk } from "../../lib/desk";
import { App } from "../../routes/__root";
import { WORKSPACE, demoDesk, discover, discoverBoth, session } from "../../stories/mocks/api";
import type { Discover, DiscoverCard } from "./DiscoverView";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const base = `/api/workspaces/${WORKSPACE}`;
const [lanterns, harmattan, lowTide] = discover.waiting;
const queued = Object.keys(demoDesk.albums)[0];
const queuedTitle = demoDesk.albums[queued].title;
const finding = {
  id: "00000000-0000-4000-8000-0000000000d0",
  state: "running",
  steps: 3,
  counts: { searched: 1 },
  error_code: null,
  created_at: "2026-12-14T12:00:00+00:00",
  finished_at: null,
} as Discover["run"];

/** A fake server whose answers a test can hold back, as a slow network would. */
function serve(start: Discover) {
  let waiting: DiscoverCard[] = [...start.waiting];
  let desk: Desk = demoDesk;
  const calls: string[] = [];
  const gates = new Map<string, Promise<void>>();
  const refused = new Set<string>();
  const view = (): Discover => ({ ...start, waiting });
  vi.stubGlobal("fetch", async (path: string, init?: RequestInit) => {
    const call = `${init?.method ?? "GET"} ${path.replace(base, "")}`;
    calls.push(call);
    if (path === "/api/auth/session") return Response.json(session);
    // Read now: a read held back answers with what was true when it arrived.
    const before = call === "GET /discover" ? view() : null;
    const gate = gates.get(call);
    if (gate) {
      gates.delete(call);
      await gate;
    }
    if (before) return Response.json(before);
    if (call === "GET /desk") return Response.json(desk);
    if (refused.has(call))
      return Response.json(
        { detail: { code: "discovery_settled", message: "That album is already decided." } },
        { status: 409 },
      );
    const decided = call.match(/^POST \/discover\/([^/]+)$/);
    if (decided) {
      const card = waiting.find((c) => c.id === decided[1]) as DiscoverCard;
      waiting = waiting.filter((c) => c.id !== card.id);
      const { decision } = JSON.parse(String(init?.body));
      if (decision === "passed") return Response.json({ ...card, state: "passed" });
      desk = { ...desk, up_next: [queued] };
      return Response.json(desk);
    }
    const undone = call.match(/^POST \/discover\/([^/]+)\/undo$/);
    if (undone) {
      const card = start.waiting.find((c) => c.id === undone[1]) as DiscoverCard;
      waiting = start.waiting.filter((c) => c.id === card.id || waiting.includes(c));
      desk = { ...desk, up_next: [] };
      return Response.json(desk);
    }
    if (call.startsWith("DELETE /discover/up-next/")) {
      desk = { ...desk, up_next: [] };
      return Response.json(desk);
    }
    if (call === "PUT /discover/guidance")
      return Response.json({ ...view(), ...JSON.parse(String(init?.body)) });
    if (call === "POST /discover") return Response.json({ ...view(), run: finding });
    return Response.json({ detail: "Not found" }, { status: 404 });
  });
  return {
    calls,
    refuse: (call: string) => refused.add(call),
    /** Hold the next answer to `call` until the returned function runs. */
    hold(call: string) {
      let open = () => {};
      gates.set(
        call,
        new Promise<void>((resolve) => {
          open = resolve;
        }),
      );
      return () => act(async () => open());
    },
  };
}

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <App screen="discover" />
    </QueryClientProvider>,
  );
  return {
    /** A read of Discover, as the batch's polling makes every few seconds. */
    poll: () => client.refetchQueries({ queryKey: ["discover", WORKSPACE] }),
  };
}

/** Let a finished read reach the screen; the query cache tells it on a timer. */
const settle = () => act(() => new Promise((resolve) => setTimeout(resolve, 20)));

const button = (name: string | RegExp) => screen.getByRole("button", { name });

it("moves on at once, and a read made before a decision lands never brings the album back", async () => {
  const server = serve({ ...discover, run: finding });
  const { poll } = show();
  await screen.findByText(lanterns.title);

  const passing = server.hold(`POST /discover/${lanterns.id}`);
  fireEvent.click(button("Not for me"));
  expect(screen.getByText(harmattan.title)).toBeTruthy();
  expect(screen.queryByText(lanterns.title)).toBeNull();
  // The server still lists it: the write has not landed yet.
  const reads = () => server.calls.filter((c) => c === "GET /discover").length;
  const before = reads();
  await act(poll);
  await settle();
  expect(reads()).toBe(before + 1);
  expect(screen.queryByText(lanterns.title)).toBeNull();
  expect(screen.getByRole("tab", { name: "New artists 2" })).toBeTruthy();
  await passing();
  await screen.findByRole("button", { name: "Undo Not for me" });

  const marking = server.hold(`POST /discover/${harmattan.id}`);
  fireEvent.click(button("Interested"));
  expect(screen.getByText(lowTide.title)).toBeTruthy();
  await act(poll);
  await settle();
  expect(screen.queryByText(harmattan.title)).toBeNull();
  await marking();
  await screen.findByRole("button", { name: "Undo Interested" });
  expect(screen.getByRole("heading", { name: /Up next/ })).toBeTruthy();

  fireEvent.click(button(`Remove ${queuedTitle} from Up next`));
  await waitFor(() => expect(screen.queryByRole("heading", { name: /Up next/ })).toBeNull());
  expect(server.calls).toContain(`DELETE /discover/up-next/${queued}`);
});

it("brings the album back on Undo, even past a read that started before it", async () => {
  const server = serve(discover);
  const { poll } = show();
  await screen.findByText(lanterns.title);
  fireEvent.click(button("Not for me"));
  fireEvent.click(await screen.findByRole("button", { name: "Undo Not for me" }));
  await screen.findByText(lanterns.title);

  fireEvent.click(button("Not for me"));
  const undo = await screen.findByRole("button", { name: "Undo Not for me" });
  // A read that leaves before the undo and answers after it.
  const stale = server.hold("GET /discover");
  void poll();
  await waitFor(() => expect(server.calls[server.calls.length - 1]).toBe("GET /discover"));
  fireEvent.click(undo);
  await screen.findByText(lanterns.title);
  await stale();
  await settle();
  expect(screen.getByText(lanterns.title)).toBeTruthy();
  expect(screen.getByRole("tab", { name: "New artists 3" })).toBeTruthy();
});

it("puts the album back and says why when a decision fails", async () => {
  const server = serve(discover);
  show();
  await screen.findByText(lanterns.title);
  server.refuse(`POST /discover/${lanterns.id}`);
  const refusing = server.hold(`POST /discover/${lanterns.id}`);
  fireEvent.click(button("Interested"));
  expect(screen.queryByText(lanterns.title)).toBeNull();
  await refusing();
  await screen.findByText(lanterns.title);
  expect(screen.getByText("That album is already decided.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: /Undo/ })).toBeNull();
});

it("finds albums when Find is clicked straight from Looking for, after saving it", async () => {
  const server = serve({ waiting: [], run: null, guidance: "" });
  show();
  const field = await screen.findByLabelText("Looking for");
  fireEvent.change(field, { target: { value: "Ethio-jazz from the 70s" } });
  const saving = server.hold("PUT /discover/guidance");
  // Pressing the button takes focus from the field before the click lands.
  fireEvent.blur(field);
  fireEvent.click(button("Find new albums"));
  expect(server.calls).not.toContain("POST /discover");
  await saving();
  await screen.findByText("Finding albums…");
  const writes = server.calls.filter((c) => !c.startsWith("GET"));
  expect(writes).toEqual(["PUT /discover/guidance", "POST /discover"]);
});

it("shows Your artists first, each section with its own count, and switches on a tab", async () => {
  serve(discoverBoth);
  show();
  await screen.findByText("Second Ferry");
  expect(screen.getByRole("tab", { name: "Your artists 1", selected: true })).toBeTruthy();
  expect(screen.getByRole("tab", { name: "New artists 3" })).toBeTruthy();
  expect(screen.queryByText(lanterns.title)).toBeNull();
  fireEvent.click(screen.getByRole("tab", { name: "New artists 3" }));
  expect(screen.getByText(lanterns.title)).toBeTruthy();
  expect(screen.queryByText("Second Ferry")).toBeNull();
});
