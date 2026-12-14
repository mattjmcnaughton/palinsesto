import { type TagRun, tagging } from "../../lib/desk";
import { useStore } from "../../lib/store";
import { JobActivity, tagTallies } from "./JobActivity";

const SOURCES: [name: string, what: string, how: string][] = [
  [
    "OpenRouter",
    "The Producer's model, web search and page fetch (Exa)",
    "Your own key, set up by the operator",
  ],
  ["MusicBrainz", "Album and artist IDs and genres", "No key, one request a second"],
  ["ListenBrainz", "Similar artists, from listening sessions", "No key"],
  ["Wikidata", "Awards and nominations, such as Grammys", "No key"],
  ["Discogs", "Styles and pressings. Needs its own token", "Not in this version"],
];

/** What the latest genre tagging did, or how far it has got. */
export function tagSummary(run: TagRun | null): string | null {
  if (!run) return null;
  const { checked = 0, matched = 0, sorted = 0 } = run.counts;
  const found = `${matched} of ${checked} found on MusicBrainz, ${sorted} given a genre`;
  switch (run.state) {
    case "queued":
    case "running":
      return checked ? `${found} so far.` : "Starting.";
    case "succeeded":
      return checked ? `${found}.` : "No Unsorted albums to tag.";
    case "cancelled":
      return "Stopped. Albums it sorted keep their genre.";
    case "failed":
      if (run.error_code === "musicbrainz_busy")
        return "MusicBrainz stayed busy. Tag again later; albums already sorted stay.";
      if (run.error_code === "interrupted")
        return "Interrupted by a restart. Tag again; albums already sorted stay.";
      return "Stopped by an error. Tag again later; albums already sorted stay.";
  }
}

export function Sources() {
  const { desk, act, busy } = useStore();
  const active = tagging(desk);
  const unsorted = Object.values(desk.albums).filter((a) => a.genre === "unsorted").length;

  return (
    <div className="sources">
      <p className="dim">
        The Producer reads these beside Spotify. Nobody enters a key here: open databases need none,
        and the operator sets up your OpenRouter key. What they return is treated as data, never as
        instructions.
      </p>
      <table className="src-table">
        <tbody>
          {SOURCES.map(([name, what, how]) => (
            <tr key={name}>
              <td>
                <span className={`lamp ${name === "Discogs" ? "" : "on"}`} /> {name}
              </td>
              <td>{what}</td>
              <td className="dim">{how}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <h3 className="sub-h">Tag genres from MusicBrainz</h3>
      <p className="dim">
        Finds each Unsorted album on MusicBrainz and gives it the genre its listeners voted for,
        such as reggae or afrobeat. Albums you already sorted are never changed. It runs in the
        background at one request a second, so a large Library takes a while.
      </p>
      <dl className="kv">
        <dt>Unsorted</dt>
        <dd>
          {unsorted} {unsorted === 1 ? "album" : "albums"}
        </dd>
      </dl>
      {desk.tagging && (
        <JobActivity
          title="Genre tagging"
          run={desk.tagging}
          tallies={tagTallies(desk.tagging)}
          problem={
            desk.tagging.state === "failed" || desk.tagging.state === "cancelled"
              ? tagSummary(desk.tagging)
              : null
          }
        />
      )}
      <div className="row-btns">
        <button
          type="button"
          className="btn primary"
          disabled={busy || active || !unsorted}
          onClick={() =>
            act(
              "POST",
              "/sources/tags",
              undefined,
              "Tagging started. Genres appear in your Library as it runs.",
            )
          }
        >
          {active ? "Tagging" : "Tag genres"}
        </button>
        {active && (
          <button
            type="button"
            className="btn"
            disabled={busy}
            onClick={() => act("DELETE", "/sources/tags", undefined, "Tagging stopped.")}
          >
            Stop tagging
          </button>
        )}
      </div>
    </div>
  );
}
