import type { KeyboardEvent } from "react";

/**
 * Enter in an agent's message box. Every app with a chat box shares this contract:
 *
 * - Enter sends, with or without Cmd, Ctrl or Alt. Shift+Enter falls through to the
 *   textarea, which starts a new line at the caret.
 * - Enter that confirms an input-method candidate never sends. Mid-composition the text
 *   is still in the IME, so sending would post what came before it. Safari reports that
 *   Enter only as keyCode 229.
 * - On a touch screen, return starts a new line and the Send button sends: a phone
 *   keyboard has no Shift+Enter, so return is the only way to break a line.
 *
 * Pair it with a box that grows with its text up to a max height and a Send button that
 * is always shown on touch screens.
 */
export function sendOnEnter(event: KeyboardEvent<HTMLTextAreaElement>, send: () => void): void {
  if (event.key !== "Enter" || event.shiftKey) return;
  if (event.nativeEvent.isComposing || event.keyCode === 229) return;
  if (window.matchMedia?.("(pointer: coarse)").matches) return;
  event.preventDefault();
  send();
}
