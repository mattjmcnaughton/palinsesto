import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "../../routes/__root";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

/** The app signed out, with Request access answering `status`. */
function signedOut(status: number, detail?: object) {
  const posts: unknown[] = [];
  vi.stubGlobal("fetch", async (path: string, init?: RequestInit) => {
    if (path === "/api/access-requests") {
      posts.push(JSON.parse(String(init?.body)));
      return Response.json(status === 202 ? { requested: true } : { detail }, { status });
    }
    return Response.json({ detail: { code: "invalid_credential" } }, { status: 401 });
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <App screen="session" />
    </QueryClientProvider>,
  );
  return posts;
}

it("asks a signed-out visitor for an email and says they're on the list", async () => {
  const posts = signedOut(202);
  expect(
    await screen.findByRole("heading", { name: "Your album companion: discover more, play more." }),
  ).toBeTruthy();
  const [email] = screen.getAllByLabelText("Email");
  fireEvent.change(email, { target: { value: "jordan@example.test" } });
  fireEvent.click(screen.getAllByRole("button", { name: "Request access" })[0]);
  expect(await screen.findByText("You're on the list.")).toBeTruthy();
  // The hidden trap field goes along empty, so the request is kept.
  expect(posts).toEqual([{ email: "jordan@example.test", website: "" }]);
});

it("after a refused sign-in, offers Request access and keeps what was typed on an error", async () => {
  window.history.replaceState(null, "", "/?refused=not_invited");
  signedOut(422, [{ msg: "String should match pattern" }]);
  expect(await screen.findByText("Not on the list yet")).toBeTruthy();
  const [email] = screen.getAllByLabelText("Email");
  expect(document.activeElement).toBe(email);
  fireEvent.change(email, { target: { value: "jordan@example" } });
  fireEvent.click(screen.getAllByRole("button", { name: "Request access" })[0]);
  expect((await screen.findByRole("alert")).textContent).toBe("Enter a valid email.");
  expect((email as HTMLInputElement).value).toBe("jordan@example");
});
