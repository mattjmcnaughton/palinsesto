import type { Meta, StoryObj } from "@storybook/react-vite";
import { HttpResponse } from "msw";
import { expect, userEvent, within } from "storybook/test";
import { App } from "../../routes/__root";
import { variants, withQueries } from "../mocks/DeskDecorator";
import {
  demoDesk,
  mockApi,
  refineTalk,
  sequenceDraft,
  withFeature,
  withFinalized,
  withLineup,
  withNotSent,
  withOpenSession,
  withPlaylistName,
  withSent,
  withTagging,
  withTrailPicks,
} from "../mocks/api";

// The Session screen: the open session's poster, its lineup and the Library or Refine beside it.
const meta = {
  title: "Screens/Session",
  component: App,
  args: { screen: "session" },
  decorators: [withQueries],
} satisfies Meta<typeof App>;
export default meta;
type Story = StoryObj<typeof meta>;

/** Generated from Tune: a lane and reason under each album, its first album pinned, a jazz run flagged. */
export const Lineup: Story = { parameters: { msw: mockApi({ desk: withLineup() }) } };
const lineup = variants(Lineup);
export const LineupDark: Story = lineup.dark;
export const LineupPhone: Story = lineup.phone;
export const LineupPhoneDark: Story = lineup.phoneDark;
/** Generate on a phone: the toast shows at the top, clear of the lineup's rows. */
export const GeneratedPhone: Story = {
  ...lineup.phone,
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    const [generate] = await canvas.findAllByRole("button", { name: "Generate" });
    await userEvent.click(generate);
    await expect(await canvas.findByText("Filled from Tune.")).toBeInTheDocument();
  },
};

/** Tune open: the sliders, the limits each lineup must meet, and the guidance. */
export const TuneOpen: Story = {
  ...Lineup,
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    const [tune] = await canvas.findAllByRole("button", { name: "Tune" });
    await userEvent.click(tune);
    await expect(await canvas.findByRole("heading", { name: "Limits" })).toBeVisible();
  },
};
const tuneOpen = variants(TuneOpen);
export const TuneOpenDark: Story = tuneOpen.dark;
export const TuneOpenPhone: Story = tuneOpen.phone;
export const TuneOpenPhoneDark: Story = tuneOpen.phoneDark;

/** The open session before Generate: Tune and Generate, or albums from the Library. */
export const Empty: Story = {
  parameters: { msw: mockApi({ desk: withOpenSession((s) => ({ ...s, entries: [] })) }) },
};
/** A new Workspace: nothing in the Library and nothing to generate from. */
export const NewWorkspace: Story = {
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

const refineTab = () => {
  localStorage.setItem("palinsesto-session-panel", "maestro");
  return () => localStorage.removeItem("palinsesto-session-panel");
};
/** Refine, read back from the server: a revised lineup to use, then a question
 *  answered. Why? on a row asks the next one. */
export const Refined: Story = {
  beforeEach: refineTab,
  parameters: { msw: mockApi({ desk: withLineup(), refine: refineTalk() }) },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await expect(await canvas.findByText("Apply")).toBeInTheDocument();
    const [, why] = canvas.getAllByRole("button", { name: /^Why / });
    await userEvent.click(why);
    await expect(await canvas.findByText("Here's my answer.")).toBeInTheDocument();
  },
};
/** Apply pressed: the conversation says the lineup changed and offers Undo. */
const revised = refineTalk().turns[1];
export const RefineApplied: Story = {
  beforeEach: refineTab,
  parameters: {
    msw: mockApi({
      desk: withLineup(),
      refine: refineTalk(),
      writes: {
        "/spin-session/lineup": () =>
          HttpResponse.json(
            withOpenSession(
              (s) => ({
                ...s,
                pinned: revised.pinned ?? [],
                entries: (revised.album_ids ?? []).map(
                  (album_id) =>
                    s.entries.find((e) => e.album_id === album_id) ?? {
                      ...s.entries[0],
                      album_id,
                      lane: "manual",
                      reason: "",
                    },
                ),
              }),
              withLineup(),
            ),
          ),
      },
    }),
  },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "Apply" }));
    await expect(await canvas.findByText("Lineup updated")).toBeInTheDocument();
  },
};
const applied = variants(RefineApplied);
export const RefineAppliedDark: Story = applied.dark;
export const RefineAppliedPhone: Story = applied.phone;
/** A revision shown in the lineup too: one album proposed in, one out, one
 *  moved, each with Apply, and Apply all above the lineup. */
export const Proposed: Story = {
  beforeEach: refineTab,
  parameters: { msw: mockApi({ desk: withLineup(), refine: refineTalk() }) },
};
const proposedVariants = variants(Proposed);
export const ProposedDark: Story = proposedVariants.dark;
export const ProposedPhone: Story = proposedVariants.phone;
/** Back on the screen while the Maestro is still answering. */
export const Refining: Story = {
  beforeEach: refineTab,
  parameters: { msw: mockApi({ desk: withLineup(), refine: refineTalk(true) }) },
};
const refining = variants(Refining);
export const RefiningDark: Story = refining.dark;
export const RefiningPhone: Story = refining.phone;

/** Sequence pressed: the Maestro's draft with a reason and energy per album. */
export const Sequenced: Story = {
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
/** Finalized: the lineup locked, Reopen and Send. */
export const Finalized: Story = { parameters: { msw: mockApi({ desk: withFinalized() }) } };
/** Send pressed and waiting on Spotify: a spinner on both Send buttons, which stay off. */
export const Sending: Story = {
  parameters: { msw: mockApi({ desk: { ...withFinalized(), sending: true } }) },
};
const sendingVariants = variants(Sending);
export const SendingDark: Story = sendingVariants.dark;
export const SendingPhone: Story = sendingVariants.phone;
/** Sent: Open in Spotify and Start next session. */
export const Sent: Story = { parameters: { msw: mockApi({ desk: withSent() }) } };
const sent = variants(Sent);
export const SentDark: Story = sent.dark;
export const SentPhone: Story = sent.phone;
/** Sent under a long playlist name, which wraps on the poster. */
export const LongName: Story = {
  parameters: {
    msw: mockApi({
      desk: withPlaylistName(
        "YYYY-MM-DD Palinsesto, slow albums for the long drive home (dddd)",
        withSent(),
      ),
    }),
  },
};
const longName = variants(LongName);
export const LongNameDark: Story = longName.dark;
export const LongNamePhone: Story = longName.phone;
export const LongNamePhoneDark: Story = longName.phoneDark;
/** Reopened after Send and changed, so Send again replaces the playlist. */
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

const briefed = withOpenSession(
  (w) => ({ ...w, brief: "Long drives, nothing after 1990" }),
  withLineup(),
);
/** The session's brief on its poster. */
export const WithBrief: Story = { parameters: { msw: mockApi({ desk: briefed }) } };
/** A Feature in the lineup: two albums under one title. */
export const Feature: Story = { parameters: { msw: mockApi({ desk: withFeature() }) } };
export const FeatureDark: Story = variants(Feature).dark;
/** Proposed Picks under the Library's Picks filter, from Trails and the Maestro. */
export const ProposedPicks: Story = {
  parameters: { msw: mockApi({ desk: withTrailPicks() }) },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "Picks" }));
  },
};
/** Kick out pressed on a Library album: how long it stays out. */
export const KickOut: Story = {
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    const [first] = await canvas.findAllByRole("button", { name: /^Kick out / });
    await userEvent.click(first);
    await expect(await canvas.findByRole("button", { name: "For good" })).toBeInTheDocument();
  },
};
/** Genres beyond the original seven in the lineup and the Library, after Genre tagging. */
export const NewGenres: Story = {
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

/** A past day: the session as it played, its name and whether it was sent. */
export const PastDay: Story = {
  args: { day: "2026-11-02" },
  parameters: { msw: mockApi() },
};
const pastDay = variants(PastDay);
export const PastDayPhone: Story = pastDay.phone;
export const PastDayPhoneDark: Story = pastDay.phoneDark;
/** A past day closed without a Send: marked Not sent, with nothing to rate. */
export const PastDayNotSent: Story = {
  args: { day: "2026-11-09" },
  parameters: { msw: mockApi({ desk: withNotSent() }) },
};
const notSent = variants(PastDayNotSent);
export const PastDayNotSentPhone: Story = notSent.phone;
export const PastDayNotSentPhoneDark: Story = notSent.phoneDark;
/** A day ahead of the open session, with the brief written for it. */
export const UpcomingDay: Story = {
  args: { day: "2026-11-17" },
  parameters: {
    msw: mockApi({
      desk: {
        ...demoDesk,
        upcoming_sessions: [
          { starts_on: "2026-11-17", brief: "Slow morning, horns after lunch", tune: null },
        ],
      },
    }),
  },
};
const upcomingDay = variants(UpcomingDay);
export const UpcomingDayPhone: Story = upcomingDay.phone;
export const UpcomingDayPhoneDark: Story = upcomingDay.phoneDark;
