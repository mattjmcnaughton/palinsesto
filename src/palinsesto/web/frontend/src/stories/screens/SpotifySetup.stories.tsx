import type { Meta, StoryObj } from "@storybook/react-vite";
import { SpotifySetup } from "../../features/settings/SpotifySetup";
import { withDesk } from "../mocks/DeskDecorator";
import {
  demoDesk,
  failure,
  mockApi,
  setup,
  spotifyError,
  withSpotify,
  withSync,
} from "../mocks/api";

// The setup guide in Settings, in each state it can be in.
const meta = {
  title: "Screens/Spotify setup",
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

const CLIENT_ID = "0123456789abcdef0123456789abcdef";

export const NotSetUp: Story = {
  parameters: { msw: mockApi({ desk: withSpotify({ state: "not_set_up" }) }) },
};
/** Credentials checked with Spotify and saved; Connect is the last step. */
export const CredentialsEntered: Story = {
  parameters: {
    msw: mockApi({
      desk: withSpotify({ state: "credentials", client_id: CLIENT_ID, error: null }),
    }),
  },
};
export const Connected: Story = {};
/** Saving a wrong client ID or secret: Spotify answers invalid_client. */
export const InvalidClient: Story = {
  parameters: { msw: mockApi({ desk: spotifyError("invalid_client") }) },
};
/** Opened at localhost, which Spotify refuses as a redirect URI. */
export const LocalhostRedirect: Story = {
  parameters: {
    msw: mockApi({
      desk: withSpotify({ state: "not_set_up" }),
      setup: {
        redirect_uri: "http://localhost:8000/api/spotify/callback",
        redirect_problem: "localhost",
      },
    }),
  },
};
/** Spotify's own page when the redirect URI is not registered. Shown in the guide's list. */
export const RedirectMismatch: Story = {
  parameters: {
    msw: mockApi({
      desk: withSpotify({ state: "credentials", client_id: CLIENT_ID, error: null }),
      setup,
    }),
  },
  render: () => (
    <>
      <div className="alert" role="alert">
        <h4>Spotify showed: INVALID_CLIENT: Invalid redirect URI</h4>
        <p>
          Spotify stops on its own page and never sends you back, so Palinsesto stays at this step.
          The guide's troubleshooting list below explains the fix.
        </p>
      </div>
      <SpotifySetup />
    </>
  ),
};
export const CancelledConsent: Story = {
  parameters: { msw: mockApi({ desk: spotifyError("access_denied") }) },
};
export const NotAllowlisted: Story = {
  parameters: { msw: mockApi({ desk: spotifyError("not_allowlisted") }) },
};
export const PremiumLapsed: Story = {
  parameters: { msw: mockApi({ desk: spotifyError("premium_required") }) },
};
export const TokenRevoked: Story = {
  parameters: { msw: mockApi({ desk: spotifyError("token_revoked") }) },
};
/** Saving credentials Spotify rejects shows the invalid_client fix inline. */
export const SaveRejected: Story = {
  parameters: {
    msw: mockApi({
      desk: withSpotify({ state: "not_set_up" }),
      writes: {
        "/spotify/credentials": failure(
          409,
          "spotify_invalid_client",
          "Spotify rejected the client ID or secret.",
        ),
      },
    }),
  },
};
/** A library sync running in the background; Settings polls until it ends. */
/** A library sync reading tracks on the owner's playlists; Settings polls until it ends. */
export const Syncing: Story = {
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
export const SyncingSavedAlbums: Story = {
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
export const SyncFinished: Story = {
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
export const SyncWaitingForSpotify: Story = {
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
export const SyncCarriedOver: Story = {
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
export const SyncRateLimited: Story = {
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
export const SyncInterrupted: Story = {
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
/** Connected before sync read saved albums and playlists. */
export const NeedsReconnect: Story = {
  parameters: {
    msw: mockApi({
      desk: withSpotify({ ...demoDesk.spotify, needs_reconnect: true }),
    }),
  },
};
