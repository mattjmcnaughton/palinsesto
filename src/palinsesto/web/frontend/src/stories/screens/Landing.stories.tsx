import type { Meta, StoryObj } from "@storybook/react-vite";
import { http, HttpResponse } from "msw";
import { expect, userEvent, within } from "storybook/test";
import { Landing } from "../../features/landing/Landing";
import { phone, variants } from "../mocks/DeskDecorator";

// The signed-out page with Request access. App's SignedOut stories show it from the root.
const accepted = [
  http.post("/api/access-requests", () => HttpResponse.json({ requested: true }, { status: 202 })),
];

const meta = {
  title: "Screens/Landing",
  component: Landing,
  parameters: { msw: accepted },
} satisfies Meta<typeof Landing>;
export default meta;
type Story = StoryObj<typeof meta>;

export const Default: Story = {};
const signedOut = variants(Default);
export const Dark: Story = signedOut.dark;
export const Phone: Story = signedOut.phone;
export const PhoneDark: Story = signedOut.phoneDark;

/** After the sign-in provider, for an account Palinsesto hasn't let in. */
export const NotOnTheList: Story = { args: { refused: true }, globals: phone };

const ask = async (canvasElement: HTMLElement) => {
  const page = within(canvasElement);
  await userEvent.type(page.getAllByLabelText("Email")[0], "jordan@example.test");
  await userEvent.click(page.getAllByRole("button", { name: "Request access" })[0]);
  return page;
};

export const RequestSent: Story = {
  globals: phone,
  play: async ({ canvasElement }) => {
    const page = await ask(canvasElement);
    await expect(await page.findByText("You're on the list.")).toBeVisible();
  },
};

export const TooManyRequests: Story = {
  globals: phone,
  parameters: {
    msw: [
      http.post("/api/access-requests", () =>
        HttpResponse.json(
          {
            detail: {
              code: "too_many_requests",
              message: "Too many requests right now. Try again later.",
            },
          },
          { status: 429 },
        ),
      ),
    ],
  },
  play: async ({ canvasElement }) => {
    const page = await ask(canvasElement);
    await expect(await page.findByRole("alert")).toHaveTextContent("Too many requests");
  },
};

/** The computer screenshots, switched to History. */
export const ComputerHistory: Story = {
  play: async ({ canvasElement }) => {
    const page = within(canvasElement);
    await userEvent.click(page.getByRole("button", { name: "History" }));
    await expect(page.getByRole("button", { name: "History" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await expect(page.getAllByAltText(/History on a computer/)[0]).toBeInTheDocument();
  },
};
