import { expect, it } from "vitest";
import type { Desk } from "../../lib/desk";
import { demoDesk } from "../../stories/mocks/api";
import { orderCrate } from "./crateOrder";

const base = Object.values(demoDesk.albums)[0];
const album = (id: string, artist: string) => ({ ...base, id, title: id, artist_ids: [artist] });
// Added in this order: ann, cy, bo, dee.
const albums = {
  ann: album("ann", "a"),
  cy: album("cy", "c"),
  bo: album("bo", "b"),
  dee: album("dee", "d"),
};
const week = (starts_on: string, closed: boolean, entries: [string, string | null][]) => ({
  ...demoDesk.weeks[0],
  id: starts_on,
  starts_on,
  closed,
  entries: entries.map(([album_id, verdict]) => ({
    album_id,
    lane: "manual",
    reason: "",
    note: "",
    verdict,
  })),
});
const desk = {
  ...demoDesk,
  albums,
  artists: {
    a: { id: "a", name: "Ann", links: [] },
    b: { id: "b", name: "bo", links: [] },
    c: { id: "c", name: "Cy", links: [] },
    d: { id: "d", name: "Dee", links: [] },
  },
  weeks: [
    // ann was Heavy long ago, then Pulled on a daily mix.
    week("2026-01-05", true, [
      ["ann", "heavy"],
      ["bo", "keep"],
    ]),
    // An open week has not aired yet.
    week("2026-12-14", false, [["dee", "heavy"]]),
  ],
  daily: {
    "2026-06-01": {
      album_ids: ["ann"],
      sent: { ...demoDesk.weeks[0].sent, album_ids: ["ann"] },
      marks: { ann: { verdict: "pulled", note: "" } },
      opener: null,
      closer: null,
      flow: [],
    },
  },
} as Desk;
const ids = (order: Parameters<typeof orderCrate>[2], seed = 0) =>
  orderCrate(desk, Object.values(albums), order, seed).map((a) => a.id);

it.each([
  ["added", ["dee", "bo", "cy", "ann"]],
  ["artist", ["ann", "bo", "cy", "dee"]],
  ["played", ["ann", "bo", "cy", "dee"]],
  ["unplayed", ["cy", "dee", "bo", "ann"]],
  ["verdict", ["bo", "cy", "dee", "ann"]],
] as const)("orders the crate by %s", (order, expected) => {
  expect(ids(order)).toEqual(expected);
});

it("keeps one shuffle until it is reshuffled", () => {
  const reversed = orderCrate(desk, Object.values(albums).reverse(), "shuffle", 1);
  expect(reversed.map((a) => a.id)).toEqual(ids("shuffle", 1));
  const seeds = new Set([1, 2, 3, 4, 5, 6].map((s) => ids("shuffle", s).join()));
  expect(seeds.size).toBeGreaterThan(1);
});
