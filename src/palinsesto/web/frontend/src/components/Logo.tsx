/** Palinsesto's mark: a shelf of records in air order, one lifted out of its slot to play.
 *  Spine widths stand for album lengths; the colours are the genre tokens, so it follows the theme.
 *  public/favicon.svg and public/icon.svg draw the same shelf in the dark palette. */
export function Logo() {
  return (
    <svg viewBox="4 3.2 55 55" aria-hidden="true">
      <rect x="6" y="18" width="7" height="40" rx=".5" fill="var(--g-jazz)" />
      <rect x="15.5" y="18" width="5" height="40" rx=".5" fill="var(--g-rnb)" />
      <rect
        x="26"
        y="4"
        width="10"
        height="40"
        rx=".5"
        fill="var(--g-electronic)"
        transform="rotate(10 31 24)"
      />
      <rect x="40.5" y="18" width="6" height="40" rx=".5" fill="var(--g-ambient)" />
      <rect x="49" y="18" width="8" height="40" rx=".5" fill="var(--g-rock)" />
    </svg>
  );
}
