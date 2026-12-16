// Tune's parts, named as the Tune dialog and a Tune card show them.

/** The sliders: key, name, and the words at 0 and at the top. */
export const SLIDERS = [
  ["discovery", "Discovery", "Familiar", "Experimental"],
  ["era", "Release date", "Older", "Newer"],
  ["variety", "Genre variety", "Focused", "Eclectic"],
  ["album_length", "Album length", "Short", "Long"],
  ["track_length", "Avg. track length", "Short", "Long"],
  ["hours", "Target length", "1 hour", "12 hours"],
] as const;

/** The limits each lineup is checked against, as the desk's `rules` names them. */
export const LIMITS = [
  ["min_hours", "Minimum length", "Hours", 1, 12],
  ["max_hours", "Maximum length", "Hours", 2, 16],
  ["min_new_releases", "New releases each session", "Albums", 0, 10],
  ["min_first_plays", "First plays each session", "Albums", 0, 10],
  ["min_favourites", "Five-star albums each session", "Albums", 0, 10],
  ["max_genre_share", "Largest genre share", "Percent", 10, 100],
  ["favourite_cooldown_weeks", "Five-star cooldown", "Weeks", 1, 52],
  ["new_release_window_days", "New release window", "Days", 7, 90],
] as const;

/** A slider's value in words: "Balanced", "Newer 40%" or "6 h". */
export function sliderWords(key: string, value: number): string {
  if (key === "hours") return `${value} h`;
  const slider = SLIDERS.find(([k]) => k === key);
  if (!slider || value === 50) return "Balanced";
  return `${value < 50 ? slider[2] : slider[3]} ${Math.abs(value - 50) * 2}%`;
}

/** Each part a Tune card can change, as agents name it (services/tools.py). */
const NAMES: Record<string, string> = {
  ...Object.fromEntries(SLIDERS.map(([k, name]) => [k, name])),
  min_hours: "Minimum length",
  max_hours: "Maximum length",
  min_new_releases: "New releases each session",
  min_first_plays: "First plays each session",
  min_five_star_albums: "Five-star albums each session",
  max_genre_share: "Largest genre share",
  no_repeat_artist: "No artist twice",
  five_star_cooldown_weeks: "Five-star cooldown",
  new_release_window_days: "New release window",
  guidance: "Guidance",
};

export const partName = (key: string) => NAMES[key] ?? key;

/** A value on a Tune card, in the dialog's words. */
export function partValue(key: string, value: unknown): string {
  if (typeof value === "boolean") return value ? "On" : "Off";
  const n = Number(value);
  if (SLIDERS.some(([k]) => k === key)) return sliderWords(key, n);
  if (key.endsWith("_hours")) return `${n} h`;
  if (key === "max_genre_share") return `${n}%`;
  if (key.endsWith("_weeks")) return `${n} ${n === 1 ? "week" : "weeks"}`;
  if (key.endsWith("_days")) return `${n} days`;
  return String(value);
}

/** The guidance lines a change adds and removes. */
export function guidanceLines(from: string, to: string) {
  const lines = (text: string) => text.split("\n").filter((l) => l.trim());
  const before = lines(from);
  const after = lines(to);
  return {
    added: after.filter((l) => !before.includes(l)),
    removed: before.filter((l) => !after.includes(l)),
  };
}
