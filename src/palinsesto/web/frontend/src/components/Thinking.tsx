/** Three dots rising in turn while the Maestro's reply is on its way. Named for
 *  screen readers only; nothing shows but the dots. */
export function Thinking() {
  return (
    <span className="thinking" role="img" aria-label="Thinking">
      <i />
      <i />
      <i />
    </span>
  );
}
