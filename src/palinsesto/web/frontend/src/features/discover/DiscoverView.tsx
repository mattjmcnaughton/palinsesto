import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { Cover } from "../../components/Cover";
import { ApiError, fetchJson } from "../../lib/api";
import { type JobRun, artistNames, genreColor, genreName } from "../../lib/desk";
import { useStore } from "../../lib/store";
import "./discover.css";

export interface DiscoverCard {
  id: string;
  title: string;
  artists: string[];
  year: number;
  first_release: string;
  genre: string;
  minutes: number;
  image_url: string | null;
  /** The Spotify album MusicBrainz links it to, played in Spotify's own player. */
  spotify_ref: string;
  reason: string;
  source: string;
  source_url: string | null;
  state: "waiting" | "interested" | "passed";
  /** Your artists: a new album by a Library artist; New artists: the rest. */
  section: Section;
}
export type Section = "your_artists" | "new_artists";
const SECTIONS: { id: Section; name: string }[] = [
  { id: "your_artists", name: "Your artists" },
  { id: "new_artists", name: "New artists" },
];
/** A batch stops once this many albums wait in each section. */
const SECTION_TARGET = 6;
export interface Discover {
  waiting: DiscoverCard[];
  run: JobRun<"searched" | "found" | "dropped" | "linked" | "cost_microusd"> | null;
  /** What the owner asks Discover for; later batches follow it. */
  guidance: string;
}
type Decision = "interested" | "passed";

/** Whether the app shows dark: the header's choice, else the system's. */
const darkTheme = () =>
  document.documentElement.dataset.theme === "dark" ||
  (!document.documentElement.dataset.theme &&
    window.matchMedia("(prefers-color-scheme: dark)").matches);

/** What the owner asks Discover for, saved when the field loses focus. */
function Ask({ saved, onSave }: { saved: string; onSave: (guidance: string) => void }) {
  const id = useId();
  const [draft, setDraft] = useState(saved);
  useEffect(() => setDraft(saved), [saved]);
  const save = () => {
    const guidance = draft.split(/\s+/).filter(Boolean).join(" ");
    setDraft(guidance);
    if (guidance !== saved) onSave(guidance);
  };
  return (
    <form
      className="brief disc-ask"
      onSubmit={(e) => {
        e.preventDefault();
        e.currentTarget.querySelector("input")?.blur();
      }}
    >
      <label htmlFor={id}>Looking for</label>
      <input
        id={id}
        value={draft}
        maxLength={300}
        enterKeyHint="done"
        autoComplete="off"
        placeholder="Such as Japanese jazz from the 70s"
        onChange={(e) => setDraft(e.target.value)}
        onBlur={save}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.stopPropagation();
            const input = e.currentTarget;
            setDraft(saved);
            requestAnimationFrame(() => input.blur());
          }
        }}
      />
    </form>
  );
}

/** Albums marked Interested, waiting for the next lineup. */
function UpNext() {
  const { desk, act, busy } = useStore();
  const queued = (desk.up_next ?? []).map((id) => desk.albums[id]).filter(Boolean);
  if (!queued.length) return null;
  return (
    <section className="disc-next" aria-labelledby="disc-next-h">
      <h3 id="disc-next-h">
        Up next <span className="dim">{queued.length}</span>
      </h3>
      <ul>
        {queued.map((a) => (
          <li key={a.id}>
            <Cover album={a} className="thumb" />
            <span className="credit">
              <strong>{a.title}</strong>
              <span className="dim">{artistNames(desk, a)}</span>
            </span>
            <button
              type="button"
              className="link"
              disabled={busy}
              aria-label={`Remove ${a.title} from Up next`}
              onClick={() => act("DELETE", `/discover/up-next/${a.id}`)}
            >
              Remove
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** New albums one at a time, in two sections: Interested puts it Up next, Not
 * for me passes. */
export function DiscoverView() {
  const { workspaceId, act, call, busy, say } = useStore();
  const client = useQueryClient();
  const key = ["discover", workspaceId];
  const base = `/api/workspaces/${workspaceId}`;
  const query = useQuery({
    queryKey: key,
    queryFn: () => fetchJson<Discover>(`${base}/discover`),
    refetchInterval: (q) =>
      q.state.data?.run && ["queued", "running"].includes(q.state.data.run.state) ? 3000 : false,
  });
  const [last, setLast] = useState<{ card: DiscoverCard; decision: Decision } | null>(null);
  const [chosen, setChosen] = useState<Section | null>(null);
  // Albums decided here stay hidden, so a read the batch's polling started
  // before the decision landed cannot bring one back.
  const [decided, setDecided] = useState<ReadonlySet<string>>(new Set());
  const mark = (id: string, on: boolean) =>
    setDecided((ids) => {
      const next = new Set(ids);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  // Saving Looking for leaves the buttons enabled; Find waits for it instead.
  const saving = useRef<Promise<unknown>>(Promise.resolve());
  const data = query.data;
  const all = data?.waiting.filter((c) => !decided.has(c.id)) ?? [];
  const count = (id: Section) => all.filter((c) => c.section === id).length;
  // Your artists first, until the owner picks a section or it runs out.
  const section = chosen ?? (count("your_artists") ? "your_artists" : "new_artists");
  const waiting = all.filter((c) => c.section === section);
  const card = waiting[0];
  const finding = !!data?.run && ["queued", "running"].includes(data.run.state);
  const failed = data?.run?.state === "failed";

  const decide = async (decision: Decision) => {
    if (!card || busy) return;
    // Show the next album at once; the server's answer follows.
    mark(card.id, true);
    const ok =
      decision === "interested"
        ? await act("POST", `/discover/${card.id}`, { decision })
        : !!(await call("POST", `/discover/${card.id}`, { decision }));
    if (ok) {
      setLast({ card, decision });
      client.setQueryData<Discover>(
        key,
        (d) => d && { ...d, waiting: d.waiting.filter((c) => c.id !== card.id) },
      );
    } else {
      mark(card.id, false);
      void client.invalidateQueries({ queryKey: key });
    }
  };
  const undo = async () => {
    if (!last) return;
    if (await act("POST", `/discover/${last.card.id}/undo`)) {
      // A read started before the undo would hide the album again.
      await client.cancelQueries({ queryKey: key });
      mark(last.card.id, false);
      client.setQueryData<Discover>(
        key,
        (d) =>
          d && { ...d, waiting: [last.card, ...d.waiting.filter((c) => c.id !== last.card.id)] },
      );
      setLast(null);
    }
  };
  const guide = (guidance: string) => {
    saving.current = fetchJson<Discover>(`${base}/discover/guidance`, {
      method: "PUT",
      body: JSON.stringify({ guidance }),
    }).then(
      (saved) => client.setQueryData<Discover>(key, (d) => d && { ...d, guidance: saved.guidance }),
      (error) => say(error instanceof ApiError ? error.message : "Something went wrong.", true),
    );
  };
  const find = async () => {
    await saving.current;
    const found = await call<Discover>("POST", "/discover");
    if (found) client.setQueryData(key, found);
  };

  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).matches("input, textarea, select")) return;
      if (e.key === "ArrowRight") void decide("interested");
      else if (e.key === "ArrowLeft") void decide("passed");
    };
    document.addEventListener("keydown", on);
    return () => document.removeEventListener("keydown", on);
  });

  if (!data) {
    return (
      <main className="discover">
        <p className="dim">{query.isError ? "Discover didn't load. Try again." : ""}</p>
      </main>
    );
  }
  return (
    <main className="discover">
      <Ask saved={data.guidance} onSave={guide} />
      <div className="disc-sections" role="tablist" aria-label="Sections">
        {SECTIONS.map((x) => (
          <button
            key={x.id}
            type="button"
            role="tab"
            aria-selected={section === x.id}
            onClick={() => setChosen(x.id)}
          >
            {x.name} <span className="dim">{count(x.id)}</span>
          </button>
        ))}
      </div>
      {card ? (
        <article
          className="disc-card"
          key={card.id}
          aria-label={`${card.artists[0]}, ${card.title}`}
        >
          <Cover album={{ id: card.id, image_url: card.image_url }} className="disc-cover" />
          <h2>
            <span className="disc-artist">{card.artists.join(", ")}</span>
            <span className="disc-title">{card.title}</span>
          </h2>
          <p className="disc-meta dim">
            {card.year}
            <span className="disc-dot" style={{ background: genreColor(card.genre) }} />
            {genreName(card.genre)}
            <span>{card.minutes} min</span>
          </p>
          <p className="disc-reason">{card.reason}</p>
          <p className="disc-source dim">
            {card.source_url ? (
              <a href={card.source_url} target="_blank" rel="noreferrer noopener">
                {card.source}
              </a>
            ) : (
              card.source
            )}
          </p>
          <iframe
            className="disc-clip"
            title={`${card.title} on Spotify`}
            src={`https://open.spotify.com/embed/album/${card.spotify_ref.split(":")[2]}${darkTheme() ? "?theme=0" : ""}`}
            height="80"
            loading="lazy"
            allow="autoplay; clipboard-write; encrypted-media; fullscreen; picture-in-picture"
          />
          <div className="disc-keys">
            <button type="button" className="btn" disabled={busy} onClick={() => decide("passed")}>
              Not for me
            </button>
            <button
              type="button"
              className="btn primary"
              disabled={busy}
              onClick={() => decide("interested")}
            >
              Interested
            </button>
          </div>
        </article>
      ) : (
        <section className="disc-empty">
          {finding ? (
            <>
              <div className="progress">
                <span style={{ width: `${Math.min(90, 10 + (data.run?.steps ?? 0) * 7)}%` }} />
              </div>
              <p className="dim">Finding albums…</p>
            </>
          ) : (
            <>
              <p>{failed ? "Finding albums failed. Try again." : "Nothing waiting."}</p>
              <button type="button" className="btn primary" disabled={busy} onClick={find}>
                Find new albums
              </button>
            </>
          )}
        </section>
      )}
      <div className="disc-after">
        {last ? (
          <button type="button" className="link" onClick={undo} disabled={busy}>
            Undo {last.decision === "interested" ? "Interested" : "Not for me"}
          </button>
        ) : (
          <span />
        )}
        {card &&
          waiting.length < SECTION_TARGET &&
          (finding ? (
            <span className="dim">Finding more…</span>
          ) : (
            <button type="button" className="link" disabled={busy} onClick={find}>
              Find more
            </button>
          ))}
      </div>
      <UpNext />
    </main>
  );
}
