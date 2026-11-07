import { useState } from "react";
import { describeError } from "../../shared/api/client";
import { useApi } from "../../shared/api/context";
import type {
  ExecutionView,
  MissionView,
  UavStatusView,
} from "../../shared/api/types";
import { href } from "../../app/route";
import { Confirm } from "../../shared/ui/confirm";
import { clock } from "../../shared/ui/panel";
import { EXECUTION_STATE, labelled, Status } from "../../shared/ui/status";

const OPEN = new Set(["queued", "received", "started", "uncertain"]);

export function openExecution(mission: MissionView): ExecutionView | undefined {
  return mission.executions.find((execution) => OPEN.has(execution.state));
}

/** One open execution: live state and telemetry, with abort and reconciliation. */
export function FlightCard({
  mission,
  execution,
  uav,
  onChanged,
}: {
  mission: MissionView;
  execution: ExecutionView;
  uav: UavStatusView | undefined;
  onChanged: () => void;
}) {
  const request = useApi();
  const [abortAction, setAbortAction] = useState<"return_home" | "land_here">(
    "return_home",
  );
  const [confirm, setConfirm] = useState<"abort" | "resolve" | null>(null);
  const [resolveState, setResolveState] = useState<"failed" | "aborted">(
    "failed",
  );
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const objective = mission.revisions.at(-1)?.envelope.objective ?? "";

  async function act(path: string, body: unknown) {
    setBusy(true);
    setError(undefined);
    try {
      await request("POST", path, body);
      setConfirm(null);
      setNote("");
      onChanged();
    } catch (failure) {
      setError(describeError(failure));
      setConfirm(null); // close the confirmation so the backend's reason is visible
    } finally {
      setBusy(false);
    }
  }

  const position = uav?.position;
  return (
    <article
      className={`flight flight-${execution.state}`}
      aria-label="Active flight"
    >
      <header className="flight-header">
        {labelled(EXECUTION_STATE, execution.state)}
        <a href={href.mission(mission.mission_id)}>{objective}</a>
      </header>
      {execution.state === "uncertain" ? (
        <p className="alert" role="alert">
          <Status tone="bad">Uncertain</Status>{" "}
          {execution.uncertain_reason ?? ""}. ARGUS cannot confirm what the UAV
          is doing; it is not re-dispatched.
        </p>
      ) : null}
      {execution.abort ? (
        <p className="notice" role="status">
          Abort requested (
          {execution.abort.action === "land_here" ? "land here" : "return home"}
          ) at {clock(execution.abort.requested_at)}; waiting for the UAV to
          confirm.
        </p>
      ) : null}
      <dl className="facts">
        <div>
          <dt>UAV</dt>
          <dd>{execution.uav_id}</dd>
        </div>
        <div>
          <dt>Telemetry</dt>
          <dd>
            {uav === undefined
              ? "—"
              : uav.fresh
                ? `fresh (${uav.age_s?.toFixed(1)} s)`
                : uav.received_at
                  ? `stale since ${clock(uav.received_at)}`
                  : "none received"}
          </dd>
        </div>
        <div>
          <dt>Position (E, N, alt)</dt>
          <dd>
            {position
              ? `${position.east_m.toFixed(1)} m, ${position.north_m.toFixed(1)} m, ${position.up_m.toFixed(1)} m`
              : "—"}
          </dd>
        </div>
        <div>
          <dt>Speed</dt>
          <dd>
            {uav?.speed_m_s !== undefined && uav?.speed_m_s !== null
              ? `${uav.speed_m_s.toFixed(1)} m/s`
              : "—"}
          </dd>
        </div>
        <div>
          <dt>Battery</dt>
          <dd>
            {uav?.battery_pct !== undefined && uav?.battery_pct !== null
              ? `${Math.round(uav.battery_pct)} %`
              : "—"}
          </dd>
        </div>
        <div>
          <dt>Mode</dt>
          <dd>
            {uav?.flight_mode ?? "—"}
            {uav?.armed ? " · armed" : ""}
            {uav?.landed ? " · landed" : ""}
          </dd>
        </div>
      </dl>
      <div className="button-row">
        <label className="inline">
          <span className="visually-hidden">Abort action</span>
          <select
            value={abortAction}
            onChange={(event) =>
              setAbortAction(event.target.value as "return_home" | "land_here")
            }
          >
            <option value="return_home">Return home</option>
            <option value="land_here">Land here</option>
          </select>
        </label>
        <button
          type="button"
          className="danger"
          onClick={() => setConfirm("abort")}
        >
          Abort flight
        </button>
        {execution.state === "uncertain" || execution.state === "queued" ? (
          <button type="button" onClick={() => setConfirm("resolve")}>
            Resolve…
          </button>
        ) : null}
      </div>
      {error ? (
        <p className="error" role="alert">
          {error}
        </p>
      ) : null}
      <Confirm
        open={confirm === "abort"}
        title={
          abortAction === "land_here"
            ? "Abort and land here?"
            : "Abort and return home?"
        }
        confirmLabel="Abort flight"
        danger
        busy={busy}
        onCancel={() => setConfirm(null)}
        onConfirm={() =>
          void act(`/executions/${execution.execution_id}/abort`, {
            action: abortAction,
            note: note.trim() || undefined,
          })
        }
      >
        <p>
          {abortAction === "land_here"
            ? "The UAV lands where it is now."
            : "The UAV flies straight back to its launch point at the approved speed and lands."}{" "}
          It reports “aborted” once landed.
        </p>
        <label>
          Note (optional)
          <input
            value={note}
            onChange={(event) => setNote(event.target.value)}
          />
        </label>
      </Confirm>
      <Confirm
        open={confirm === "resolve"}
        title="Resolve this execution?"
        confirmLabel="Resolve"
        busy={busy}
        onCancel={() => setConfirm(null)}
        onConfirm={() =>
          void act(`/executions/${execution.execution_id}/resolve`, {
            state: resolveState,
            note: note.trim() || "resolved by the operator",
          })
        }
      >
        <p>
          Only allowed once the UAV is reporting fresh telemetry, landed,
          disarmed and idle. The backend checks this.
        </p>
        <label>
          Outcome
          <select
            value={resolveState}
            onChange={(event) =>
              setResolveState(event.target.value as "failed" | "aborted")
            }
          >
            <option value="failed">Failed</option>
            <option value="aborted">Aborted</option>
          </select>
        </label>
        <label>
          Note
          <input
            value={note}
            onChange={(event) => setNote(event.target.value)}
            required
          />
        </label>
      </Confirm>
    </article>
  );
}
