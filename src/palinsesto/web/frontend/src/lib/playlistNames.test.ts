import { describe, expect, it } from "vitest";
import { hasToken, playlistName } from "./playlistNames";

// The same cases as tests/unit/test_playlist_names.py, so the preview shows
// the name Send gives.
describe("playlistName", () => {
  it.each([
    ["Palinsesto, week W (from D MMM)", "Palinsesto, week 1 (from 4 Jan)"],
    ["Palinsesto, dddd DD MMM YYYY", "Palinsesto, Monday 04 Jan 2027"],
    ["YYYY-MM-DD-weekly", "2027-01-04-weekly"],
    ["YYYY MM DD Palinsesto Mix", "2027 01 04 Palinsesto Mix"],
    ["YYYYMMDD", "20270104"],
    ["ddd D MMMM, YY", "Mon 4 January, 27"],
    ["Week WW", "Week 01"],
    ["DJ Mix MIX Weekly Daily", "DJ Mix MIX Weekly Daily"],
  ])("%s", (template, name) => {
    expect(playlistName(template, "2027-01-04")).toBe(name);
  });

  it("uses the given date for week and day tokens", () => {
    expect(playlistName("W WW D DD M MM", "2026-12-28")).toBe("53 53 28 28 12 12");
  });

  it("needs a date token", () => {
    expect(hasToken("Mix D")).toBe(true);
    expect(hasToken("Mix Weekly")).toBe(false);
  });
});
