import { type Album, type Desk, addDays, spotifyLink } from "../../lib/desk";

// Percentile within this crate, so a single box set can't skew every other score.
function preference(pool: Album[], setting: number, measure: (a: Album) => number) {
  if (setting === 50) return () => 0;
  const values = [...new Set(pool.map(measure))].sort((a, b) => a - b);
  const scores = new Map(
    values.map((v, i) => [v, (((setting - 50) / 50) * i) / Math.max(1, values.length - 1)]),
  );
  return (album: Album) => scores.get(measure(album)) ?? 0;
}

export function autoFill(desk: Desk, dates: string[], queue: Album[], matches: Album[]) {
  const { discovery, era, hours, variety, album_length, track_length } = desk.mix_settings;
  const used = new Set(dates.flatMap((d) => desk.daily[d]?.album_ids ?? []));
  const familiar = new Set<string>();
  for (const mix of Object.values(desk.daily)) {
    for (const id of mix.album_ids) {
      for (const artist of desk.albums[id].artist_ids) familiar.add(artist);
    }
  }
  // The latest verdict on each artist, from weeks and daily aircheck marks in air order.
  const verdicts: (readonly [string, string, string | null])[] = [
    ...desk.weeks.flatMap((w) =>
      w.entries.map((e) => [addDays(w.starts_on, 6), e.album_id, e.verdict] as const),
    ),
    ...Object.entries(desk.daily).flatMap(([day, mix]) =>
      Object.entries(mix.marks ?? {}).map(([id, m]) => [day, id, m.verdict] as const),
    ),
  ].sort((x, y) => x[0].localeCompare(y[0]));
  const excluded = new Set<string>();
  for (const [, albumId, verdict] of verdicts) {
    for (const artist of desk.albums[albumId]?.artist_ids ?? []) {
      familiar.add(artist);
      if (verdict === "pulled") excluded.add(artist);
      // Neutral says nothing about the artist, so a Pulled one stays pulled.
      else if (verdict && verdict !== "neutral") excluded.delete(artist);
    }
  }
  for (const a of queue) for (const id of a.artist_ids) excluded.add(id);
  const pool = matches.filter(
    (a) => !used.has(a.id) && !a.artist_ids.some((id) => excluded.has(id)),
  );
  const dateScore = preference(pool, era, (a) => Date.parse(a.released));
  const albumScore = preference(pool, album_length, (a) => a.seconds);
  const trackScore = preference(pool, track_length, (a) => a.seconds / a.tracks);
  const chance =
    1 -
    Math.max(
      ...[discovery, era, variety, album_length, track_length].map((v) => Math.abs(v - 50) / 50),
    );
  const ranked = pool.map((a) => {
    const random = Math.random();
    const fresh = a.artist_ids.some((id) => familiar.has(id)) ? 0 : (discovery - 50) / 50;
    return {
      a,
      random,
      score: dateScore(a) + albumScore(a) + trackScore(a) + fresh + chance * random,
    };
  });
  const genres = new Map<string, number>();
  function count(a: Album) {
    if (a.genre !== "unsorted") genres.set(a.genre, (genres.get(a.genre) ?? 0) + 1);
  }
  for (const a of queue) count(a);
  let length = queue.reduce((s, a) => s + a.seconds, 0);
  const next = queue.map((a) => a.id);
  // Up next goes first, whatever the crate's filter, by the same rules.
  let placed = false;
  for (const id of desk.up_next ?? []) {
    const a = desk.albums[id];
    if (length >= hours * 3600 || next.length >= 100) break;
    if (!a || !spotifyLink(a) || a.kicked || used.has(id) || next.includes(id)) continue;
    if (a.artist_ids.some((x) => excluded.has(x))) continue;
    count(a);
    next.push(id);
    for (const x of a.artist_ids) excluded.add(x);
    length += a.seconds;
    placed = true;
  }
  if (placed && length >= hours * 3600) return next;
  while (next.length < 100) {
    // Re-evaluate genre balance after every pick, including hand-picked openers.
    let best: (typeof ranked)[number] | undefined;
    let high = Number.NEGATIVE_INFINITY;
    for (const item of ranked) {
      const { a } = item;
      if (a.artist_ids.some((id) => excluded.has(id))) continue;
      const repeats = genres.get(a.genre) ?? 0;
      const affinity = a.genre === "unsorted" ? 0.5 : 1 / (1 + repeats);
      const score = item.score + ((variety - 50) / 50) * affinity;
      if (score > high || (score === high && best && item.random > best.random)) {
        high = score;
        best = item;
      }
    }
    if (!best) break;
    const { a } = best;
    count(a);
    next.push(a.id);
    for (const id of a.artist_ids) excluded.add(id);
    length += a.seconds;
    if (length >= hours * 3600) break;
  }
  return next;
}
