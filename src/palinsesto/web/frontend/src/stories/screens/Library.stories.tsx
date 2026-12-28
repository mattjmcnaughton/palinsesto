import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect, userEvent, within } from "storybook/test";
import { App } from "../../routes/__root";
import { variants, withQueries } from "../mocks/DeskDecorator";
import { demoDesk, mockApi, withKicked } from "../mocks/api";

// The Library and an album page.
const meta = {
  title: "Screens/Library",
  component: App,
  args: { screen: "library" },
  decorators: [withQueries],
} satisfies Meta<typeof App>;
export default meta;
type Story = StoryObj<typeof meta>;

const albumId = (title: string) =>
  Object.values(demoDesk.albums).find((a) => a.title === title)?.id;

export const Library: Story = {};
const library = variants(Library);
export const LibraryDark: Story = library.dark;
export const LibraryPhone: Story = library.phone;
/** Linked to Spotify and Bandcamp. */
export const AlbumPage: Story = { args: { albumId: albumId("Promises") } };
const album = variants(AlbumPage);
export const AlbumPageDark: Story = album.dark;
export const AlbumPagePhone: Story = album.phone;
export const AlbumPagePhoneDark: Story = album.phoneDark;
/** Linked to Spotify only. */
export const AlbumPageSpotifyOnly: Story = { args: { albumId: albumId("Untrue") } };
/** The kicked-out albums, and one's page with Bring back. */
export const KickedOut: Story = {
  args: { albumId: albumId("Promises") },
  parameters: { msw: mockApi({ desk: withKicked() }) },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "Kicked out 2" }));
    await expect(await canvas.findByRole("button", { name: "Bring back" })).toBeInTheDocument();
  },
};
/** Find an album the Library lacks, then add it marked Keep all week. */
export const FindAlbum: Story = {
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    await userEvent.click(await canvas.findByRole("button", { name: "Find album" }));
    await userEvent.type(canvas.getByRole("textbox", { name: "Title" }), "Harbour Lights");
    await userEvent.type(canvas.getByRole("textbox", { name: "Artist" }), "Tidewater Rockers");
    await userEvent.click(canvas.getByRole("button", { name: "Find" }));
    await expect(await canvas.findByRole("button", { name: "Keep all week" })).toBeInTheDocument();
  },
};
const find = variants(FindAlbum);
export const FindAlbumDark: Story = find.dark;
export const FindAlbumPhone: Story = find.phone;
export const FindAlbumPhoneDark: Story = find.phoneDark;
/** Nothing found. */
export const FindAlbumNone: Story = {
  parameters: { msw: mockApi({ found: null }) },
  play: FindAlbum.play,
};
