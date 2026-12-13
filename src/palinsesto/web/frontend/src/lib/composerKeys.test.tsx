import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { sendOnEnter } from "./composerKeys";

/** An agent's message box: what it sends is what was typed, line breaks and all. */
function Box({ sent }: { sent: string[] }) {
  const [draft, setDraft] = useState("");
  return (
    <textarea
      aria-label="Message"
      value={draft}
      onChange={(event) => setDraft(event.target.value)}
      onKeyDown={(event) => sendOnEnter(event, () => sent.push(draft))}
    />
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("sends on Enter, with or without Cmd or Ctrl, keeping the line breaks typed", () => {
  const sent: string[] = [];
  render(<Box sent={sent} />);
  const box = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(box, { target: { value: "First line\nsecond line" } });
  expect(fireEvent.keyDown(box, { key: "Enter" })).toBe(false);
  fireEvent.keyDown(box, { key: "Enter", metaKey: true });
  fireEvent.keyDown(box, { key: "Enter", ctrlKey: true });
  expect(sent).toEqual([
    "First line\nsecond line",
    "First line\nsecond line",
    "First line\nsecond line",
  ]);
});

it("leaves Shift+Enter, a composing Enter and return on a touch screen to the box", () => {
  const sent: string[] = [];
  render(<Box sent={sent} />);
  const box = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(box, { target: { value: "漢字" } });
  // Not prevented: the textarea starts the new line, or the IME takes the Enter.
  expect(fireEvent.keyDown(box, { key: "Enter", shiftKey: true })).toBe(true);
  expect(fireEvent.keyDown(box, { key: "Enter", isComposing: true })).toBe(true);
  expect(fireEvent.keyDown(box, { key: "Enter", keyCode: 229 })).toBe(true);
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: query === "(pointer: coarse)" }));
  expect(fireEvent.keyDown(box, { key: "Enter" })).toBe(true);
  expect(sent).toEqual([]);
});
