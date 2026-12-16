import { createFileRoute } from "@tanstack/react-router";

// The open session, or another day by ?day= so a past or upcoming day is
// linkable and survives a reload. The root route renders the desk for every screen.
export const Route = createFileRoute("/")({
  validateSearch: (search: Record<string, unknown>): { day?: string } => ({
    day: typeof search.day === "string" ? search.day : undefined,
  }),
});
