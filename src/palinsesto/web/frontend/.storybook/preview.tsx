import type { Preview } from "@storybook/react-vite";
import { mswLoader } from "msw-storybook-addon/csf3";
import "@fontsource-variable/dm-sans/index.css";
import "../src/index.css";
import { mockApi } from "../src/stories/mocks/api";

const preview: Preview = {
  loaders: [mswLoader()],
  // Light, dark, or the system's, as the header's theme button sets it.
  globalTypes: {
    theme: {
      description: "Colour theme",
      toolbar: {
        icon: "mirror",
        items: [
          { value: "system", title: "System" },
          { value: "light", title: "Light" },
          { value: "dark", title: "Dark" },
        ],
      },
    },
  },
  initialGlobals: { theme: "system" },
  decorators: [
    (Story, { globals }) => {
      if (globals.theme === "light" || globals.theme === "dark")
        document.documentElement.dataset.theme = globals.theme;
      else delete document.documentElement.dataset.theme;
      return <Story />;
    },
  ],
  parameters: {
    // Every story reads the demo desk unless it sets its own `msw` handlers.
    msw: mockApi(),
    layout: "fullscreen",
  },
};
export default preview;
