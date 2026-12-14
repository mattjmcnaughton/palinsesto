/**
 * Playlist name templates, as the server applies them on Send
 * (palinsesto/domains/playlist_names.py). A token counts only where its whole
 * word is made of tokens, so "YYYYMMDD" is a date and "Mix" stays text.
 */
/** The stored templates: `session`, plus `weekly` and `daily` from before
 *  spin sessions, which library sync still skips. */
export type PlaylistNames = Partial<Record<"session" | "weekly" | "daily", string>>;
export const DEFAULT_NAME = "Palinsesto, dddd DD MMM YYYY";
/** The template Send uses; one saved for daily mixes carries over. */
export const sessionTemplate = (stored: PlaylistNames) =>
  stored.session || stored.daily || DEFAULT_NAME;

const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];
const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const pad = (n: number) => String(n).padStart(2, "0");

/** ISO week number: the week holding the Thursday of `day`'s week. */
function isoWeek(day: Date): number {
  const thursday = new Date(day);
  thursday.setUTCDate(day.getUTCDate() + 3 - ((day.getUTCDay() + 6) % 7));
  const jan1 = Date.UTC(thursday.getUTCFullYear(), 0, 1);
  return Math.floor((thursday.getTime() - jan1) / 86_400_000 / 7) + 1;
}

/** Longest first, so a word is cut into the longest tokens that fit. */
export const TOKENS: { token: string; label: string; value: (d: Date) => string }[] = [
  { token: "YYYY", label: "Year", value: (d) => String(d.getUTCFullYear()) },
  { token: "MMMM", label: "Month name", value: (d) => MONTHS[d.getUTCMonth()] },
  { token: "dddd", label: "Weekday", value: (d) => WEEKDAYS[(d.getUTCDay() + 6) % 7] },
  { token: "MMM", label: "Short month", value: (d) => MONTHS[d.getUTCMonth()].slice(0, 3) },
  {
    token: "ddd",
    label: "Short weekday",
    value: (d) => WEEKDAYS[(d.getUTCDay() + 6) % 7].slice(0, 3),
  },
  { token: "YY", label: "Short year", value: (d) => pad(d.getUTCFullYear() % 100) },
  { token: "MM", label: "Month", value: (d) => pad(d.getUTCMonth() + 1) },
  { token: "DD", label: "Day", value: (d) => pad(d.getUTCDate()) },
  { token: "WW", label: "Week", value: (d) => pad(isoWeek(d)) },
  { token: "M", label: "Month, no zero", value: (d) => String(d.getUTCMonth() + 1) },
  { token: "D", label: "Day, no zero", value: (d) => String(d.getUTCDate()) },
  { token: "W", label: "Week, no zero", value: (d) => String(isoWeek(d)) },
];

function tokensOf(word: string): string[] | null {
  const found: string[] = [];
  let rest = word;
  while (rest) {
    const t = TOKENS.find((x) => rest.startsWith(x.token));
    if (!t) return null;
    found.push(t.token);
    rest = rest.slice(t.token.length);
  }
  return found;
}

/** The template as text and token pieces, in order. */
export function parts(template: string): { text: string; token: boolean }[] {
  const pieces: { text: string; token: boolean }[] = [];
  let at = 0;
  for (const match of template.matchAll(/[A-Za-z]+/g)) {
    const tokens = tokensOf(match[0]);
    if (!tokens) continue;
    pieces.push({ text: template.slice(at, match.index), token: false });
    for (const t of tokens) pieces.push({ text: t, token: true });
    at = match.index + match[0].length;
  }
  pieces.push({ text: template.slice(at), token: false });
  return pieces.filter((p) => p.text);
}

export const hasToken = (template: string) => parts(template).some((p) => p.token);

/** The name a template gives for a date ("2026-12-14"). */
export function playlistName(template: string, isoDate: string): string {
  const day = new Date(`${isoDate}T00:00:00Z`);
  return parts(template)
    .map((p) => (p.token ? (TOKENS.find((t) => t.token === p.text)?.value(day) ?? "") : p.text))
    .join("");
}
