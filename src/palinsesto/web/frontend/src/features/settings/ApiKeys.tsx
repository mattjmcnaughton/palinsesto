import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { ApiError, csrfToken, fetchJson } from "../../lib/api";
import { useStore } from "../../lib/store";

interface ApiKey {
  id: string;
  name: string;
  hint: string;
  created_at: string;
  last_used_at: string | null;
}

/** Keys for outside agents (Claude Code, Codex, Amp) over MCP or the tools API.
 *  An agent with a key reads and proposes; only you apply, here. */
export function ApiKeys() {
  const { say } = useStore();
  const keys = useQuery({
    queryKey: ["api-keys"],
    queryFn: () => fetchJson<ApiKey[]>("/api/api-keys"),
  });
  const [name, setName] = useState("");
  const [shown, setShown] = useState<{ name: string; token: string } | null>(null);
  const mcp = `${window.location.origin}/mcp`;

  const create = async () => {
    try {
      const made = await fetchJson<ApiKey & { token: string }>("/api/api-keys", {
        method: "POST",
        body: JSON.stringify({ name: name.trim() }),
      });
      setShown({ name: made.name, token: made.token });
      setName("");
      await keys.refetch();
    } catch (error) {
      say(error instanceof ApiError ? error.message : "The key wasn't made.", true);
    }
  };
  const revoke = async (key: ApiKey) => {
    try {
      await fetch(`/api/api-keys/${key.id}`, {
        method: "DELETE",
        headers: { "X-CSRF-Token": csrfToken() },
        credentials: "same-origin",
      });
      say(`Revoked ${key.name}.`);
    } finally {
      await keys.refetch();
    }
  };

  return (
    <>
      <p className="dim">
        Connect an outside agent to {mcp}. It can read your desk and Library and propose Picks,
        genres and memories, which wait for you in the Producer. It can't apply them.
      </p>
      {shown && (
        <div className="key-shown">
          <p>Your key for {shown.name}. Copy it now; it isn't shown again. For Claude Code:</p>
          <code>{`claude mcp add --transport http palinsesto ${mcp} --header "Authorization: Bearer ${shown.token}"`}</code>
          <button type="button" className="btn" onClick={() => setShown(null)}>
            Done
          </button>
        </div>
      )}
      {(keys.data ?? []).map((k) => (
        <div key={k.id} className="key-row">
          <span>
            {k.name}
            <span className="dim">pal_…{k.hint}</span>
          </span>
          <span className="dim">
            {k.last_used_at
              ? `Used ${new Date(k.last_used_at).toLocaleDateString()}`
              : "Never used"}
          </span>
          <button type="button" className="btn" onClick={() => void revoke(k)}>
            Revoke
          </button>
        </div>
      ))}
      <form
        className="row-btns key-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) void create();
        }}
      >
        <input
          aria-label="Key name"
          placeholder="Name, such as Claude Code"
          value={name}
          maxLength={80}
          onChange={(e) => setName(e.target.value)}
        />
        <button type="submit" className="btn" disabled={!name.trim()}>
          Make a key
        </button>
      </form>
    </>
  );
}
