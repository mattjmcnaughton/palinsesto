import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Cover } from "../../components/Cover";
import { fetchJson } from "../../lib/api";
import { type JobRun, genreColor, genreName } from "../../lib/desk";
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
  reason: string;
  source: string;
  source_url: string | null;
  state: "waiting" | "interested" | "passed";
}
export interface Discover {
  waiting: DiscoverCard[];
  run: JobRun<"searched" | "found" | "dropped" | "linked" | "cost_microusd"> | null;
  /** What finding a batch costs on the owner's OpenRouter key, in US dollars. */
  batch_usd: number;
}
type Decision = "interested" | "passed";

const usd = (n: number) => (n < 0.01 ? "under $0.01" : `$${n.toFixed(2)}`);

/** New albums one at a time: Interested makes it a Pick, Not for me passes. */
export function DiscoverView() {
  const { workspaceId, act, call, busy } = useStore();
  const client = useQueryClient();
  const key = ["discover", workspaceId];
  const query = useQuery({
    queryKey: key,
    queryFn: () => fetchJson<Discover>(`/api/workspaces/${workspaceId}/discover`),
    refetchInterval: (q) =>
      q.state.data?.run && ["queued", "running"].includes(q.state.data.run.state) ? 3000 : false,
  });
  const [last, setLast] = useState<{ card: DiscoverCard; decision: Decision } | null>(null);
  const data = query.data;
  const card = data?.waiting[0];
  const finding = !!data?.run && ["queued", "running"].includes(data.run.state);
  const failed = data?.run?.state === "failed";

  const decide = async (decision: Decision) => {
    if (!card || busy) return;
    // Show the next album at once; the server's answer follows.
    client.setQueryData<Discover>(key, (d) => d && { ...d, waiting: d.waiting.slice(1) });
    const ok =
      decision === "interested"
        ? await act("POST", `/discover/${card.id}`, { decision })
        : !!(await call("POST", `/discover/${card.id}`, { decision }));
    if (ok) setLast({ card, decision });
    else void client.invalidateQueries({ queryKey: key });
  };
  const undo = async () => {
    if (!last) return;
    if (await act("POST", `/discover/${last.card.id}/undo`)) {
      client.setQueryData<Discover>(
        key,
        (d) =>
          d && { ...d, waiting: [last.card, ...d.waiting.filter((c) => c.id !== last.card.id)] },
      );
      setLast(null);
    }
  };
  const find = async () => {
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
      {card ? (
        <article
          className="disc-card"
          key={card.id}
          aria-label={`${card.artists[0]}, ${card.title}`}
        >
          <p className="disc-count dim">{data.waiting.length} waiting</p>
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
              <p className="dim disc-cost">About {usd(data.batch_usd)}</p>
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
          data.waiting.length < 12 &&
          (finding ? (
            <span className="dim">Finding more…</span>
          ) : (
            <button type="button" className="link" disabled={busy} onClick={find}>
              Find more, about {usd(data.batch_usd)}
            </button>
          ))}
      </div>
    </main>
  );
}
