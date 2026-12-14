import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen } from "@testing-library/react";
import { createRef } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { DeskProvider } from "../../lib/store";
import { WORKSPACE, demoDesk } from "../../stories/mocks/api";
import { Refine, type RefineConversation, type RefineHandle } from "./Refine";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("reads the stored conversation, asks from outside, and shows the reply when it lands", async () => {
  const order = Object.keys(demoDesk.albums).slice(0, 3);
  const base = { album_ids: order, opener: null, closer: null };
  const owner = (id: string, text: string) =>
    ({ id, role: "owner", text, state: "done", error: null }) as const;
  // Left from before a reload: one question already answered.
  let talk: RefineConversation = {
    turns: [
      owner("t1", "Why open slow?"),
      {
        id: "t2",
        role: "producer",
        text: "It eases in.",
        state: "done",
        error: null,
        base,
        ...base,
        changes: [],
      },
    ],
  };
  const sent: unknown[] = [];
  vi.stubGlobal("fetch", async (path: string, init?: RequestInit) => {
    if (path.endsWith("/spin-session/refine")) {
      if (init?.method === "POST") {
        sent.push(JSON.parse(String(init.body)));
        talk = {
          ...talk,
          turns: [
            ...talk.turns,
            owner("t3", "Why is the first one here?"),
            { id: "t4", role: "producer", text: "", state: "pending", error: null },
          ],
        };
      } else if (talk.turns[talk.turns.length - 1]?.state === "pending") {
        // The job run answers while the screen checks back.
        talk = {
          ...talk,
          turns: talk.turns.map((t) =>
            t.id === "t4"
              ? {
                  ...t,
                  state: "done",
                  text: "It opens on a slow build.",
                  base,
                  ...base,
                  changes: [],
                }
              : t,
          ),
        };
      }
      return Response.json(talk);
    }
    return Response.json(demoDesk);
  });
  const refine = createRef<RefineHandle>();
  render(
    <QueryClientProvider client={new QueryClient()}>
      <DeskProvider workspaceId={WORKSPACE} fallback={() => null}>
        <Refine ref={refine} sessionId="s1" order={order} apply={async () => true} />
      </DeskProvider>
    </QueryClientProvider>,
  );
  expect(await screen.findByText("It eases in.")).toBeTruthy();
  await act(async () => refine.current?.ask("Why is the first one here?"));
  expect(sent).toEqual([{ message: "Why is the first one here?" }]);
  expect(await screen.findByText("Thinking…")).toBeTruthy();
  expect(await screen.findByText("It opens on a slow build.", {}, { timeout: 4000 })).toBeTruthy();
  // An answer that changes nothing offers nothing to use.
  expect(screen.queryByText("Use this lineup")).toBeNull();
});
