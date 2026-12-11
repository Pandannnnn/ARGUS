import { useState } from "react";
import { describeError } from "../../shared/api/client";
import { useApi } from "../../shared/api/context";
import type { RunView } from "../../shared/api/types";
import { Confirm } from "../../shared/ui/confirm";
import { clock } from "../../shared/ui/panel";
import { Status } from "../../shared/ui/status";

/** Which run the console shows, and the operator's run controls. */
export function RunBar({
  runs,
  selected,
  onSelect,
  onChanged,
}: {
  runs: RunView[] | undefined;
  selected: RunView | undefined;
  onSelect: (runId: string | null) => void;
  onChanged: () => void;
}) {
  const request = useApi();
  const active = runs?.find((run) => run.status === "active");
  const [label, setLabel] = useState("");
  const [confirmEnd, setConfirmEnd] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  async function act(work: () => Promise<unknown>) {
    setBusy(true);
    setError(undefined);
    try {
      await work();
      onChanged();
    } catch (failure) {
      setError(describeError(failure));
    } finally {
      setBusy(false);
      setConfirmEnd(false);
    }
  }

  async function exportRun(run: RunView) {
    await act(async () => {
      const body = await request<unknown>("GET", `/runs/${run.run_id}/export`);
      const blob = new Blob([JSON.stringify(body, null, 2)], {
        type: "application/json",
      });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = `argus-run-${run.run_id}.json`;
      link.click();
      URL.revokeObjectURL(link.href);
    });
  }

  return (
    <div className="run-bar" aria-label="Run">
      <div className="run-current">
        {selected ? (
          <>
            <Status tone={selected.status === "active" ? "ok" : "muted"}>
              {selected.status === "active" ? "Run active" : "Past run"}
            </Status>{" "}
            <strong>{selected.label ?? "Unnamed run"}</strong>{" "}
            <span className="supporting">
              since {clock(selected.created_at)}
            </span>
          </>
        ) : (
          <Status tone="warn">
            No active run — nothing is recorded or analyzed
          </Status>
        )}
      </div>
      <div className="run-controls">
        {runs && runs.length > 0 ? (
          <label className="inline">
            <span className="visually-hidden">Show run</span>
            <select
              value={selected?.run_id ?? ""}
              onChange={(event) => onSelect(event.target.value || null)}
            >
              {active ? null : <option value="">No active run</option>}
              {runs.map((run) => (
                <option key={run.run_id} value={run.run_id}>
                  {(run.label ?? "Unnamed run") +
                    (run.status === "active"
                      ? " (active)"
                      : ` (${clock(run.created_at)})`)}
                </option>
              ))}
            </select>
          </label>
        ) : null}
        {active ? (
          <button
            type="button"
            onClick={() => setConfirmEnd(true)}
            disabled={busy}
          >
            End run
          </button>
        ) : (
          <form
            className="inline"
            onSubmit={(event) => {
              event.preventDefault();
              void act(() =>
                request(
                  "POST",
                  "/runs",
                  label.trim() ? { label: label.trim() } : {},
                ),
              );
              setLabel("");
            }}
          >
            <label className="inline">
              <span className="visually-hidden">Run label</span>
              <input
                placeholder="Run label (optional)"
                value={label}
                onChange={(event) => setLabel(event.target.value)}
              />
            </label>
            <button type="submit" className="primary" disabled={busy}>
              Quick run (unconfigured)
            </button>
          </form>
        )}
        {selected ? (
          <button
            type="button"
            onClick={() => void exportRun(selected)}
            disabled={busy}
          >
            Download export
          </button>
        ) : null}
      </div>
      {error ? (
        <p className="error" role="alert">
          {error}
        </p>
      ) : null}
      <Confirm
        open={confirmEnd}
        title="End this run?"
        confirmLabel="End run"
        busy={busy}
        onCancel={() => setConfirmEnd(false)}
        onConfirm={() =>
          active &&
          void act(() => request("POST", `/runs/${active.run_id}/end`))
        }
      >
        <p>
          Recording stops and no reports are analyzed until a new run starts.
          The backend refuses while an execution is still open.
        </p>
      </Confirm>
    </div>
  );
}
