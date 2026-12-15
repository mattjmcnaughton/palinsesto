import type { Meta, StoryObj } from "@storybook/react-vite";
import { useState } from "react";
import { Clock } from "../../components/Clock";
import { openSession } from "../../lib/desk";
import { useStore } from "../../lib/store";
import { dark, withDesk } from "../mocks/DeskDecorator";
import { demoDesk, mockApi, withOpenSession } from "../mocks/api";

// The clock: one turn is the maximum length, each album an arc coloured by genre.
const meta = { title: "Components/Clock", decorators: [withDesk] } satisfies Meta;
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

export const Default: Story = { render: () => <ClockOf /> };
export const Dark: Story = { ...Default, globals: dark };
/** Hovering a candidate previews it as a dashed arc. */
export const WithGhost: Story = { render: () => <ClockOf ghost /> };
/** Over the maximum: the overrun shows as a red outer arc. */
export const Overrun: Story = {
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
