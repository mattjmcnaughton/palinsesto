import { type ReactNode, useEffect, useState } from "react";
import type { JobRun, SyncRun, TagRun } from "../../lib/desk";

/** One row of a job's step list: its name, whether it is done, and how far. */
interface Stage {
  name: string;
  state: "done" | "now" | "next";
  detail: string;
  /** 0 to 1 when the step knows its total; absent while it does not. */
  part?: number;
}

/** A count with why it was left out, shown only when it is not zero. */
interface Tally {
  label: string;
  value: number;
  tone?: "ok" | "warn";
}

const ago = (iso: string, now: number) => {
  const s = Math.max(0, Math.round((now - Date.parse(iso)) / 1000));
  if (s < 60) return `${s} s ago`;
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  return new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
};

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

const SYNC_ORDER = ["saved", "playlists", "tracks", "albums"] as const;

/** The library sync's four steps, from the run's phase and counts. */
export function syncStages(run: SyncRun): Stage[] {
  const c = run.counts;
  const finished = run.state === "succeeded" || run.phase === "done";
  const at = finished ? SYNC_ORDER.length : Math.max(0, SYNC_ORDER.indexOf(run.phase as never));
  const state = (i: number): Stage["state"] => (i < at ? "done" : i === at ? "now" : "next");
  const changed = (c.playlists ?? 0) - (c.playlists_unchanged ?? 0);
  const of = (n: number | undefined, total: number | undefined) =>
    total ? Math.min(1, (n ?? 0) / total) : undefined;
  return [
    {
      name: "Saved albums",
      state: state(0),
      detail: c.since_last_sync
        ? `${plural(c.saved_albums ?? 0, "new album")} since the last sync`
        : c.saved_total !== undefined
          ? `${c.saved_albums ?? 0} of ${c.saved_total} read`
          : `${c.saved_albums ?? 0} read`,
      part: of(c.saved_albums, c.saved_total),
    },
    {
      name: "Your playlists",
      state: state(1),
      detail: c.playlists_unchanged
        ? `${plural(c.playlists ?? 0, "playlist")} of yours, ${c.playlists_unchanged} unchanged`
        : `${plural(c.playlists ?? 0, "playlist")} of yours found`,
    },
    {
      name: "Tracks on them",
      state: state(2),
      detail: `${c.playlists_read ?? 0} of ${changed} changed playlists read`,
      part: at >= 2 ? of(c.playlists_read, changed) : undefined,
    },
    {
      name: "Playlist albums",
      state: state(3),
      detail:
        c.pending_albums !== undefined
          ? `${c.playlist_albums ?? 0} of ${c.pending_albums} fetched`
          : "Albums with 2 or more tracks on your playlists",
      part: of(c.playlist_albums, c.pending_albums),
    },
  ];
}

export function syncTallies(run: SyncRun): Tally[] {
  const c = run.counts;
  return [
    { label: "Imported", value: c.imported ?? 0, tone: "ok" as const },
    { label: "Already in your Library", value: c.already_in_library ?? 0 },
    { label: "Left for the next sync", value: c.carried_over ?? 0 },
    { label: "Playlists unchanged", value: c.playlists_unchanged ?? 0 },
    { label: "Only 1 track on your playlists", value: c.one_track ?? 0 },
    { label: "Someone else's playlist", value: c.not_your_playlists ?? 0 },
    { label: "Palinsesto's own playlist", value: c.palinsesto_playlists ?? 0 },
    { label: "Local files and episodes", value: c.local_or_episode ?? 0 },
  ].filter((t, i) => i === 0 || t.value > 0);
}

export function tagTallies(run: TagRun): Tally[] {
  const { checked = 0, matched = 0, sorted = 0 } = run.counts;
  return [
    { label: "Given a genre", value: sorted, tone: "ok" as const },
    { label: "Checked", value: checked },
    { label: "Not found on MusicBrainz", value: checked - matched },
    { label: "Found, but no genre voted", value: matched - sorted },
  ].filter((t, i) => i < 2 || t.value > 0);
}

const STATE_WORDS: Record<JobRun["state"], string> = {
  queued: "Waiting to start",
  running: "Running",
  succeeded: "Finished",
  failed: "Stopped",
  cancelled: "Stopped by you",
};

/**
 * A background job as it runs: its state lamp, each step with a bar, what was
 * imported or left out and why, and the error that stopped it, if any.
 */
export function JobActivity({
  title,
  run,
  stages,
  tallies,
  problem,
}: {
  title: string;
  run: JobRun;
  stages?: Stage[];
  tallies: Tally[];
  /** Why the run stopped, in words the owner can act on. */
  problem?: ReactNode;
}) {
  const live = run.state === "queued" || run.state === "running";
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!live) return;
    const tick = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(tick);
  }, [live]);
  const lamp =
    run.state === "failed" ? "air" : live ? "amber" : run.state === "succeeded" ? "on" : "";
  const when = run.finished_at ?? run.updated_at ?? run.created_at;
  const resting =
    live && run.not_before && Date.parse(run.not_before) > now ? run.not_before : null;

  return (
    <section className={`job ${live ? "live" : ""}`} aria-label={title}>
      <div className="job-h">
        <span className={`lamp ${lamp}`} />
        <b>{title}</b>
        <span className="job-state">
          {resting
            ? `Waiting for Spotify until ${new Date(resting).toDateString() === new Date(now).toDateString() ? "" : "tomorrow "}${new Date(resting).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`
            : STATE_WORDS[run.state]}
        </span>
        <span className="job-when dim">
          {live ? "Updated " : ""}
          {ago(when, now)}
        </span>
      </div>
      {stages && (
        <ol className="job-steps">
          {stages.map((s) => (
            <li key={s.name} className={s.state}>
              <span className="job-mark" aria-hidden="true">
                {s.state === "done" ? "✓" : s.state === "now" && live ? "●" : "○"}
              </span>
              <span className="job-name">{s.name}</span>
              <span className="job-detail dim">{s.state === "next" ? "Not yet" : s.detail}</span>
              {/* Decorative: the detail beside it says how far the step has got. */}
              {s.state === "now" && live && (
                <span
                  className={`job-bar ${s.part === undefined ? "busy" : ""}`}
                  aria-hidden="true"
                >
                  <span style={{ width: `${Math.round((s.part ?? 0) * 100)}%` }} />
                </span>
              )}
            </li>
          ))}
        </ol>
      )}
      <dl className="job-tally" aria-live="polite">
        {tallies.map((t) => (
          <div key={t.label} className={t.tone ?? ""}>
            <dt>{t.label}</dt>
            <dd className="mono">{t.value}</dd>
          </div>
        ))}
      </dl>
      {problem && (
        <p className="job-problem" role="alert">
          {problem}
        </p>
      )}
    </section>
  );
}
