import { type FormEvent, useId, useState } from "react";
import { Logo } from "../../components/Logo";
import { ApiError, fetchJson } from "../../lib/api";
import peak from "../peak.webp";
import peakSmall from "../peak-small.webp";
import "./landing.css";
import discoverDark from "./shots/discover-dark.webp";
import discoverLight from "./shots/discover-light.webp";
import historyDark from "./shots/history-dark.webp";
import historyLight from "./shots/history-light.webp";
import sessionDark from "./shots/session-dark.webp";
import sessionLight from "./shots/session-light.webp";

// The signed-out page, after Accanto's. The screenshots are Storybook's demo data.
const shots = [
  {
    title: "A day of whole albums",
    alt: "The Session screen on a phone: today's lineup and its four steps",
    light: sessionLight,
    dark: sessionDark,
  },
  {
    title: "New albums to try",
    alt: "Discover on a phone: one new album with Interested and Not for me",
    light: discoverLight,
    dark: discoverDark,
  },
  {
    title: "Stars for what you played",
    alt: "History on a phone: albums from the last session to rate",
    light: historyLight,
    dark: historyDark,
  },
];

/** Request access, as in Accanto and Koach: anyone may leave an email. The
 *  answer never says whether it was already listed. */
function RequestForm({ autoFocus }: { autoFocus?: boolean }) {
  const id = useId();
  const [state, setState] = useState<"idle" | "sending" | "sent">("idle");
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setState("sending");
    setError("");
    try {
      await fetchJson("/api/access-requests", {
        method: "POST",
        body: JSON.stringify({
          email: String(form.get("email") ?? ""),
          website: String(form.get("website") ?? ""),
        }),
      });
      setState("sent");
    } catch (failure) {
      setState("idle");
      setError(
        failure instanceof ApiError && failure.status === 422
          ? "Enter a valid email."
          : failure instanceof ApiError
            ? failure.message
            : "Could not send. Try again.",
      );
    }
  }
  if (state === "sent")
    return (
      <output className="ld-sent">
        <b>You're on the list.</b> You'll hear back when there's room.
      </output>
    );
  return (
    <form className="ld-form" onSubmit={(e) => void submit(e)}>
      <label className="sr-only" htmlFor={`${id}-email`}>
        Email
      </label>
      <input
        id={`${id}-email`}
        name="email"
        type="email"
        required
        maxLength={320}
        autoComplete="email"
        placeholder="you@example.com"
        // biome-ignore lint/a11y/noAutofocus: only after a refused sign-in, where the form is the next step.
        autoFocus={autoFocus}
      />
      {/* Hidden from people; a bot that fills it in is answered but not stored. */}
      <input name="website" className="ld-trap" tabIndex={-1} autoComplete="off" aria-hidden />
      <button type="submit" className="btn primary" disabled={state === "sending"}>
        Request access
      </button>
      {error && (
        <p className="ld-error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}

export function Landing({
  signInHref = "/api/auth/login",
  refused,
}: {
  signInHref?: string;
  /** The sign-in provider knew this person, but Palinsesto hasn't let them in. */
  refused?: boolean;
}) {
  return (
    <div className="ld">
      <header className="ld-top">
        <span className="mark">
          <Logo />
          Palinsesto
        </span>
        <a className="btn" href={signInHref}>
          Sign in
        </a>
      </header>
      <main className="ld-main">
        <section className="ld-hero">
          <img
            className="ld-art"
            alt=""
            src={peak}
            srcSet={`${peakSmall} 1536w, ${peak} 2172w`}
            sizes="(max-width: 620px) 620px, 100vw"
          />
          <div className="ld-title">
            <span className="ld-chip">{refused ? "Not on the list yet" : "Invite only"}</span>
            <h1>
              {refused
                ? "That account isn't on the list yet."
                : "Your album companion: discover more, play more."}
            </h1>
          </div>
        </section>
        <section className="ld-cta" aria-label="Request access">
          <p className="ld-sub">
            {refused
              ? "Leave your email and you'll hear back when there's room."
              : "Plan a day of whole albums, send it to Spotify, and rate what you played."}
          </p>
          <RequestForm autoFocus={refused} />
          <p className="dim">
            {refused ? "Invited with another account? " : "Already in? "}
            <a className="link" href={signInHref}>
              Sign in
            </a>
          </p>
        </section>
        <section className="ld-shots" aria-label="Palinsesto on a phone">
          {shots.map((shot) => (
            <figure key={shot.title}>
              <div className="ld-phone">
                <img className="ld-light" src={shot.light} alt={shot.alt} loading="lazy" />
                <img className="ld-dark" src={shot.dark} alt={shot.alt} loading="lazy" />
              </div>
              <figcaption>{shot.title}</figcaption>
            </figure>
          ))}
        </section>
      </main>
      <footer className="ld-end">
        <h2>Discover more, play more.</h2>
        <p className="dim">Palinsesto is invite only for now.</p>
        <RequestForm />
      </footer>
    </div>
  );
}
