import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { fetchJson } from "../../lib/api";
import { useStore } from "../../lib/store";

export type ScheduleKind = "daily_mix" | "discover" | "library_sync" | "genre_tagging";
export interface Schedule {
  kind: ScheduleKind;
  enabled: boolean;
  /** Monday 0 to Sunday 6. */
  days: number[];
  /** HH:MM in the Workspace's time zone. */
  time: string;
  next_run: string | null;
  /** New session only: when that day's session is finalized and sent, or null. */
  send_time: string | null;
  next_send: string | null;
  last: {
    on: string;
    outcome: "queued" | "started" | "generated" | "sent" | "kept" | "skipped" | "failed";
    error: string | null;
    detail: { albums?: number; minutes?: number };
  } | null;
}
export interface Schedules {
  time_zone: string;
  schedules: Schedule[];
}

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const TITLES: Record<ScheduleKind, string> = {
  daily_mix: "New session",
  discover: "Discover",
  library_sync: "Library sync",
  genre_tagging: "Genre tagging",
};
const ERRORS: Record<string, string> = {
  spotify_not_set_up: "Spotify isn't set up.",
  spotify_reconnect_required: "Spotify needs Connect again.",
  no_albums: "No fresh albums left.",
};
const problem = (code: string) =>
  ERRORS[code] ??
  (code.startsWith("spotify_")
    ? "Spotify refused. Check Services above."
    : "It stopped on an error.");

function lastLine(s: Schedule): string | null {
  const last = s.last;
  if (!last) return null;
  const on = new Date(`${last.on}T12:00:00`).toLocaleDateString("en-US", {
    weekday: "short",
    day: "numeric",
    month: "short",
  });
  switch (last.outcome) {
    case "sent": {
      const { albums = 0, minutes = 0 } = last.detail;
      return `${on}: sent ${albums} albums, ${Math.floor(minutes / 60)} h ${minutes % 60} min.`;
    }
    case "generated": {
      const { albums = 0, minutes = 0 } = last.detail;
      return `${on}: generated ${albums} albums, ${Math.floor(minutes / 60)} h ${minutes % 60} min.`;
    }
    case "kept":
      return `${on}: already sent, kept as it was.`;
    case "queued":
      return `${on}: building now.`;
    case "started":
      return `${on}: started.`;
    case "skipped":
      return `${on}: skipped. ${problem(last.error ?? "")}`;
    case "failed":
      return `${on}: failed. ${problem(last.error ?? "")}`;
  }
}

const when = (iso: string, zone: string) =>
  new Date(iso).toLocaleString("en-US", {
    timeZone: zone,
    weekday: "long",
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
  });

function nextLine(s: Schedule, zone: string): string {
  if (!s.enabled || !s.next_run) return "Off.";
  const next = `Next: ${when(s.next_run, zone)}`;
  return s.next_send ? `${next}, sent ${when(s.next_send, zone)}.` : `${next}.`;
}

function Card({
  saved,
  zone,
  onSave,
  busy,
}: {
  saved: Schedule;
  zone: string;
  onSave: (s: Schedule) => Promise<void>;
  busy: boolean;
}) {
  const [draft, setDraft] = useState(saved);
  const dirty =
    draft.enabled !== saved.enabled ||
    draft.time !== saved.time ||
    draft.send_time !== saved.send_time ||
    draft.days.join() !== saved.days.join();
  const title = TITLES[saved.kind];
  const session = saved.kind === "daily_mix";
  const early = session && draft.send_time !== null && draft.send_time < draft.time;
  const toggleDay = (d: number) =>
    setDraft((now) => ({
      ...now,
      days: now.days.includes(d)
        ? now.days.filter((x) => x !== d)
        : [...now.days, d].sort((a, b) => a - b),
    }));
  const last = lastLine(saved);
  const id = `sched-${saved.kind}`;
  return (
    <section className={`sched${draft.enabled ? " on" : ""}`} aria-labelledby={id}>
      <div className="sched-head">
        <h3 id={id} className="sub-h">
          {title}
        </h3>
        <label className="switch">
          <input
            type="checkbox"
            role="switch"
            checked={draft.enabled}
            aria-checked={draft.enabled}
            aria-label={`${title} on a schedule`}
            onChange={(e) => setDraft({ ...draft, enabled: e.target.checked })}
          />
          <span aria-hidden="true" />
        </label>
      </div>
      <fieldset className="sched-when" disabled={!draft.enabled}>
        <legend className="sr-only">Days</legend>
        <div className="day-row">
          {DAYS.map((label, d) => (
            <button
              key={label}
              type="button"
              className="day"
              aria-pressed={draft.days.includes(d)}
              onClick={() => toggleDay(d)}
            >
              {label}
            </button>
          ))}
        </div>
        <label className="sched-time">
          <span>{session ? "Generate at" : "at"}</span>
          <input
            type="time"
            value={draft.time}
            required
            onChange={(e) => e.target.value && setDraft({ ...draft, time: e.target.value })}
          />
        </label>
        {session && (
          <div className="sched-time">
            <label>
              <input
                type="checkbox"
                checked={draft.send_time !== null}
                onChange={(e) =>
                  setDraft({ ...draft, send_time: e.target.checked ? draft.time : null })
                }
              />
              <span>Send at</span>
            </label>
            <input
              type="time"
              aria-label="Send at"
              value={draft.send_time ?? ""}
              disabled={draft.send_time === null}
              onChange={(e) => e.target.value && setDraft({ ...draft, send_time: e.target.value })}
            />
          </div>
        )}
      </fieldset>
      <p className="sched-status" aria-live="polite">
        {dirty ? "Not saved yet." : nextLine(saved, zone)}
        {last && !dirty && <span className="dim"> {last}</span>}
      </p>
      {dirty && (
        <div className="row-btns">
          <button
            type="button"
            className="btn primary"
            disabled={busy || early || (draft.enabled && !draft.days.length)}
            onClick={() => onSave(draft)}
          >
            Save
          </button>
          <button type="button" className="btn" onClick={() => setDraft(saved)}>
            Discard
          </button>
          {draft.enabled && !draft.days.length && <span className="hint">Pick a day.</span>}
          {early && <span className="hint">Send after it generates.</span>}
        </div>
      )}
    </section>
  );
}

/** Settings > Schedules: when new sessions, syncs and tagging run on their own. */
export function SchedulesPanel() {
  const { workspaceId, call, say, busy } = useStore();
  const client = useQueryClient();
  const key = ["schedules", workspaceId];
  const query = useQuery({
    queryKey: key,
    queryFn: () => fetchJson<Schedules>(`/api/workspaces/${workspaceId}/schedules`),
  });
  if (!query.data)
    return <p className="dim">{query.isError ? "Schedules didn't load." : "Loading."}</p>;
  const { time_zone: zone } = query.data;
  const save = async (s: Schedule) => {
    const next = await call<Schedules>("PUT", `/schedules/${s.kind}`, {
      enabled: s.enabled,
      days: s.days,
      time: s.time,
      ...(s.kind === "daily_mix" && { send_time: s.send_time }),
    });
    if (next) {
      client.setQueryData(key, next);
      say(`${TITLES[s.kind]} ${s.enabled ? "scheduled" : "turned off"}.`);
    }
  };
  return (
    <div className="scheds">
      {query.data.schedules.map((s) => (
        <Card
          key={`${s.kind}:${s.enabled}:${s.time}:${s.send_time}:${s.days.join()}:${s.last?.on}:${s.last?.outcome}`}
          saved={s}
          zone={zone}
          onSave={save}
          busy={busy}
        />
      ))}
    </div>
  );
}
