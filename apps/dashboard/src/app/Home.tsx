import { useCallback, useEffect } from "react";
import { useApi } from "../shared/api/context";
import type {
  AgentStatus,
  FleetView,
  MissionSummary,
  MissionView,
  RunView,
} from "../shared/api/types";
import type { Polled } from "../shared/poll";
import { usePoll } from "../shared/poll";
import { Panel, clock } from "../shared/ui/panel";
import { MISSION_STATUS, labelled } from "../shared/ui/status";
import { AnalysesPanel } from "../features/agent/AnalysesPanel";
import { StatusStrip } from "../features/fleet/StatusStrip";
import { FlightCard, openExecution } from "../features/missions/ActiveFlight";
import { ReportsPanel } from "../features/reports/ReportsPanel";
import { RunConfigurationPanel } from "../features/runs/RunConfigurationPanel";
import { SightingsSummary } from "../features/spatial-memory/SightingsPanel";
import { useAttention, useNotifyOnChange } from "./attention";
import { href } from "./route";

export function Home({
  run,
  activeRun,
  agent,
  fleet,
  missions,
  flights,
  onFlightChanged,
}: {
  run: RunView | undefined;
  activeRun: boolean;
  agent: AgentStatus | undefined;
  fleet: Polled<FleetView>;
  /** The selected run's missions (lists). */
  missions: Polled<MissionSummary[]>;
  /** Dispatched missions of the active run, shown whichever run is selected. */
  flights: MissionSummary[];
  onFlightChanged: () => void;
}) {
  const list = missions.data ?? [];
  const review = list.filter((m) => m.status === "pending_review");
  const ready = list.filter((m) => m.status === "approved");
  // The summary links to the flying mission, else the latest one flown in this run.
  const flown = flights.find((m) => m.run_id === run?.run_id);
  const latest = list
    .filter((m) => m.status === "dispatched" || m.status === "completed")
    .toSorted((a, b) => b.created_at.localeCompare(a.created_at))[0];
  const sightingsMission = flown
    ? { ...flown, flying: true }
    : latest
      ? { ...latest, flying: false }
      : undefined;
  return (
    <main>
      <h1>Mission supervision</h1>
      <StatusStrip run={run} agent={agent} fleet={fleet.data} />
      {fleet.error ? (
        <p className="stale" role="alert">
          Fleet status could not be refreshed. Last data:{" "}
          {clock(fleet.updatedAt)}.
        </p>
      ) : null}

      {run?.profile_id ? (
        <RunConfigurationPanel key={run.run_id} run={run} />
      ) : null}

      {flights.map((mission) => (
        <ActiveFlight
          key={mission.mission_id}
          missionId={mission.mission_id}
          fleet={fleet.data}
          onChanged={() => {
            onFlightChanged();
            void missions.refresh();
          }}
        />
      ))}

      <Panel
        id="review"
        title={`Needs your review (${review.length})`}
        updatedAt={missions.updatedAt}
        error={missions.error}
        actions={
          activeRun ? (
            <a className="button" href={href.newMission}>
              New manual mission
            </a>
          ) : null
        }
      >
        <MissionList
          missions={review}
          empty="Nothing waiting. New OpenClaw proposals appear here."
        />
        {ready.length > 0 ? (
          <>
            <h3>Approved, ready to dispatch ({ready.length})</h3>
            <MissionList missions={ready} empty="" />
          </>
        ) : null}
      </Panel>

      <AnalysesPanel runId={run?.run_id} activeRun={activeRun} agent={agent} />
      <ReportsPanel runId={run?.run_id} />
      <SightingsSummary runId={run?.run_id} mission={sightingsMission} />

      <Panel
        id="missions"
        title={`All missions in this run (${list.length})`}
        updatedAt={missions.updatedAt}
      >
        <MissionList
          missions={list.toSorted((a, b) =>
            b.created_at.localeCompare(a.created_at),
          )}
          empty="No missions in this run yet."
        />
      </Panel>
    </main>
  );
}

function MissionList({
  missions,
  empty,
}: {
  missions: MissionSummary[];
  empty: string;
}) {
  if (missions.length === 0)
    return empty ? <p className="supporting">{empty}</p> : null;
  return (
    <ul className="missions">
      {missions.map((mission) => (
        <li key={mission.mission_id}>
          <a href={href.mission(mission.mission_id)}>{mission.objective}</a>
          <span className="mission-meta">
            {labelled(MISSION_STATUS, mission.status)}{" "}
            <span className="supporting">
              {mission.zone_id} ·{" "}
              {mission.origin === "agent" ? "OpenClaw" : "operator"} · rev{" "}
              {mission.current_revision} · {clock(mission.created_at)}
            </span>
          </span>
        </li>
      ))}
    </ul>
  );
}

/** Polls one dispatched mission every second and shows its open execution. */
function ActiveFlight({
  missionId,
  fleet,
  onChanged,
}: {
  missionId: string;
  fleet: FleetView | undefined;
  onChanged: () => void;
}) {
  const request = useApi();
  const { setAlert } = useAttention();
  const mission = usePoll(
    () => request<MissionView>("GET", `/missions/${missionId}`),
    1000,
    `flight-${missionId}`,
  );
  const execution = mission.data ? openExecution(mission.data) : undefined;
  const state = execution?.state;
  const describe = useCallback(
    (value: string): [string, string, boolean] | null =>
      value === "uncertain"
        ? ["Flight uncertain", execution?.uncertain_reason ?? "", true]
        : value === "started"
          ? ["Flight started", missionId, false]
          : null,
    [execution?.uncertain_reason, missionId],
  );
  useNotifyOnChange(state, describe);
  const alertKey = `flight-${missionId}`;
  useEffect(() => {
    setAlert(alertKey, state === "uncertain");
    return () => setAlert(alertKey, false);
  }, [alertKey, setAlert, state]);
  if (!mission.data || !execution) return null;
  return (
    <section className="panel" aria-label="Active flight">
      <h2 className="visually-hidden">Active flight</h2>
      {mission.error ? (
        <p className="stale" role="alert">
          Flight data could not be refreshed. Last data:{" "}
          {clock(mission.updatedAt)}.
        </p>
      ) : null}
      <FlightCard
        mission={mission.data}
        execution={execution}
        uav={fleet?.uavs.find((u) => u.uav_id === execution.uav_id)}
        onChanged={() => {
          void mission.refresh();
          onChanged();
        }}
      />
    </section>
  );
}
