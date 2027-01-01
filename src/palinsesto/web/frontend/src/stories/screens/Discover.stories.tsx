import type { Meta, StoryObj } from "@storybook/react-vite";
import { App } from "../../routes/__root";
import { variants, withQueries } from "../mocks/DeskDecorator";
import { discoverBoth, discoverEmpty, discoverFinding, mockApi, withUpNext } from "../mocks/api";

// Discover: new albums one at a time, each marked Interested or Not for me.
const meta = {
  title: "Screens/Discover",
  component: App,
  args: { screen: "discover" },
  decorators: [withQueries],
} satisfies Meta<typeof App>;
export default meta;
type Story = StoryObj<typeof meta>;

/** One album with its reason, source and Spotify's player, the two sections
 * and Looking for above, and Up next below. */
export const Waiting: Story = {
  parameters: { msw: mockApi({ desk: withUpNext, discover: discoverBoth }) },
};
const waiting = variants(Waiting);
export const WaitingDark: Story = waiting.dark;
export const WaitingPhone: Story = waiting.phone;
export const WaitingPhoneDark: Story = waiting.phoneDark;
/** Nothing waiting: start a batch. */
export const Empty: Story = { parameters: { msw: mockApi({ discover: discoverEmpty }) } };
/** A batch running. */
export const Finding: Story = { parameters: { msw: mockApi({ discover: discoverFinding }) } };
