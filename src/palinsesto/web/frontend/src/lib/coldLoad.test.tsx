import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Screen } from "../features/shell/Shell";
import { App } from "../routes/__root";
import { WORKSPACE, demoDesk, session, setup } from "../stories/mocks/api";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

/** Every GET a cold load of one screen makes. Each read costs a trip to the server. */
async function readsOnLoad(name: Screen): Promise<string[]> {
  const reads: string[] = [];
  vi.stubGlobal("fetch", async (path: string, init?: RequestInit) => {
    if ((init?.method ?? "GET") === "GET") reads.push(path);
    const answers: Record<string, unknown> = {
      "/api/auth/session": session,
      [`/api/workspaces/${WORKSPACE}/desk`]: demoDesk,
      [`/api/workspaces/${WORKSPACE}/spotify/setup`]: setup,
    };
    return path in answers
      ? Response.json(answers[path])
      : Response.json({ detail: "Not found" }, { status: 404 });
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <App screen={name} />
    </QueryClientProvider>,
  );
  await waitFor(() => expect(screen.queryByText(/Checking sign-in|Loading your desk/)).toBeNull());
  // Let anything a screen fetches after mounting show up too.
  await new Promise((resolve) => setTimeout(resolve, 50));
  return reads;
}

const desk = `/api/workspaces/${WORKSPACE}/desk`;

it.each<[Screen, string[]]>([
  ["session", ["/api/auth/session", desk]],
  ["discover", ["/api/auth/session", desk, `/api/workspaces/${WORKSPACE}/discover`]],
  ["history", ["/api/auth/session", desk]],
  ["library", ["/api/auth/session", desk]],
  // Settings lists the owner's schedules, and API keys under Agents.
  [
    "settings",
    [
      "/api/auth/session",
      desk,
      `/api/workspaces/${WORKSPACE}/spotify/setup`,
      `/api/workspaces/${WORKSPACE}/schedules`,
      "/api/api-keys",
    ],
  ],
])("a cold %s screen reads only what it shows", async (name, expected) => {
  expect(await readsOnLoad(name)).toEqual(expected);
});
