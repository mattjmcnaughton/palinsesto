import type { Meta, StoryObj } from "@storybook/react-vite";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider, createHashHistory, createRouter } from "@tanstack/react-router";
import { HttpResponse } from "msw";
import { useState } from "react";
import { expect, userEvent, within } from "storybook/test";
import { routeTree } from "../../routeTree.gen";
import { App } from "../../routes/__root";
import {
  conversation,
  demoDesk,
  discoverEmpty,
  discoverFinding,
  mockApi,
  prepSheet,
  producer,
  refineTalk,
  sequenceDraft,
  withAircheck,
  withFeature,
  withFinalized,
  withKicked,
  withLineup,
  withOpenSession,
  withSent,
  withTagging,
  withTrailPicks,
  withUpNext,
  withWornRatings,
} from "../mocks/api";

// The whole app as the browser sees it: sign-in gate, then the desk.
const meta = {
  title: "Screens/Desk",
  component: App,
  args: { screen: "session" },
  decorators: [
    (Story) => (
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <Story />
      </QueryClientProvider>
    ),
  ],
} satisfies Meta<typeof App>;
export default meta;
type Story = StoryObj<typeof meta>;

/** The whole app on its real routes: the header's links and theme button work,
 *  so every screen can be clicked through in light and dark. */
export const ClickThrough: Story = {
  parameters: { msw: mockApi({ desk: withAircheck() }) },
  render: function ClickThroughApp() {
    const [router] = useState(() => createRouter({ routeTree, history: createHashHistory() }));
    return <RouterProvider router={router} />;
  },
};
/** The open session before Generate: Tune and Generate, or albums from the crate. */
export const SessionEmpty: Story = {
  parameters: { msw: mockApi({ desk: withOpenSession((s) => ({ ...s, entries: [] })) }) },
};
/** Generated from Tune: reasons under each album, an opener pinned, a jazz run flagged. */
export const Session: Story = { parameters: { msw: mockApi({ desk: withLineup() }) } };
const producerTab = () => localStorage.setItem("palinsesto-session-panel", "producer");
/** Refine with the Producer, read back from the server: a revision to use,
 *  then a question answered. Why? on a row asks the next one. */
export const SessionRefined: Story = {
  beforeEach: () => {
    producerTab();
    return () => localStorage.removeItem("palinsesto-session-panel");
  },
  parameters: { msw: mockApi({ desk: withLineup(), refine: refineTalk() }) },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await expect(await canvas.findByText("Use this lineup")).toBeInTheDocument();
    const [, why] = canvas.getAllByRole("button", { name: /^Why / });
    await userEvent.click(why);
    await expect(await canvas.findByText("Here's my answer.")).toBeInTheDocument();
  },
};
/** Back on the screen while the Producer is still answering. */
export const SessionRefining: Story = {
  beforeEach: () => {
    producerTab();
    return () => localStorage.removeItem("palinsesto-session-panel");
  },
  parameters: { msw: mockApi({ desk: withLineup(), refine: refineTalk(true) }) },
};
/** Finalized: the lineup locked beside the show sheet, Reopen and Send. */
export const SessionFinal: Story = { parameters: { msw: mockApi({ desk: withFinalized() }) } };
/** Sent: on air, Open in Spotify and Start next session. */
export const SessionSent: Story = { parameters: { msw: mockApi({ desk: withSent() }) } };
/** Discover: one new album at a time, Not for me or Interested, with Up next below. */
export const Discover: Story = {
  args: { screen: "discover" },
  parameters: { msw: mockApi({ desk: withUpNext }) },
};
export const DiscoverEmpty: Story = {
  args: { screen: "discover" },
  parameters: { msw: mockApi({ discover: discoverEmpty }) },
};
export const DiscoverFinding: Story = {
  args: { screen: "discover" },
  parameters: { msw: mockApi({ discover: discoverFinding }) },
};
/** Sequence pressed: the Producer's draft with a segue line and energy per album. */
export const SessionSequenced: Story = {
  parameters: {
    msw: mockApi({
      desk: withLineup(),
      writes: { "/sequence": () => HttpResponse.json(sequenceDraft()) },
    }),
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "Sequence" }));
    await expect(await canvas.findByText("Use this order")).toBeInTheDocument();
  },
};
/** Drafted Picks waiting under the crate's Picks filter, from Trails and the Producer. */
export const SessionTrailPicks: Story = {
  parameters: { msw: mockApi({ desk: withTrailPicks() }) },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "Picks" }));
  },
};
/** A Feature on the lineup: two albums under one title. */
export const SessionFeature: Story = {
  parameters: { msw: mockApi({ desk: withFeature() }) },
};
export const LogBook: Story = { args: { screen: "book" } };
/** The ratings book with an artist and a genre wearing out. */
export const LogBookWearingOut: Story = {
  args: { screen: "book" },
  parameters: { msw: mockApi({ desk: withWornRatings() }) },
};
/** The latest closed week and two sessions sent since, some rated. The header lamp stays amber until every album has a verdict. */
export const Aircheck: Story = {
  args: { screen: "aircheck" },
  parameters: { msw: mockApi({ desk: withAircheck() }) },
};
/** Every aired album rated: the lamp turns green. */
export const AircheckRated: Story = {
  args: { screen: "aircheck" },
  parameters: { msw: mockApi({ desk: withAircheck(true) }) },
};
export const Library: Story = { args: { screen: "library" } };
export const AlbumRecord: Story = {
  args: {
    screen: "library",
    albumId: Object.values(demoDesk.albums).find((a) => a.title === "Promises")?.id,
  },
};
/** The Library's kicked-out albums, and one's record with Bring back. */
export const LibraryKicked: Story = {
  args: { screen: "library", albumId: AlbumRecord.args?.albumId },
  parameters: { msw: mockApi({ desk: withKicked() }) },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "Kicked out 2" }));
    await expect(await canvas.findByRole("button", { name: "Bring back" })).toBeInTheDocument();
  },
};
/** Kick out pressed on a crate sleeve: how long it stays out. */
export const SessionKickOut: Story = {
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    const [first] = await canvas.findAllByRole("button", { name: /^Kick out / });
    await userEvent.click(first);
    await expect(await canvas.findByRole("button", { name: "For good" })).toBeInTheDocument();
  },
};
export const Settings: Story = { args: { screen: "settings" } };
/** MusicBrainz tagging in progress; Sources sits under Services in Settings. */
export const SettingsTagging: Story = {
  args: { screen: "settings" },
  parameters: {
    msw: mockApi({
      desk: withTagging({ state: "running", counts: { checked: 36, matched: 31, sorted: 29 } }),
    }),
  },
};
/** Genres beyond the original seven on the lineup and the crate. */
export const SessionWithNewGenres: Story = {
  parameters: {
    msw: mockApi({
      desk: withTagging({
        state: "succeeded",
        counts: { checked: 42, matched: 36, sorted: 34 },
        finished_at: "2026-12-14T08:10:00+00:00",
      }),
    }),
  },
};

const openProducer: Story["play"] = async ({ canvasElement }) => {
  const canvas = within(canvasElement);
  await userEvent.click(await canvas.findByRole("button", { name: /Producer/ }));
  await expect(await canvas.findByRole("complementary", { name: "Producer" })).toBeVisible();
};
const briefed = withOpenSession(
  (w) => ({ ...w, brief: "Long drives, nothing after 1990" }),
  withLineup(),
);
/** The session's brief on its poster. */
export const SessionWithBrief: Story = { parameters: { msw: mockApi({ desk: briefed }) } };
/** The brief at the top of the Producer drawer, which reads it each turn. */
export const ProducerWithBrief: Story = {
  parameters: { msw: mockApi({ desk: briefed, conversation }) },
  play: openProducer,
};
/** The Producer drawer, fresh: suggestions and the model key it runs on. */
export const ProducerEmpty: Story = { play: openProducer };
/** A reply with a drafted Pick and memory waiting for approval. */
export const ProducerWithDrafts: Story = {
  parameters: { msw: mockApi({ conversation }) },
  play: openProducer,
};
/** What it knows: memories to keep or dismiss. */
export const ProducerMemories: Story = {
  play: async (context) => {
    await openProducer(context);
    await userEvent.click(
      within(context.canvasElement).getByRole("tab", { name: /What it knows/ }),
    );
  },
};
const openPrep: Story["play"] = async (context) => {
  await openProducer(context);
  await userEvent.click(within(context.canvasElement).getByRole("tab", { name: "Prep" }));
};
/** Monday's prep sheet: drafted Picks, new releases, Gold back on, anniversaries. */
export const ProducerPrepSheet: Story = {
  parameters: { msw: mockApi({ prep: prepSheet }) },
  play: openPrep,
};
/** No prep sheet yet: what it does and a button to prepare this week now. */
export const ProducerPrepEmpty: Story = { play: openPrep };
/** No model key yet: turns are refused until the operator provisions one. */
export const ProducerNoKey: Story = {
  parameters: { msw: mockApi({ producer: { ...producer, model_key: { state: "missing" } } }) },
  play: openProducer,
};
/** A new Workspace: nothing in the catalog and nothing to generate from. */
export const EmptyDesk: Story = {
  parameters: {
    msw: mockApi({
      desk: {
        ...demoDesk,
        albums: {},
        artists: {},
        candidates: [],
        spin_sessions: [
          { ...demoDesk.spin_sessions[demoDesk.spin_sessions.length - 1], entries: [], sent: null },
        ],
        spotify: { state: "not_set_up" },
      },
    }),
  },
};
/** Reopened after Send and changed, so Send offers to update the playlist. */
export const ChangedSinceSent: Story = {
  parameters: {
    msw: mockApi({
      desk: withOpenSession(
        (w) => ({ ...w, sent: w.sent && { ...w.sent, album_ids: w.sent.album_ids.slice(0, 3) } }),
        withSent(),
      ),
    }),
  },
};
export const SignedOut: Story = { parameters: { msw: mockApi({ desk: "signed_out" }) } };
export const Loading: Story = { parameters: { msw: mockApi({ desk: "loading" }) } };
export const Failed: Story = { parameters: { msw: mockApi({ desk: "failed" }) } };
