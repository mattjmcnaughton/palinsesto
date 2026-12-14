import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen } from "@testing-library/react";
import { createRef } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { DeskProvider } from "../../lib/store";
import { WORKSPACE, demoDesk } from "../../stories/mocks/api";
import { Refine, type RefineHandle } from "./Refine";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("asks from outside as the owner's next turn, with the lineup as it stands", async () => {
  const order = Object.keys(demoDesk.albums).slice(0, 3);
  const sent: unknown[] = [];
  vi.stubGlobal("fetch", async (path: string, init?: RequestInit) => {
    if (path.endsWith("/refine")) {
      sent.push(JSON.parse(String(init?.body)));
      return Response.json({
        reply: "It opens on a slow build.",
        album_ids: order,
        opener: null,
        closer: null,
        changes: [],
        seconds: 0,
        cost_usd: 0.0004,
      });
    }
    return Response.json(demoDesk);
  });
  const refine = createRef<RefineHandle>();
  render(
    <QueryClientProvider client={new QueryClient()}>
      <DeskProvider workspaceId={WORKSPACE} fallback={() => null}>
        <Refine ref={refine} order={order} opener={null} closer={null} apply={async () => true} />
      </DeskProvider>
    </QueryClientProvider>,
  );
  // Closed until asked.
  await screen.findByRole("button", { name: "Refine" });
  await act(async () => refine.current?.ask("Why is the first one here?"));
  expect(await screen.findByText("It opens on a slow build.")).toBeTruthy();
  expect(screen.getByText("Why is the first one here?")).toBeTruthy();
  expect(sent).toEqual([
    {
      album_ids: order,
      opener: null,
      closer: null,
      history: [],
      message: "Why is the first one here?",
    },
  ]);
  // An answer that changes nothing offers nothing to use.
  expect(screen.queryByText("Use this lineup")).toBeNull();
});
