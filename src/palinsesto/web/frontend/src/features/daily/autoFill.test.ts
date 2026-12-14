import { expect, it } from "vitest";
import type { Desk } from "../../lib/desk";
import { demoDesk } from "../../stories/mocks/api";
import { autoFill } from "./autoFill";

const base = Object.values(demoDesk.albums)[0];
const older = { ...base, id: "older", artist_ids: ["a"], released: "1960-01-01", seconds: 3600 };
const newer = { ...older, id: "newer", artist_ids: ["b"], released: "2025-01-01" };
const used = { ...newer, id: "used", released: "2026-01-01" };
const unpinned = { opener: null, closer: null, flow: [] };
const desk = {
  ...demoDesk,
  weeks: [],
  albums: { older, newer, used },
  daily: { "2026-12-14": { album_ids: ["used"], sent: null, marks: {}, ...unpinned } },
};

it.each([
  [0, 50, 1, ["newer"]],
  [100, 50, 1, ["older"]],
  [50, 0, 1, ["older"]],
  [50, 100, 1, ["newer"]],
  [50, 0, 2, ["older", "newer"]],
] as const)(
  "ranks discovery %i, era %i for %i hours without repeating Monday",
  (discovery, era, hours, expected) => {
    const mix_settings = { ...desk.mix_settings, discovery, era, hours };
    expect(
      autoFill({ ...desk, mix_settings }, ["2026-12-14", "2026-12-15"], [], [newer, used, older]),
    ).toEqual(expected);
  },
);

it.each([
  ["variety", 0, "jazz"],
  ["variety", 100, "folk"],
  ["album_length", 0, "folk"],
  ["album_length", 100, "jazz"],
  ["track_length", 0, "jazz"],
  ["track_length", 100, "folk"],
] as const)("uses %s at %i when extending a lineup", (key, value, expected) => {
  const opener = { ...used, genre: "jazz" as const, artist_ids: ["c"], seconds: 1800 };
  const choices = [
    { ...older, id: "jazz", genre: "jazz" as const, seconds: 3600, tracks: 20 },
    { ...newer, id: "folk", genre: "folk" as const, seconds: 2400, tracks: 4 },
  ];
  const mix_settings = { ...desk.mix_settings, hours: 1, [key]: value };
  expect(autoFill({ ...desk, mix_settings }, [], [opener], choices)).toEqual([opener.id, expected]);
});

it("leaves out an artist pulled on a daily mix's aircheck until a later verdict", () => {
  const week = { ...demoDesk.weeks[0], starts_on: "2026-11-23", closed: true, sent: null };
  const kept = {
    ...week,
    entries: [{ ...week.entries[0], album_id: "older", verdict: "keep" as const }],
  };
  const daily = {
    ...desk.daily,
    "2026-12-03": {
      album_ids: ["older"],
      sent: null,
      marks: { older: { verdict: "pulled" as const, note: "" } },
      ...unpinned,
    },
  };
  const pick = (d: Desk) => autoFill(d, [], [], [older, newer]);
  expect(pick({ ...desk, daily })).toEqual(["newer"]);
  // A week that closes after the day wins.
  const later = { ...kept, starts_on: "2026-12-07" };
  expect(pick({ ...desk, daily, weeks: [later] })).toContain("older");
  // A week before it does not.
  expect(pick({ ...desk, daily, weeks: [kept] })).toEqual(["newer"]);
  // A later Neutral says nothing about the artist, so it stays pulled.
  const neutral = { ...later, entries: [{ ...later.entries[0], verdict: "neutral" as const }] };
  expect(pick({ ...desk, daily, weeks: [neutral] })).toEqual(["newer"]);
});

it("puts Up next first, even outside the crate's filter, and stops at the hours", () => {
  const mix_settings = { ...desk.mix_settings, discovery: 100, era: 50, hours: 1 };
  const queued = { ...desk, mix_settings, up_next: ["used", "newer"] };
  expect(autoFill(queued, ["2026-12-14"], [], [older])).toEqual(["newer"]);
});
