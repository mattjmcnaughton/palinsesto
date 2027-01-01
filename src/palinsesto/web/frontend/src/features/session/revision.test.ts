import { expect, it } from "vitest";
import { type Lineup, anyProposed, applyOne, proposed, withAdded } from "./revision";

const lineup = (ids: string, pinned = ""): Lineup => ({
  album_ids: ids.split(""),
  pinned: pinned.split("").filter(Boolean),
});

it("proposes what the revision adds, takes out and moves, each in its place", () => {
  // B out, X in after A, and E moved to the front.
  const revision = lineup("EAXCD");
  const p = proposed(revision, "ABCDE".split(""));
  expect(p.added).toEqual(["X"]);
  expect([...p.removed]).toEqual(["B"]);
  expect([...p.moved]).toEqual(["E"]);
  expect(withAdded(revision, "ABCDE".split(""), p.added).map((r) => r.id)).toEqual(
    "AXBCDE".split(""),
  );
  // An album added first, before anything the lineup has, goes first.
  expect(withAdded(lineup("YA"), ["A", "B"], ["Y"]).map((r) => r.id)).toEqual(["Y", "A", "B"]);
});

it("uses one album at a time, keeping the owner's other changes and pins", () => {
  const revision = lineup("EAXCD", "E");
  // The owner added Z by hand since; using X leaves Z and B where they are.
  const current = lineup("ABZCDE", "C");
  expect(applyOne(revision, current, "X")).toEqual(lineup("AXBZCDE", "C"));
  // A move takes the revision's pin with it; a removal drops the album's pin.
  expect(applyOne(revision, current, "E")).toEqual(lineup("EABZCD", "CE"));
  expect(applyOne(revision, lineup("ABCDE", "B"), "B")).toEqual(lineup("ACDE"));
});

it("reaches the revision whatever order the proposed albums are used in", () => {
  let seed = 7;
  const random = () => {
    seed = (seed * 48271) % 2147483647;
    return seed / 2147483647;
  };
  const shuffled = (ids: string[]) =>
    ids
      .map((id) => [random(), id] as const)
      .sort((a, b) => a[0] - b[0])
      .map(([, id]) => id);
  for (let round = 0; round < 200; round++) {
    const start = shuffled("ABCDEFG".split("")).slice(0, 5);
    const revision: Lineup = {
      album_ids: shuffled([...start.slice(0, 3), ..."XYZ".split("").slice(0, round % 3)]),
      pinned: [],
    };
    let current: Lineup = { album_ids: start, pinned: [] };
    for (let step = 0; step < 50; step++) {
      const p = proposed(revision, current.album_ids);
      if (!anyProposed(p)) break;
      const left = [...p.added, ...p.removed, ...p.moved];
      current = applyOne(revision, current, left[Math.floor(random() * left.length)]);
    }
    expect(current.album_ids).toEqual(revision.album_ids);
  }
});
