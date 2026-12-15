import type { Meta, StoryObj } from "@storybook/react-vite";
import { SpotifySetup } from "../../features/settings/SpotifySetup";
import { dark, phone, withDesk } from "../mocks/DeskDecorator";
import { mockApi, withSync } from "../mocks/api";

// The Library sync panel under a connected Spotify in Settings: progress, tallies
// and the albums the last sync imported.
const meta = {
  title: "Screens/Library sync",
  component: SpotifySetup,
  decorators: [
    withDesk,
    (Story) => (
      <div className="settings" style={{ height: "100vh", overflow: "auto" }}>
        <Story />
      </div>
    ),
  ],
} satisfies Meta<typeof SpotifySetup>;
export default meta;
type Story = StoryObj<typeof meta>;

/** A library sync reading tracks on the owner's playlists; Settings polls until it ends. */
export const Running: Story = {
  parameters: {
    msw: mockApi({
      desk: withSync({
        state: "running",
        phase: "tracks",
        steps: 14,
        updated_at: new Date(Date.now() - 4000).toISOString(),
        counts: {
          saved_total: 412,
          saved_albums: 412,
          imported: 38,
          already_in_library: 374,
          playlists: 23,
          not_your_playlists: 6,
          palinsesto_playlists: 9,
          playlists_read: 14,
          local_or_episode: 3,
        },
      }),
    }),
  },
};
/** Still on the first step, with a total from Spotify for the bar. */
export const RunningSavedAlbums: Story = {
  parameters: {
    msw: mockApi({
      desk: withSync({
        state: "running",
        phase: "saved",
        steps: 3,
        updated_at: new Date(Date.now() - 2000).toISOString(),
        counts: { saved_total: 412, saved_albums: 150, imported: 41, already_in_library: 109 },
      }),
    }),
  },
};
export const Finished: Story = {
  parameters: {
    msw: mockApi({
      desk: withSync({
        state: "succeeded",
        phase: "done",
        steps: 31,
        counts: {
          saved_total: 412,
          saved_albums: 412,
          imported: 99,
          already_in_library: 374,
          playlists: 23,
          not_your_playlists: 6,
          palinsesto_playlists: 9,
          playlists_read: 23,
          local_or_episode: 3,
          one_track: 187,
          pending_albums: 61,
          playlist_albums: 61,
          rate_limited: 1,
        },
        finished_at: "2026-11-20T07:42:00+00:00",
      }),
    }),
  },
};
/** Spotify answered 429 with Retry-After: the sync waits, holding nothing. */
export const WaitingForSpotify: Story = {
  parameters: {
    msw: mockApi({
      desk: withSync({
        state: "queued",
        phase: "tracks",
        steps: 9,
        updated_at: new Date(Date.now() - 20000).toISOString(),
        not_before: new Date(Date.now() + 11 * 60000).toISOString(),
        counts: {
          since_last_sync: 1,
          saved_albums: 3,
          imported: 3,
          playlists: 23,
          playlists_unchanged: 19,
          playlists_read: 2,
          rate_limited: 1,
        },
      }),
    }),
  },
};
/** A playlist backlog bigger than one sync: the rest waits for the next. */
export const CarriedOver: Story = {
  parameters: {
    msw: mockApi({
      desk: withSync({
        state: "succeeded",
        phase: "done",
        steps: 14,
        counts: {
          saved_albums: 4,
          imported: 100,
          already_in_library: 4,
          playlists: 28,
          playlists_read: 28,
          one_track: 446,
          pending_albums: 100,
          playlist_albums: 100,
          carried_over: 465,
        },
      }),
    }),
  },
};
/** Spotify kept rate-limiting after eight waits, so the sync stopped. */
export const RateLimited: Story = {
  parameters: {
    msw: mockApi({
      desk: withSync({
        state: "failed",
        phase: "albums",
        counts: {
          saved_total: 412,
          saved_albums: 412,
          imported: 52,
          already_in_library: 374,
          playlists: 23,
          playlists_read: 23,
          one_track: 187,
          pending_albums: 61,
          playlist_albums: 14,
          rate_limited: 4,
        },
        error_code: "spotify_rate_limited",
        finished_at: "2026-11-20T07:52:00+00:00",
      }),
    }),
  },
};
/** Palinsesto restarted mid-sync. */
export const Interrupted: Story = {
  parameters: {
    msw: mockApi({
      desk: withSync({
        state: "failed",
        phase: "saved",
        counts: { saved_total: 412, saved_albums: 100, imported: 12, already_in_library: 88 },
        error_code: "interrupted",
      }),
    }),
  },
};
export const FinishedDark: Story = { ...Finished, globals: dark };
export const FinishedPhone: Story = { ...Finished, globals: phone };
export const RunningDark: Story = { ...Running, globals: dark };
