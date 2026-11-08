import type { AgentStatus, FleetView, RunView } from "../../shared/api/types";
import { useNow } from "../../shared/poll";
import { ago } from "../../shared/ui/panel";
import { AVAILABILITY, Status, labelled } from "../../shared/ui/status";

/** Run, OpenClaw and UAV status at a glance. Backend reachability is not UAV readiness. */
export function StatusStrip({
  run,
  agent,
  fleet,
}: {
  run: RunView | undefined;
  agent: AgentStatus | undefined;
  fleet: FleetView | undefined;
}) {
  const now = useNow();
  return (
    <div className="status-strip" role="group" aria-label="System status">
      <div className="tile">
        <h3>Run</h3>
        {run?.status === "active" ? (
          <Status tone="ok">Recording</Status>
        ) : (
          <Status tone="warn">No active run</Status>
        )}
      </div>
      <div className="tile">
        <h3>OpenClaw</h3>
        {agent === undefined ? (
          <span className="supporting">Loading…</span>
        ) : agent.configured && agent.tool_check?.ok === false ? (
          <>
            <Status tone="bad">Tools not reaching the model</Status>
            <p className="tile-detail">{agent.tool_check.detail}</p>
          </>
        ) : agent.configured ? (
          <>
            <Status tone={agent.busy ? "info" : "ok"}>
              {agent.busy ? "Analyzing reports" : "Ready"}
            </Status>
            <p className="tile-detail">
              {agent.model}
              {agent.pending_report_ids.length > 0
                ? ` · ${agent.pending_report_ids.length} report(s) waiting`
                : ""}
            </p>
          </>
        ) : (
          <Status tone="muted">Not configured</Status>
        )}
      </div>
      {fleet === undefined ? (
        <div className="tile">
          <h3>UAVs</h3>
          <span className="supporting">Loading…</span>
        </div>
      ) : fleet.uavs.length === 0 ? (
        <div className="tile">
          <h3>UAVs</h3>
          <Status tone="muted">None registered</Status>
        </div>
      ) : (
        fleet.uavs.map((uav) => (
          <div className="tile" key={uav.uav_id}>
            <h3>{uav.uav_id}</h3>
            {labelled(AVAILABILITY, uav.availability)}
            <p className="tile-detail">
              {uav.fresh ? "Telemetry fresh" : "Telemetry stale"}
              {uav.received_at
                ? ` · ${ago(Date.parse(uav.received_at), now)}`
                : " · none yet"}
              {uav.battery_pct !== null && uav.battery_pct !== undefined
                ? ` · battery ${Math.round(uav.battery_pct)} %`
                : ""}
            </p>
            {uav.reasons.length > 0 ? (
              <p className="tile-detail">{uav.reasons.join("; ")}</p>
            ) : null}
          </div>
        ))
      )}
    </div>
  );
}
