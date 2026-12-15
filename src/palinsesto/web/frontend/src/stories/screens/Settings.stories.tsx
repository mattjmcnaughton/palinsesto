import type { Meta, StoryObj } from "@storybook/react-vite";
import { App } from "../../routes/__root";
import { variants, withQueries } from "../mocks/DeskDecorator";
import { demoDesk, mockApi, withTagging } from "../mocks/api";

// Settings: Services, Schedules, Playlist names, Genre tagging, Agents and Rules.
const meta = {
  title: "Screens/Settings",
  component: App,
  args: { screen: "settings" },
  decorators: [withQueries],
} satisfies Meta<typeof App>;
export default meta;
type Story = StoryObj<typeof meta>;

export const Settings: Story = {};
const settings = variants(Settings);
export const SettingsDark: Story = settings.dark;
export const SettingsPhone: Story = settings.phone;
export const SettingsPhoneDark: Story = settings.phoneDark;
/** Genre tagging in progress. */
export const Tagging: Story = {
  parameters: {
    msw: mockApi({
      desk: withTagging({ state: "running", counts: { checked: 36, matched: 31, sorted: 29 } }),
    }),
  },
};
/** The public profile on, at /p/matt, with every section. */
export const PublicProfileOn: Story = {
  parameters: {
    msw: mockApi({
      desk: {
        ...demoDesk,
        public_profile: {
          on: true,
          handle: "matt",
          name: "Matt",
          sections: ["session", "five_stars", "most_played"],
        },
      },
    }),
  },
};
const profileOn = variants(PublicProfileOn);
export const PublicProfileOnPhoneDark: Story = profileOn.phoneDark;
