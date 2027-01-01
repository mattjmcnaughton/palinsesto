/** A Refine revision against the lineup: which albums it still proposes to
 *  add, take out or move, and using one of them at a time. Pure. */
import type { RefineChange } from "../../lib/desk";

/** A lineup with its pins, as the server keeps it. */
export interface Lineup {
  album_ids: string[];
  pinned: string[];
}
export const sameLineup = (a: Lineup, b?: Partial<Lineup>) =>
  a.album_ids.join() === b?.album_ids?.join() &&
  [...a.pinned].sort().join() === [...(b.pinned ?? [])].sort().join();

/** An answered Maestro turn's revised lineup. */
export interface Revision extends Lineup {
  id: string;
  base?: Lineup;
  changes?: RefineChange[];
  seconds?: number;
}

interface Turn {
  id: string;
  role: string;
  state: string;
  album_ids?: string[];
  pinned?: string[];
  base?: Lineup;
  changes?: RefineChange[];
  seconds?: number;
}

/** The answered revisions, oldest first. */
export const revisions = (turns: Turn[]): Revision[] =>
  turns.flatMap((t) =>
    t.role === "producer" && t.state === "done" && t.album_ids
      ? [{ ...t, album_ids: t.album_ids, pinned: t.pinned ?? [] }]
      : [],
  );

/** The latest revision that grew from this lineup: each answered turn works
 *  on the one before it while that is unused, so follow them back to it, pins
 *  included. The server picks the same one for the next turn. */
export function latestRevision(turns: Turn[], lineup: Lineup) {
  const done = revisions(turns);
  for (let i = done.length - 1; i >= 0; i--) {
    if (sameLineup(lineup, done[i].base)) return done[done.length - 1];
    if (!i || !sameLineup(done[i - 1], done[i].base)) return undefined;
  }
  return undefined;
}

/** Where `id` goes in `ids`: just after the nearest album before it in
 *  `order` that `ids` has, or first. */
function slot(ids: string[], order: string[], id: string) {
  for (let i = order.indexOf(id) - 1; i >= 0; i--) {
    const at = ids.indexOf(order[i]);
    if (at >= 0) return at + 1;
  }
  return 0;
}

/** The albums in both whose order differs: those outside the longest run of
 *  `ids` already in `order`'s order, so one album moved is one album. */
function movedIn(order: string[], ids: string[]) {
  const common = ids.filter((id) => order.includes(id));
  const at = common.map((id) => order.indexOf(id));
  const best = at.map(() => 1);
  const from = at.map(() => -1);
  for (let i = 0; i < at.length; i++)
    for (let j = 0; j < i; j++)
      if (at[j] < at[i] && best[j] + 1 > best[i]) {
        best[i] = best[j] + 1;
        from[i] = j;
      }
  const kept = new Set<string>();
  for (let i = best.indexOf(Math.max(0, ...best)); i >= 0; i = from[i]) kept.add(common[i]);
  return new Set(common.filter((id) => !kept.has(id)));
}

/** What the revision still proposes for the lineup `ids`. */
export interface Proposed {
  added: string[];
  removed: Set<string>;
  moved: Set<string>;
}
export function proposed(revision: Lineup, ids: string[]): Proposed {
  const order = revision.album_ids;
  return {
    added: order.filter((id) => !ids.includes(id)),
    removed: new Set(ids.filter((id) => !order.includes(id))),
    moved: movedIn(order, ids),
  };
}
export const anyProposed = (p: Proposed) => p.added.length + p.removed.size + p.moved.size > 0;

/** `ids` with each proposed addition in the place the revision gives it. */
export function withAdded(revision: Lineup, ids: string[], added: string[]) {
  const rows = ids.map((id) => ({ id, added: false }));
  // Insert from the back, so the earlier places stay put.
  const places = added.map((id) => [slot(ids, revision.album_ids, id), id] as const);
  for (const [at, id] of [...places].reverse()) rows.splice(at, 0, { id, added: true });
  return rows;
}

/** `current` with one album as the revision has it: added or moved to its
 *  place there, or taken out. A pin it had, or the revision gives it, stays. */
export function applyOne(revision: Lineup, current: Lineup, id: string): Lineup {
  const ids = current.album_ids.filter((i) => i !== id);
  const pinned = current.pinned.filter((i) => i !== id);
  if (revision.album_ids.includes(id)) {
    ids.splice(slot(ids, revision.album_ids, id), 0, id);
    if (revision.pinned.includes(id) || current.pinned.includes(id)) pinned.push(id);
  }
  return { album_ids: ids, pinned };
}
