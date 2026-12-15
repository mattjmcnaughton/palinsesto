import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  type ReactNode,
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
} from "react";
import { ApiError, fetchJson } from "./api";
import { type Desk, type JobRuns, working } from "./desk";

export interface Toast {
  id: number;
  msg: string;
  error?: boolean;
}

export interface Store {
  desk: Desk;
  workspaceId: string;
  /** A write under /api/workspaces/{id}. Its response (the whole desk) replaces the cache
   *  unless a newer write's already has; overlapping writes end with a fresh read. */
  act: (method: string, path: string, body?: unknown, message?: string) => Promise<boolean>;
  /** A call that returns something other than the desk, such as a Spotify search. */
  call: <T>(method: string, path: string, body?: unknown) => Promise<T | null>;
  /** A request is in flight. */
  busy: boolean;
  toast: Toast | null;
  say: (msg: string, error?: boolean) => void;
  dismiss: () => void;
}

const StoreCtx = createContext<Store | null>(null);

export function useStore(): Store {
  const store = useContext(StoreCtx);
  if (!store) throw new Error("useStore outside DeskProvider");
  return store;
}

const pick = ({ sync, tagging, trails }: Desk): JobRuns => ({ sync, tagging, trails });

export const deskKey = (workspaceId: string) => ["desk", workspaceId];

export function DeskProvider({
  workspaceId,
  children,
  fallback,
}: {
  workspaceId: string;
  children: ReactNode;
  fallback: (state: "loading" | "failed", retry: () => void) => ReactNode;
}) {
  const client = useQueryClient();
  const base = `/api/workspaces/${workspaceId}`;
  const key = deskKey(workspaceId);
  // Writes can overlap each other and the reads. `started` counts writes sent,
  // `open` those not settled, `applied` the newest one whose desk is shown, and
  // `behind` notes a desk that came back after a newer one.
  const writes = useRef({ started: 0, open: 0, applied: 0, behind: false });
  /** No write was sent or still open since `mark`, so a read then is current. */
  const settledSince = (mark: number) => writes.current.started === mark && !writes.current.open;
  const reload = useCallback(
    () => void client.invalidateQueries({ queryKey: deskKey(workspaceId) }),
    [client, workspaceId],
  );

  const query = useQuery({
    queryKey: key,
    queryFn: async () => {
      for (;;) {
        const mark = writes.current.started;
        const desk = await fetchJson<Desk>(`${base}/desk`);
        const shown = client.getQueryData<Desk>(key);
        if (settledSince(mark) || !shown) return desk;
        // A write overlapped this read: keep what is shown and read again once
        // every write has settled.
        if (writes.current.open) {
          writes.current.behind = true;
          return shown;
        }
      }
    },
    retry: false,
    // A phone keeps the app open for days: read again when it comes back to the
    // screen or the network after a few minutes, or after a read or write failed.
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: true,
  });
  // Follow sync, tagging and Trails with their progress alone, and only while
  // one is queued or running; the whole desk is read again once it ends.
  const running = !!query.data && working(query.data);
  useQuery({
    queryKey: ["jobs", workspaceId],
    enabled: running,
    // The desk just read carries the runs, so the first read is one interval on.
    initialData: () => query.data && pick(query.data),
    staleTime: Number.POSITIVE_INFINITY,
    refetchInterval: 3000,
    retry: false,
    queryFn: async () => {
      const mark = writes.current.started;
      const runs = await fetchJson<JobRuns>(`${base}/jobs`);
      const shown = client.getQueryData<Desk>(key);
      if (shown && settledSince(mark)) {
        const desk = { ...shown, ...runs };
        client.setQueryData(key, desk);
        if (!working(desk)) reload();
      }
      return runs;
    },
  });
  const [open, setOpen] = useState(0);
  const [toast, setToast] = useState<Toast | null>(null);
  const say = useCallback((msg: string, error = false) => {
    setToast({ id: Date.now(), msg, error });
  }, []);

  const send = useCallback(
    async <T,>(
      method: string,
      path: string,
      body: unknown,
      show?: (result: T) => void,
    ): Promise<T | null> => {
      const w = writes.current;
      const write = method !== "GET";
      const mine = write ? ++w.started : w.started;
      if (write) w.open++;
      setOpen((n) => n + 1);
      try {
        const result = await fetchJson<T>(base + path, {
          method,
          body: body === undefined ? undefined : JSON.stringify(body),
        });
        if (show) {
          if (mine > w.applied) {
            w.applied = mine;
            show(result);
          } else w.behind = true;
        }
        return result;
      } catch (error) {
        say(error instanceof ApiError ? error.message : "Something went wrong.", true);
        // The server may have stored a new connection state, such as an error code.
        if (write) w.behind = true;
        else reload();
        return null;
      } finally {
        setOpen((n) => n - 1);
        if (write && !--w.open && w.behind) {
          w.behind = false;
          reload();
        }
      }
    },
    [base, say, reload],
  );

  const call = useCallback(
    <T,>(method: string, path: string, body?: unknown) => send<T>(method, path, body),
    [send],
  );

  const act = useCallback(
    async (method: string, path: string, body?: unknown, message?: string) => {
      const result = await send<Desk | { desk: Desk }>(method, path, body, (r) =>
        client.setQueryData(deskKey(workspaceId), "desk" in r ? r.desk : r),
      );
      if (!result) return false;
      if (message) say(message);
      return true;
    },
    [send, client, say, workspaceId],
  );

  const desk = query.data;
  const busy = open > 0;
  const store = useMemo(
    () =>
      desk
        ? {
            desk,
            workspaceId,
            act,
            call,
            busy,
            toast,
            say,
            dismiss: () => setToast(null),
          }
        : null,
    [desk, workspaceId, act, call, busy, toast, say],
  );
  if (!store) return <>{fallback(query.isError ? "failed" : "loading", () => query.refetch())}</>;
  return <StoreCtx.Provider value={store}>{children}</StoreCtx.Provider>;
}
