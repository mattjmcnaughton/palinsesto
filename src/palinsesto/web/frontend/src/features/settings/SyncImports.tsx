import { useInfiniteQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { Cover } from "../../components/Cover";
import { fetchJson } from "../../lib/api";
import { type Desk, artistNames } from "../../lib/desk";

export interface SyncImport {
  cursor: number;
  album_id: string;
  source: "saved" | "playlist";
  imported_at: string;
}

const PAGE = 20;
const SOURCE_WORDS = { saved: "Saved", playlist: "Playlist" } as const;

/** The albums the latest library sync imported, newest first, loading more on scroll. */
export function SyncImports({ desk, workspaceId }: { desk: Desk; workspaceId: string }) {
  const run = desk.sync;
  const imported = run?.counts.imported ?? 0;
  const query = useInfiniteQuery({
    // A new run, or more imports in this one, starts the list again from the newest.
    queryKey: ["sync-imports", workspaceId, run?.id, imported],
    queryFn: ({ pageParam }) =>
      fetchJson<SyncImport[]>(
        `/api/workspaces/${workspaceId}/spotify/sync/imports?limit=${PAGE}${
          pageParam ? `&before=${pageParam}` : ""
        }`,
      ),
    initialPageParam: 0,
    getNextPageParam: (last) => (last.length < PAGE ? undefined : last[last.length - 1].cursor),
    enabled: imported > 0,
    placeholderData: (previous) => previous,
  });
  const end = useRef<HTMLLIElement>(null);
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = query;
  useEffect(() => {
    const node = end.current;
    if (!node || !hasNextPage) return;
    const seen = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting) && !isFetchingNextPage) fetchNextPage();
    });
    seen.observe(node);
    return () => seen.disconnect();
  }, [hasNextPage, isFetchingNextPage, fetchNextPage]);

  if (imported === 0) return null;
  const items = (query.data?.pages ?? []).flat().filter((i) => desk.albums[i.album_id]);
  return (
    <section className="sync-imports" aria-label="Imported by the last sync">
      <h4>Imported</h4>
      {query.isError && <p className="job-problem">Could not load the list. Try again.</p>}
      <ul>
        {items.map((item) => {
          const album = desk.albums[item.album_id];
          return (
            <li key={item.cursor}>
              <Cover album={album} className="small" />
              <span className="sync-import-text">
                <b>{album.title}</b>
                <span className="dim">{artistNames(desk, album)}</span>
              </span>
              <span className="sync-import-source dim">{SOURCE_WORDS[item.source]}</span>
            </li>
          );
        })}
        {hasNextPage && (
          <li ref={end} className="sync-import-more dim">
            Loading…
          </li>
        )}
      </ul>
    </section>
  );
}
