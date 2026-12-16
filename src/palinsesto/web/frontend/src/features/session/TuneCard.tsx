import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { Proposal } from "../../lib/maestro";
import { useStore } from "../../lib/store";
import { guidanceLines, partName, partValue } from "../../lib/tune";
import "./tune-card.css";

/** A Tune change an agent proposed: what it sets, Apply or Dismiss, then Undo. */
export function TuneCard({ proposal: p }: { proposal: Proposal }) {
  const { act, call, workspaceId } = useStore();
  const client = useQueryClient();
  const [state, setState] = useState(p.state);
  const [busy, setBusy] = useState(false);
  const path = `/maestro/proposals/${p.id}`;
  // The same card shows in the Maestro pane and in Refine; both read it again.
  const settle = async (next: Proposal["state"], done: Promise<unknown>) => {
    setBusy(true);
    if (await done) setState(next);
    setBusy(false);
    await Promise.all(
      ["maestro", "maestro-conversation", "refine"].map((k) =>
        client.invalidateQueries({ queryKey: [k, workspaceId] }),
      ),
    );
  };
  return (
    <div className="tune-card" data-state={state}>
      <div className="tune-card-h">
        <b>Tune</b>
        {(p.interface === "mcp" || p.interface === "api") && <span>from an outside agent</span>}
      </div>
      {p.reason && <p>{p.reason}</p>}
      <ul>
        {(p.changes ?? []).map((c) =>
          c.key === "guidance" ? (
            <li key={c.key} className="guidance">
              <span>{partName(c.key)}</span>
              {Object.entries(guidanceLines(String(c.from), String(c.to))).flatMap(
                ([kind, lines]) =>
                  lines.map((line) => (
                    <q key={kind + line} data-change={kind}>
                      <b aria-label={kind}>{kind === "added" ? "+" : "−"}</b>
                      {line}
                    </q>
                  )),
              )}
            </li>
          ) : (
            <li key={c.key}>
              <span>{partName(c.key)}</span>
              <span>
                {partValue(c.key, c.from)} → <strong>{partValue(c.key, c.to)}</strong>
              </span>
            </li>
          ),
        )}
      </ul>
      <div className="tune-card-acts">
        {state === "pending" ? (
          <>
            <button
              type="button"
              className="btn primary"
              disabled={busy}
              onClick={() =>
                settle("applied", act("POST", `${path}/apply`, undefined, "Tune saved."))
              }
            >
              Apply
            </button>
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() => settle("dismissed", call("POST", `${path}/dismiss`))}
            >
              Dismiss
            </button>
          </>
        ) : state === "applied" ? (
          <>
            <span>Applied</span>
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() =>
                settle("pending", act("POST", `${path}/undo`, undefined, "Tune put back."))
              }
            >
              Undo
            </button>
          </>
        ) : (
          <span>Dismissed</span>
        )}
      </div>
    </div>
  );
}
