import type { Meta, StoryObj } from "@storybook/react-vite";
import { RouterProvider, createHashHistory, createRouter } from "@tanstack/react-router";
import { useState } from "react";
import { routeTree } from "../../routeTree.gen";
import { App } from "../../routes/__root";
import { variants, withQueries } from "../mocks/DeskDecorator";
import { mockApi, withToRate } from "../mocks/api";

// The whole app as the browser sees it: the sign-in gate, then the screens.
const meta = {
  title: "Screens/App",
  component: App,
  args: { screen: "session" },
  decorators: [withQueries],
} satisfies Meta<typeof App>;
export default meta;
type Story = StoryObj<typeof meta>;

/** The app on its real routes: the header's links and theme button work,
 *  so every screen can be clicked through in light and dark. */
export const ClickThrough: Story = {
  parameters: { msw: mockApi({ desk: withToRate() }) },
  render: function ClickThroughApp() {
    const [router] = useState(() => createRouter({ routeTree, history: createHashHistory() }));
    return <RouterProvider router={router} />;
  },
};
export const SignedOut: Story = { parameters: { msw: mockApi({ desk: "signed_out" }) } };
const signedOut = variants(SignedOut);
export const SignedOutDark: Story = signedOut.dark;
export const SignedOutPhone: Story = signedOut.phone;
export const SignedOutPhoneDark: Story = signedOut.phoneDark;
export const Loading: Story = { parameters: { msw: mockApi({ desk: "loading" }) } };
export const Failed: Story = { parameters: { msw: mockApi({ desk: "failed" }) } };
