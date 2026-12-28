// Find an album the Library lacks by title and artist, add it and mark it Must include or
// Keep all week. Opened from the Library list.
import { X } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Cover } from "../../components/Cover";
import type { Again } from "../../lib/desk";
import { useStore } from "../../lib/store";
import { AgainKeys } from "../history/Rating";
import "./find.css";

/** An album Find found, not yet in the Library unless `album_id` is set. */
export interface FoundAlbum {
  musicbrainz_id: string | null;
  spotify_ref: string | null;
  title: string;
  artists: string[];
  year: number | null;
  image_url: string | null;
  album_id: string | null;
}

const ADD: { again: Again | null; label: string; done: (t: string) => string }[] = [
  { again: "must", label: "Must include", done: (t) => `${t} goes in the next lineup.` },
  { again: "week", label: "Keep all week", done: (t) => `${t} goes in every lineup this week.` },
  { again: null, label: "Add to Library", done: (t) => `Added ${t} to your Library.` },
];

export function FindAlbum({ title: initial, onClose }: { title: string; onClose: () => void }) {
  const { desk, call, act, busy } = useStore();
  const [title, setTitle] = useState(initial);
  const [artist, setArtist] = useState("");
  const [finding, setFinding] = useState(false);
  const [result, setResult] = useState<FoundAlbum | null | undefined>(undefined);
  const [adding, setAdding] = useState(false);

  const find = async (e: FormEvent) => {
    e.preventDefault();
    setFinding(true);
    const found = await call<{ album: FoundAlbum | null }>("POST", "/albums/find", {
      title: title.trim(),
      artist: artist.trim() || null,
    });
    setFinding(false);
    if (found) setResult(found.album);
  };

  // Once added, the album is the Library's, found by its link.
  const ref = result && (result.musicbrainz_id ?? result.spotify_ref);
  const held =
    result &&
    (result.album_id && desk.albums[result.album_id]
      ? result.album_id
      : Object.values(desk.albums).find((a) => a.links.some((l) => l.ref === ref))?.id);

  return (
    <section className="find" aria-label="Find an album">
      <form className="find-form" onSubmit={find}>
        <input
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="Title"
          aria-label="Title"
          required
          maxLength={300}
        />
        <input
          value={artist}
          onChange={(e) => setArtist(e.target.value)}
          placeholder="Artist"
          aria-label="Artist"
          maxLength={300}
        />
        <button type="submit" className="btn primary" disabled={finding || !title.trim()}>
          {finding ? "Finding…" : "Find"}
        </button>
        <button type="button" className="find-close" aria-label="Close" onClick={onClose}>
          <X size={18} aria-hidden="true" />
        </button>
      </form>
      {result === null && <p className="find-none">No album found. Check the title and artist.</p>}
      {result && (
        <div className="find-hit">
          <Cover album={{ id: ref ?? result.title, image_url: result.image_url }} className="art" />
          <div className="find-t">
            {held ? (
              <a href={`#/library/${held}`}>
                <b>{result.title}</b>
              </a>
            ) : (
              <b>{result.title}</b>
            )}
            <span>
              {result.artists.join(", ")}
              {result.year ? `, ${result.year}` : ""}
            </span>
          </div>
          {held ? (
            <AgainKeys albumId={held} />
          ) : (
            <div className="find-add">
              {ADD.map((k) => (
                <button
                  type="button"
                  key={k.label}
                  className="btn"
                  disabled={adding || busy}
                  onClick={async () => {
                    setAdding(true);
                    await act(
                      "POST",
                      "/albums",
                      {
                        musicbrainz_id: result.musicbrainz_id,
                        spotify_ref: result.musicbrainz_id ? null : result.spotify_ref,
                        again: k.again,
                      },
                      k.done(result.title),
                    );
                    setAdding(false);
                  }}
                >
                  {k.label}
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
