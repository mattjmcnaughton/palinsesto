import type { Meta, StoryObj } from "@storybook/react-vite";
import { useState } from "react";
import { Clock } from "../../components/Clock";
import { Cover } from "../../components/Cover";
import { HistoryView } from "../../features/history/HistoryView";
import { AlbumPage } from "../../features/library/LibraryView";
import { openSession } from "../../lib/desk";
import { useStore } from "../../lib/store";
import { withDesk } from "../mocks/DeskDecorator";
import { demoDesk, mockApi, withOpenSession } from "../mocks/api";

const meta = { title: "Components/Desk", decorators: [withDesk] } satisfies Meta;
export default meta;
type Story = StoryObj;

const firstCandidate = demoDesk.candidates[0]?.album_id ?? null;

function ClockOf({ ghost }: { ghost?: boolean }) {
  const { desk } = useStore();
  const [sel, setSel] = useState<string | null>(null);
  return (
    <div style={{ padding: 40, width: 380 }}>
      <Clock
        desk={desk}
        session={openSession(desk)}
        ghost={ghost && firstCandidate ? desk.albums[firstCandidate] : null}
        selected={sel}
        onSelect={setSel}
      />
    </div>
  );
}

export const ClockDefault: Story = { render: () => <ClockOf /> };
/** Hovering a candidate previews it as a dashed arc. */
export const ClockWithGhost: Story = { render: () => <ClockOf ghost /> };
/** Over eight hours: the overrun shows as a red outer arc. */
export const ClockOverrun: Story = {
  parameters: {
    msw: mockApi({
      desk: withOpenSession((w) => ({
        ...w,
        entries: [
          ...w.entries,
          ...demoDesk.spin_sessions[2].entries,
          ...demoDesk.spin_sessions[3].entries,
        ],
      })),
    }),
  },
  render: () => <ClockOf />,
};

export const History: Story = {
  render: () => (
    <div style={{ height: "100vh", display: "grid" }}>
      <HistoryView today={new Date().toISOString().slice(0, 10)} />
    </div>
  ),
};

function AlbumStory({ title }: { title: string }) {
  const { desk } = useStore();
  const album = Object.values(desk.albums).find((a) => a.title === title);
  return album ? (
    <div style={{ height: "100vh", overflow: "auto" }}>
      <AlbumPage album={album} />
    </div>
  ) : null;
}
/** Linked to Spotify and Bandcamp. */
export const AlbumPageLinks: Story = { render: () => <AlbumStory title="Promises" /> };
export const AlbumPageSpotifyOnly: Story = { render: () => <AlbumStory title="Untrue" /> };

export const Covers: Story = {
  render: () => (
    <div style={{ display: "flex", flexWrap: "wrap", gap: 12, padding: 24 }}>
      {Object.values(demoDesk.albums)
        .slice(0, 12)
        .map((a) => (
          <Cover key={a.id} album={a} className="art" />
        ))}
    </div>
  ),
};
