import { type TagRun, tagging } from "../../lib/desk";
import { useStore } from "../../lib/store";
import { JobActivity, tagTallies } from "./JobActivity";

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
      <p className="dim">Gives Unsorted albums a genre. Sorted albums stay as they are.</p>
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
          onClick={() => act("POST", "/sources/tags", undefined, "Tagging started.")}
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
