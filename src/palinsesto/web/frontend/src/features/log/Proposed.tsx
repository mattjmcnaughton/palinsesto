import { useQueryClient } from "@tanstack/react-query";
import { type TrailRun, following } from "../../lib/desk";
import type { Proposal } from "../../lib/producer";
import { deskKey, useStore } from "../../lib/store";

/** Where a drafted Pick came from, shown before its reason. */
const SOURCE: Record<string, string> = {
  label: "Label trail",
  player: "Personnel trail",
  similar: "Similar artists trail",
  year: "Year trail",
  producer: "Producer",
  mcp: "Outside agent",
  api: "Outside agent",
};

export const sourceOf = (p: Proposal) => SOURCE[p.trail ?? p.interface] ?? "Proposed";

/** What the latest Trails run did, or how far it has got. */
export function trailSummary(run: TrailRun | null): string | null {
  if (!run) return null;
  const { followed = 0, drafted = 0 } = run.counts;
  const did = `${drafted} ${drafted === 1 ? "proposal" : "proposals"} drafted from ${followed} Heavy ${
    followed === 1 ? "album" : "albums"
  }`;
  switch (run.state) {
    case "queued":
    case "running":
      return followed ? `Following trails: ${did} so far.` : "Following trails.";
    case "succeeded":
      return followed ? `${did}.` : "No new trails. Mark albums Heavy in the aircheck first.";
    case "cancelled":
      return "Stopped. Picks already drafted stay.";
    case "failed":
      if (run.error_code?.endsWith("_busy"))
        return "MusicBrainz stayed busy. Follow again later; drafted Picks stay.";
      return "Stopped by an error. Follow again later; drafted Picks stay.";
  }
}

/** The Picks lane's drafted Picks: apply or dismiss each, and follow new trails. */
export function Proposed() {
  const { desk, act, call, busy, say, workspaceId } = useStore();
  const client = useQueryClient();
  const running = following(desk);
  const summary = trailSummary(desk.trails);

  const dismiss = async (p: Proposal) => {
    if (await call("POST", `/producer/proposals/${p.id}/dismiss`)) {
      say(`Dismissed ${p.title}.`);
      await client.invalidateQueries({ queryKey: deskKey(workspaceId) });
    }
  };

  return (
    <div className="proposed">
      {desk.proposals.length > 0 && (
        <p className="proposed-h">
          Proposed <span>{desk.proposals.length}</span>
        </p>
      )}
      {desk.proposals.map((p) => (
        <article key={p.id} className="prop">
          {(p.image_url ?? p.albums?.[0]?.image_url) ? (
            <img
              className="thumb prop-art"
              src={p.image_url ?? p.albums?.[0]?.image_url ?? ""}
              alt=""
              loading="lazy"
            />
          ) : (
            <span className="thumb prop-art blank" aria-hidden="true" />
          )}
          <div className="prop-body">
            {p.albums ? (
              <>
                <p className="t">
                  <span className="feat-tag">Feature</span> {p.title}
                </p>
                <ol className="prop-albums">
                  {p.albums.map((a) => (
                    <li key={a.album_id ?? a.spotify_ref}>
                      {a.artists.join(", ")}
                      <em>{a.title}</em>
                      {a.year ? <span className="y">{a.year}</span> : null}
                    </li>
                  ))}
                </ol>
              </>
            ) : (
              <p className="t">
                {p.artists.join(", ")}
                <em>{p.title}</em>
                {p.year ? <span className="y">{p.year}</span> : null}
              </p>
            )}
            <p className="why">
              <span className="prop-src">{sourceOf(p)}.</span> {p.reason}
            </p>
            <div className="detail-acts">
              <button
                type="button"
                className="btn primary sm"
                disabled={busy}
                onClick={() =>
                  act(
                    "POST",
                    `/producer/proposals/${p.id}/apply`,
                    undefined,
                    p.albums ? `${p.title} is on the log.` : `${p.title} is a Pick.`,
                  )
                }
              >
                {p.albums ? "Put on the log" : "Apply"}
              </button>
              <button
                type="button"
                className="btn sm"
                disabled={busy}
                onClick={() => void dismiss(p)}
              >
                Dismiss
              </button>
            </div>
          </div>
        </article>
      ))}
      <div className="trails-bar">
        {running ? (
          <button
            type="button"
            className="btn sm"
            disabled={busy}
            onClick={() => act("DELETE", "/trails")}
          >
            Stop
          </button>
        ) : (
          <button
            type="button"
            className="btn sm"
            disabled={busy}
            onClick={() => act("POST", "/trails", {}, "Following trails from Heavy rotation.")}
          >
            Follow trails from Heavy rotation
          </button>
        )}
        <span className="hint">
          {summary ??
            "Label Features, and Picks by personnel, similar artists and year, from albums you marked Heavy. No model, no cost."}
        </span>
      </div>
    </div>
  );
}
