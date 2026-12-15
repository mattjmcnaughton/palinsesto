import type { Meta, StoryObj } from "@storybook/react-vite";
import { Cover } from "../../components/Cover";
import { dark } from "../mocks/DeskDecorator";
import { demoDesk } from "../mocks/api";

// Album covers drawn for albums without artwork.
export default { title: "Components/Cover" } satisfies Meta;

export const Covers: StoryObj = {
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
export const Dark: StoryObj = { ...Covers, globals: dark };
