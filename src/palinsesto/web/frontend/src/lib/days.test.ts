import { expect, it } from "vitest";
import { demoDesk } from "../stories/mocks/api";
import { shownDay, stepDay } from "./desk";

// The demo desk: weeks 40 to 46 closed on Mondays from 28 September, the open
// session on Monday 16 November.
const TODAY = "2026-11-18";
const OPEN = "2026-11-16";

it("shows a closed session's day or a day ahead within reach, else the open session", () => {
  expect(shownDay(demoDesk, undefined, TODAY)).toBe(OPEN);
  expect(shownDay(demoDesk, "2026-11-02", TODAY)).toBe("2026-11-02");
  // A past day with no session, and a date that doesn't exist.
  expect(shownDay(demoDesk, "2026-11-03", TODAY)).toBe(OPEN);
  expect(shownDay(demoDesk, "2026-02-30", TODAY)).toBe(OPEN);
  // Days ahead count from today, not from the open session.
  expect(shownDay(demoDesk, "2027-01-17", TODAY)).toBe("2027-01-17");
  expect(shownDay(demoDesk, "2027-01-18", TODAY)).toBe(OPEN);
});

it("steps back by sessions and forward by days", () => {
  expect(stepDay(demoDesk, OPEN, -1, TODAY)).toBe("2026-11-09");
  expect(stepDay(demoDesk, "2026-11-09", 1, TODAY)).toBe(OPEN);
  expect(stepDay(demoDesk, "2026-09-28", -1, TODAY)).toBeNull();
  expect(stepDay(demoDesk, OPEN, 1, TODAY)).toBe("2026-11-17");
  expect(stepDay(demoDesk, "2026-11-17", -1, TODAY)).toBe(OPEN);
  expect(stepDay(demoDesk, "2027-01-17", 1, TODAY)).toBeNull();
});
