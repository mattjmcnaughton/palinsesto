import { useQuery } from "@tanstack/react-query";
import { createRootRoute, useRouterState } from "@tanstack/react-router";
import { useState } from "react";
import { Logo } from "../components/Logo";
import { Landing } from "../features/landing/Landing";
import { MOVED, ROUTES, type Screen, Shell } from "../features/shell/Shell";
import { ApiError, readSession } from "../lib/api";
import { DeskProvider } from "../lib/store";

// The sign-in gate and the desk stay mounted across screens; the route only picks one.
export const Route = createRootRoute({ component: Root, notFoundComponent: () => null });

function Root() {
  const { pathname: path, search } = useRouterState({ select: (s) => s.location });
  const [first, second] = path.replace(/^\//, "").split("/");
  const screen: Screen = ROUTES.find((s) => s === first) ?? MOVED[first] ?? "session";
  // The Session screen's day, such as #/?day=2026-12-17; the open session's without one.
  const day = screen === "session" && "day" in search ? search.day : undefined;
  return <App screen={screen} albumId={screen === "library" ? second : undefined} day={day} />;
}

export function App({ screen, albumId, day }: { screen: Screen; albumId?: string; day?: string }) {
  const session = useQuery({ queryKey: ["session"], queryFn: readSession, retry: false });
  // A sign-in the server refused comes back to `/?refused=not_invited`.
  const [refused] = useState(
    () => new URLSearchParams(window.location.search).get("refused") === "not_invited",
  );
  if (session.data)
    return (
      <DeskProvider
        workspaceId={session.data.workspace.id}
        fallback={(state, retry) => (
          <Gate>
            {state === "loading" ? (
              <output className="dim">Loading…</output>
            ) : (
              <>
                <p>Could not load Palinsesto.</p>
                <button type="button" className="btn" onClick={retry}>
                  Try again
                </button>
              </>
            )}
          </Gate>
        )}
      >
        <Shell
          screen={screen}
          albumId={albumId}
          day={day}
          timeZone={session.data.workspace.time_zone}
        />
      </DeskProvider>
    );
  if (session.error instanceof ApiError && session.error.status === 401)
    return <Landing refused={refused} />;
  return (
    <Gate>
      {session.isPending ? (
        <output className="dim">Checking sign-in…</output>
      ) : (
        <>
          <p>Could not check your sign-in.</p>
          <button type="button" className="btn" onClick={() => session.refetch()}>
            Try again
          </button>
        </>
      )}
    </Gate>
  );
}

function Gate({ children }: { children: React.ReactNode }) {
  return (
    <main className="gate">
      <h1 className="mark">
        <Logo />
        Palinsesto
      </h1>
      <p className="dim">Your album companion: discover more, play more.</p>
      <div className="gate-acts">{children}</div>
    </main>
  );
}
