import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Album, Desk } from "../../lib/desk";
import { App } from "../../routes/__root";
import { WORKSPACE, demoDesk, session } from "../../stories/mocks/api";

/** The demo desk plus synthetic albums up to 2,000; every 50th is kicked out for good. */
function bigDesk(): Desk {
  const desk: Desk = structuredClone(demoDesk);
  for (let i = 0; Object.keys(desk.albums).length < 2000; i++) {
    const id = `album-${i}`;
    desk.artists[`artist-${i}`] = { id: `artist-${i}`, name: `Group ${i}`, links: [] } as never;
    desk.albums[id] = {
      id,
      title: `Extra ${i}`,
      artist_ids: [`artist-${i}`],
      released: "2024-01-01",
      label: null,
      tracks: 9,
      seconds: 2100,
      genre: "rock",
      upc: null,
      image_url: null,
      note: "",
      links: [],
      kicked: i % 50 === 0 ? { on: "2026-11-01", until: null } : null,
    } satisfies Album;
  }
  return desk;
}

beforeEach(() => {
  const desk = bigDesk();
  vi.stubGlobal("fetch", async (path: string) =>
    path === "/api/auth/session"
      ? Response.json(session)
      : path === `/api/workspaces/${WORKSPACE}/desk`
        ? Response.json(desk)
        : Response.json({ detail: "Not found" }, { status: 404 }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function open(albumId?: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <App screen="library" albumId={albumId} />
    </QueryClientProvider>,
  );
}
const rows = () => document.querySelectorAll("main.v-lib .row");

it("mounts a screenful of a large Library, and the filter reaches any album", async () => {
  open();
  expect(await screen.findByText("2000 albums")).toBeTruthy();
  expect(rows().length).toBeLessThan(100);

  const filter = screen.getByLabelText("Filter library");
  fireEvent.change(filter, { target: { value: "extra 1234" } });
  expect([...rows()].map((r) => r.getAttribute("href"))).toEqual(["#/library/album-1234"]);

  fireEvent.change(filter, { target: { value: "" } });
  expect(rows().length).toBeGreaterThan(1);
  expect(rows().length).toBeLessThan(100);
});

it("Kicked out lists only kicked-out albums", async () => {
  open();
  fireEvent.click(await screen.findByRole("button", { name: "Kicked out 39" }));
  expect(rows().length).toBeGreaterThan(1);
  for (const row of rows())
    expect(within(row as HTMLElement).getByText("Out for good")).toBeTruthy();
});

it("a link to an album far down the list opens its page", async () => {
  open("album-1500");
  expect(await screen.findByRole("heading", { level: 1, name: "Extra 1500" })).toBeTruthy();
});

it("finds an album the Library lacks and adds it kept all week", async () => {
  const desk: Desk = structuredClone(demoDesk);
  const mbid = "00000000-0000-4000-8000-0000000000e1";
  const added: Album = {
    ...Object.values(desk.albums)[0],
    id: "found-1",
    title: "Harbour Lights",
    links: [{ service: "musicbrainz", ref: mbid, matched_by: "search" }],
    again: "week",
    again_on: "2026-12-28",
    again_until: "2027-01-03",
  };
  const sent: { path: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (path: string, init?: RequestInit) => {
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    if (init?.method === "POST") sent.push({ path, body });
    const base = `/api/workspaces/${WORKSPACE}`;
    if (path === "/api/auth/session") return Response.json(session);
    if (path === `${base}/desk`) return Response.json(desk);
    if (path === `${base}/albums/find`)
      return Response.json({
        album: {
          musicbrainz_id: mbid,
          spotify_ref: null,
          title: "Harbour Lights",
          artists: ["Tidewater Rockers"],
          year: 2026,
          image_url: null,
          album_id: null,
        },
      });
    if (path === `${base}/albums`)
      return Response.json({ ...desk, albums: { ...desk.albums, [added.id]: added } });
    return Response.json({ detail: "Not found" }, { status: 404 });
  });
  open();
  fireEvent.change(await screen.findByLabelText("Filter library"), {
    target: { value: "Harbour Lights" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Find “Harbour Lights”" }));
  fireEvent.change(screen.getByRole("textbox", { name: "Artist" }), {
    target: { value: "Tidewater Rockers" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Find" }));
  const find = within(screen.getByRole("region", { name: "Find an album" }));
  fireEvent.click(await find.findByRole("button", { name: "Keep all week" }));
  // Added, the result is the Library's album, with its mark set.
  expect(await find.findByRole("button", { name: "Keep all week", pressed: true })).toBeTruthy();
  expect(sent.map((s) => [s.path.split("/").slice(4).join("/"), s.body])).toEqual([
    ["albums/find", { title: "Harbour Lights", artist: "Tidewater Rockers" }],
    ["albums", { musicbrainz_id: mbid, spotify_ref: null, again: "week" }],
  ]);
  expect(find.getByRole("link", { name: "Harbour Lights" }).getAttribute("href")).toBe(
    "#/library/found-1",
  );
});
