import type { Meta, StoryObj } from "@storybook/react-vite";
import { App } from "../../routes/__root";
import { variants, withQueries } from "../mocks/DeskDecorator";
import { demoDesk, mockApi, withToRate, withWornStats } from "../mocks/api";

// History: To rate, Past sessions and Stats.
const meta = {
  title: "Screens/History",
  component: App,
  args: { screen: "history" },
  decorators: [withQueries],
} satisfies Meta<typeof App>;
export default meta;
type Story = StoryObj<typeof meta>;

/** Sessions closed in the last few days with albums to rate, above Past sessions.
 *  The header counts them. */
export const ToRate: Story = { parameters: { msw: mockApi({ desk: withToRate() }) } };
const toRate = variants(ToRate);
export const ToRateDark: Story = toRate.dark;
export const ToRatePhone: Story = toRate.phone;
export const ToRatePhoneDark: Story = toRate.phoneDark;
/** Every album rated. */
export const AllRated: Story = { parameters: { msw: mockApi({ desk: withToRate(true) }) } };
/** One album left to rate in the latest closed session. */
export const LatestSession: Story = {};
/** Stats with an artist and a genre wearing out. */
export const WearingOut: Story = { parameters: { msw: mockApi({ desk: withWornStats() }) } };
/** Nothing played yet. */
export const Empty: Story = {
  parameters: {
    msw: mockApi({
      desk: {
        ...demoDesk,
        spin_sessions: demoDesk.spin_sessions.filter((s) => !s.closed),
        stats: { ...demoDesk.stats, closed_sessions: 0, played: 0, rated: 0 },
      },
    }),
  },
};
