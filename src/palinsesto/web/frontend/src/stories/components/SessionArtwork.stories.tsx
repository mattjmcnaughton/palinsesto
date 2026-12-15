import type { Meta, StoryObj } from "@storybook/react-vite";
import { useState } from "react";
import { SessionArtwork } from "../../features/session/SessionArtwork";
import { type SpinSession, dayLabel, sessionTitle } from "../../lib/desk";
import "../../features/session/session.css";

export default { title: "Components/Session artwork" } satisfies Meta;

// Five consecutive session days show all five prints, one each.
const days = ["2026-12-11", "2026-12-12", "2026-12-13", "2026-12-14", "2026-12-15"];
const STEPS = ["Generate", "Refine", "Finalize", "Send"];

/** The Session screen's poster, its print chosen by the session's day. */
function Poster() {
  const [selected, select] = useState(0);
  const day = days[selected];
  return (
    <main className="spin">
      <section className="poster">
        <SessionArtwork sessionKey={day} />
        <h1>{sessionTitle({ name: "", starts_on: day } as SpinSession)}</h1>
        <div className="totals">
          <span>{dayLabel(day)}</span> <b /> <span>6 albums</span> <b /> <span>52 tracks</span>{" "}
          <b /> <span>4h 12m</span>
        </div>
        <ol className="steps">
          {STEPS.map((name, i) => (
            <li key={name}>
              <button type="button" aria-current={i === 0 ? "step" : undefined}>
                <b>{i + 1}</b>
                {name}
              </button>
            </li>
          ))}
        </ol>
      </section>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 20 }}>
        {days.map((d, index) => (
          <button
            key={d}
            type="button"
            className={selected === index ? "btn primary" : "btn"}
            aria-pressed={selected === index}
            onClick={() => select(index)}
          >
            {dayLabel(d)}
          </button>
        ))}
      </div>
    </main>
  );
}

export const Prints: StoryObj = { render: () => <Poster /> };
export const Dark: StoryObj = { ...Prints, globals: { theme: "dark" } };
