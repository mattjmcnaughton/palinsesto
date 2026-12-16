import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Proposal } from "../../lib/maestro";
import { DeskProvider } from "../../lib/store";
import { WORKSPACE, demoDesk } from "../../stories/mocks/api";
import { TuneCard } from "./TuneCard";

const proposal: Proposal = {
  id: "tune-1",
  tool: "propose_tune",
  state: "pending",
  interface: "producer",
  error: null,
  created_at: "2026-12-16T09:00:00Z",
  album_id: null,
  spotify_ref: null,
  title: "Tune",
  artists: [],
  year: null,
  genre: null,
  image_url: null,
  reason: "A worship opener every session",
  changes: [
    { key: "discovery", from: 50, to: 80 },
    { key: "max_genre_share", from: 40, to: 60 },
    { key: "guidance", from: "- No vocals.", to: "- Quiet mornings.\n- Open with worship." },
  ],
};

const calls: string[] = [];
beforeEach(() => {
  calls.length = 0;
  vi.stubGlobal("fetch", async (path: string, init?: RequestInit) => {
    calls.push(`${init?.method ?? "GET"} ${path.replace(`/api/workspaces/${WORKSPACE}`, "")}`);
    return Response.json(path.endsWith("/dismiss") ? {} : demoDesk);
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows what a Tune change sets, and applies, undoes and applies it again", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <DeskProvider workspaceId={WORKSPACE} fallback={() => null}>
        <TuneCard proposal={proposal} />
      </DeskProvider>
    </QueryClientProvider>,
  );
  expect(await screen.findByText("Experimental 60%")).toBeTruthy();
  expect(screen.getByText("60%")).toBeTruthy();
  // Guidance shows only the lines that change.
  expect(screen.getByText("- Open with worship.")).toBeTruthy();
  expect(screen.getByText("- No vocals.").closest("q")?.dataset.change).toBe("removed");

  fireEvent.click(screen.getByRole("button", { name: "Apply" }));
  fireEvent.click(await screen.findByRole("button", { name: "Undo" }));
  expect(await screen.findByRole("button", { name: "Apply" })).toBeTruthy();
  expect(calls.filter((c) => c.startsWith("POST"))).toEqual([
    "POST /maestro/proposals/tune-1/apply",
    "POST /maestro/proposals/tune-1/undo",
  ]);
});
