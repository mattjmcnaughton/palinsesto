import type { Meta, StoryObj } from "@storybook/react-vite";
import { useState } from "react";
import { SessionArtwork } from "../../features/session/SessionArtwork";
import "../../features/daily/daily.css";

export default { title: "Components/Session artwork" } satisfies Meta;

const sessions = [
  ["2026-12-11", "Summit"],
  ["2026-12-12", "Midnight Express"],
  ["2026-12-13", "Jungle Boogie"],
  ["2026-12-14", "Desert Disco"],
  ["2026-12-15", "Whale FM"],
];

function Gallery() {
  const [selected, select] = useState(1);
  const [key, title] = sessions[selected];
  return (
    <div style={{ padding: "6vh var(--gutter)", height: "100dvh", overflow: "auto" }}>
      <section className="poster">
        <SessionArtwork sessionKey={key} />
        <h1>{title}</h1>
        <div className="totals">
          6 albums <b /> 52 tracks <b /> 4h 12m
        </div>
        <span className="publish">Send to Spotify</span>
      </section>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 20 }}>
        {sessions.map(([date, name], index) => (
          <button
            key={date}
            type="button"
            className={selected === index ? "btn primary" : "btn"}
            aria-pressed={selected === index}
            onClick={() => select(index)}
          >
            {name}
          </button>
        ))}
      </div>
    </div>
  );
}

export const Rotation: StoryObj = { render: () => <Gallery /> };
export const Night: StoryObj = { ...Rotation, globals: { theme: "dark" } };
