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
  refineAnswer,
  refineDraft,
  sequenceDraft,
  withAircheck,
  withCurrentWeek,
  withDailyMix,
  withFeature,
  withKicked,
  withTagging,
  withTrailPicks,
  withUpNext,
  withWornRatings,
} from "../mocks/api";

// The whole app as the browser sees it: sign-in gate, then the desk.
const meta = {
  title: "Screens/Desk",
  component: App,
  args: { screen: "log" },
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
export const DailyMix: Story = { args: { screen: "daily" } };
/** Today's mix with an opener pinned and a jazz run the lamp flags. */
export const DailyMixAirOrder: Story = {
  args: { screen: "daily" },
  parameters: { msw: mockApi({ desk: withDailyMix() }) },
};
/** Refine on today's mix: a revision, then a question about one pick. */
export const DailyMixRefined: Story = {
  args: { screen: "daily" },
  parameters: {
    msw: (() => {
      let turn = 0;
      return mockApi({
        desk: withDailyMix(),
        writes: {
          "/refine": () => HttpResponse.json(turn++ ? refineAnswer() : refineDraft()),
        },
      });
    })(),
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "Refine" }));
    const field = canvas.getByLabelText("Message the Producer");
    await userEvent.type(field, "less jazz{Enter}");
    await expect(await canvas.findByText("Use this lineup")).toBeInTheDocument();
    await userEvent.type(field, "why the second one?{Enter}");
    await expect(await canvas.findByText(/Gold record/)).toBeInTheDocument();
  },
};
export const Log: Story = {};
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
export const LogSequenced: Story = {
  parameters: {
    msw: mockApi({ writes: { "/sequence": () => HttpResponse.json(sequenceDraft()) } }),
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "Sequence" }));
    await expect(await canvas.findByText("Use this order")).toBeInTheDocument();
  },
};
/** Drafted Picks waiting in the Picks lane, from Trails and the Producer. */
export const LogTrailPicks: Story = {
  parameters: { msw: mockApi({ desk: withTrailPicks() }) },
};
/** A Feature on the log: two albums under one title, moved and pulled together. */
export const LogFeature: Story = {
  parameters: { msw: mockApi({ desk: withFeature() }) },
};
export const LogBook: Story = { args: { screen: "book" } };
/** The ratings book with an artist and a genre wearing out, and rated daily mixes. */
export const LogBookWearingOut: Story = {
  args: { screen: "book" },
  parameters: { msw: mockApi({ desk: withWornRatings() }) },
};
/** After a week closes: the latest closed week and this week's sent daily mixes,
 *  some rated. The header lamp stays amber until every album has a verdict. */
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
export const DailyMixKickOut: Story = {
  args: { screen: "daily" },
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
/** Genres beyond the original seven on the clock, the log and the meter bridge. */
export const LogWithNewGenres: Story = {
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
const briefed = withCurrentWeek((w) => ({ ...w, brief: "Long drives, nothing after 1990" }));
/** The week's brief under the Program log header. */
export const LogWithBrief: Story = { parameters: { msw: mockApi({ desk: briefed }) } };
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
/** A new Workspace: nothing in the catalog and Dead air on the log. */
export const EmptyDesk: Story = {
  parameters: {
    msw: mockApi({
      desk: {
        ...demoDesk,
        albums: {},
        artists: {},
        candidates: [],
        weeks: [{ ...demoDesk.weeks[demoDesk.weeks.length - 1], entries: [], sent: null }],
        spotify: { state: "not_set_up" },
      },
    }),
  },
};
/** The log changed after it was sent, so Send offers to update the playlist. */
export const ChangedSinceSent: Story = {
  parameters: {
    msw: mockApi({
      desk: withCurrentWeek((w) => ({
        ...w,
        sent: {
          at: "2026-11-17T09:00:00+00:00",
          service: "spotify",
          playlist_ref: "spotify:playlist:4synthetic0000000000pl",
          album_ids: w.entries.slice(0, 3).map((e) => e.album_id),
          tracks: 30,
          left_out: 0,
        },
      })),
    }),
  },
};
export const SignedOut: Story = { parameters: { msw: mockApi({ desk: "signed_out" }) } };
export const Loading: Story = { parameters: { msw: mockApi({ desk: "loading" }) } };
export const Failed: Story = { parameters: { msw: mockApi({ desk: "failed" }) } };
