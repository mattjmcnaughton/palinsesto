import { createFileRoute } from "@tanstack/react-router";

// One address per screen, such as #/history. The root route renders the screen.
export const Route = createFileRoute("/$screen")({});
