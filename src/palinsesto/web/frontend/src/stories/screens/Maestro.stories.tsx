import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect, userEvent, within } from "storybook/test";
import { App } from "../../routes/__root";
import { variants, withQueries } from "../mocks/DeskDecorator";
import {
  conversation,
  includeConversation,
  maestro,
  mockApi,
  prepReady,
  tuneConversation,
  withLineup,
  withOpenSession,
} from "../mocks/api";

// The Maestro drawer, opened from the header on the Session screen.
const meta = {
  title: "Screens/Maestro",
  component: App,
  args: { screen: "session" },
  decorators: [withQueries],
} satisfies Meta<typeof App>;
export default meta;
type Story = StoryObj<typeof meta>;

const open: Story["play"] = async ({ canvasElement }) => {
  const canvas = within(canvasElement);
  // The header button: on a phone the Session screen has a Maestro tab too.
  await userEvent.click(await canvas.findByRole("button", { name: "Maestro", expanded: false }));
  await expect(await canvas.findByRole("complementary", { name: "Maestro" })).toBeVisible();
};
const openTab =
  (name: RegExp | string): Story["play"] =>
  async (context) => {
    await open(context);
    await userEvent.click(within(context.canvasElement).getByRole("tab", { name }));
  };

/** Fresh: suggestions and the model key it runs on. */
export const Empty: Story = { play: open };
/** A reply with a proposed Pick and a memory to keep. */
export const WithProposals: Story = { parameters: { msw: mockApi({ conversation }) }, play: open };
const proposals = variants(WithProposals);
export const WithProposalsDark: Story = proposals.dark;
export const WithProposalsPhone: Story = proposals.phone;
/** A Pick added on a phone: the toast shows over the full-screen drawer. */
export const AddedToPicksPhone: Story = {
  ...proposals.phone,
  play: async (context) => {
    await open(context);
    const canvas = within(context.canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "Add to Picks" }));
    await expect(await canvas.findByText(/is in Picks\./)).toBeInTheDocument();
  },
};
/** A standing wish drafted as a Tune change, applied, then Undo offered. */
export const TuneChange: Story = {
  parameters: { msw: mockApi({ conversation: tuneConversation }) },
  play: open,
};
const tune = variants(TuneChange);
export const TuneChangeDark: Story = tune.dark;
export const TuneChangePhone: Story = tune.phone;
export const TuneChangeApplied: Story = {
  ...TuneChange,
  play: async (context) => {
    await open(context);
    const canvas = within(context.canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "Apply" }));
    await expect(await canvas.findByRole("button", { name: "Undo" })).toBeInTheDocument();
  },
};

/** An album the Library lacks, proposed for every session this week. */
export const KeepAllWeek: Story = {
  parameters: { msw: mockApi({ conversation: includeConversation }) },
  play: open,
};
export const KeepAllWeekPhoneDark: Story = variants(KeepAllWeek).phoneDark;

/** The session's brief at the top, which the Maestro reads each turn. */
export const WithBrief: Story = {
  parameters: {
    msw: mockApi({
      desk: withOpenSession(
        (w) => ({ ...w, brief: "Long drives, nothing after 1990" }),
        withLineup(),
      ),
      conversation,
    }),
  },
  play: open,
};
/** Memories to keep or dismiss. */
/** Opened again while a reply is still on its way: the dots wait for it. */
export const Thinking: Story = {
  parameters: { msw: mockApi({ conversation, pending: "Something warm for the evening?" }) },
  play: open,
};
const thinking = variants(Thinking);
export const ThinkingDark: Story = thinking.dark;
export const ThinkingPhone: Story = thinking.phone;
export const Memory: Story = { play: openTab(/Memory/) };
/** Monday's Prep: proposed Picks, new releases, five-star albums coming back, anniversaries. */
export const Prep: Story = {
  parameters: { msw: mockApi({ prep: prepReady }) },
  play: openTab("Prep"),
};
/** No Prep yet: a button to prepare this week now. */
export const PrepEmpty: Story = { play: openTab("Prep") };
/** No model key yet: turns are refused until the operator provisions one. */
export const NoModelKey: Story = {
  parameters: { msw: mockApi({ maestro: { ...maestro, model_key: { state: "missing" } } }) },
  play: open,
};
