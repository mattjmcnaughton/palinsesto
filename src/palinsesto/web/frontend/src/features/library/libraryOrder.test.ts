import { expect, it } from "vitest";
import type { Desk, Stars } from "../../lib/desk";
import { demoDesk } from "../../stories/mocks/api";
import { orderLibrary } from "./libraryOrder";

const base = Object.values(demoDesk.albums)[0];
const album = (id: string, artist: string) => ({ ...base, id, title: id, artist_ids: [artist] });
// Added in this order: ann, cy, bo, dee.
const albums = {
  ann: album("ann", "a"),
  cy: album("cy", "c"),
  bo: album("bo", "b"),
  dee: album("dee", "d"),
};
const session = (starts_on: string, closed: boolean, entries: [string, Stars | null][]) => ({
  ...demoDesk.spin_sessions[0],
  id: starts_on,
  starts_on,
  closed,
  played: closed,
  entries: entries.map(([album_id, stars]) => ({
    album_id,
    lane: "manual",
    reason: "",
    note: "",
    stars,
    missed: false,
  })),
});
const desk = {
  ...demoDesk,
  albums,
  artists: {
    a: { id: "a", name: "Ann", links: [], mark: null, marked_on: null },
    b: { id: "b", name: "bo", links: [], mark: null, marked_on: null },
    c: { id: "c", name: "Cy", links: [], mark: null, marked_on: null },
    d: { id: "d", name: "Dee", links: [], mark: null, marked_on: null },
  },
  spin_sessions: [
    // ann got five stars long ago, then one star in a later session.
    session("2026-01-05", true, [
      ["ann", 5],
      ["bo", 4],
    ]),
    session("2026-06-01", true, [["ann", 1]]),
    // The open session has not been played yet.
    session("2026-12-14", false, [["dee", 5]]),
  ],
} as Desk;
const ids = (order: Parameters<typeof orderLibrary>[2], seed = 0) =>
  orderLibrary(desk, Object.values(albums), order, seed).map((a) => a.id);

it.each([
  ["added", ["dee", "bo", "cy", "ann"]],
  ["artist", ["ann", "bo", "cy", "dee"]],
  ["played", ["ann", "bo", "cy", "dee"]],
  ["unplayed", ["cy", "dee", "bo", "ann"]],
  ["stars", ["bo", "ann", "cy", "dee"]],
] as const)("orders the Library by %s", (order, expected) => {
  expect(ids(order)).toEqual(expected);
});

it("keeps one shuffle until it is reshuffled", () => {
  const reversed = orderLibrary(desk, Object.values(albums).reverse(), "shuffle", 1);
  expect(reversed.map((a) => a.id)).toEqual(ids("shuffle", 1));
  const seeds = new Set([1, 2, 3, 4, 5, 6].map((s) => ids("shuffle", s).join()));
  expect(seeds.size).toBeGreaterThan(1);
});
