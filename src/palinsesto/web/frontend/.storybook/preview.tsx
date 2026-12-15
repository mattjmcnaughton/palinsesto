import type { Preview } from "@storybook/react-vite";
import { mswLoader } from "msw-storybook-addon/csf3";
import { MINIMAL_VIEWPORTS } from "storybook/viewport";
import "@fontsource-variable/dm-sans/index.css";
import "../src/index.css";
import { mockApi } from "../src/stories/mocks/api";

const preview: Preview = {
  loaders: [mswLoader()],
  // The Session screen remembers its side panel; every story starts on the Library.
  beforeEach: () => localStorage.removeItem("palinsesto-session-panel"),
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
    // "phone" is the width the Phone stories use; the toolbar offers it too.
    viewport: {
      options: {
        ...MINIMAL_VIEWPORTS,
        phone: { name: "Phone", styles: { width: "390px", height: "844px" }, type: "mobile" },
      },
    },
  },
};
export default preview;
