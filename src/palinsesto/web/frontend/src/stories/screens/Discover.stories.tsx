import type { Meta, StoryObj } from "@storybook/react-vite";
import { App } from "../../routes/__root";
import { variants, withQueries } from "../mocks/DeskDecorator";
import {
  discoverEmpty,
  discoverFinding,
  discoverWithClip,
  mockApi,
  withUpNext,
} from "../mocks/api";

// Discover: new albums one at a time, each marked Interested or Not for me.
const meta = {
  title: "Screens/Discover",
  component: App,
  args: { screen: "discover" },
  decorators: [withQueries],
} satisfies Meta<typeof App>;
export default meta;
type Story = StoryObj<typeof meta>;

/** One album with its reason and source, Looking for above, and Up next below. */
export const Waiting: Story = { parameters: { msw: mockApi({ desk: withUpNext }) } };
const waiting = variants(Waiting);
export const WaitingDark: Story = waiting.dark;
export const WaitingPhone: Story = waiting.phone;
export const WaitingPhoneDark: Story = waiting.phoneDark;
/** An album MusicBrainz links to Spotify: Spotify's player plays a clip. */
export const WithClip: Story = {
  parameters: { msw: mockApi({ desk: withUpNext, discover: discoverWithClip }) },
};
const withClip = variants(WithClip);
export const WithClipPhone: Story = withClip.phone;
export const WithClipPhoneDark: Story = withClip.phoneDark;
/** Nothing waiting: start a batch. */
export const Empty: Story = { parameters: { msw: mockApi({ discover: discoverEmpty }) } };
/** A batch running. */
export const Finding: Story = { parameters: { msw: mockApi({ discover: discoverFinding }) } };
