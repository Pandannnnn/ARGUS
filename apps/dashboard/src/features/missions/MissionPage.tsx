import { useState } from "react";
import { href } from "../../app/route";
import { describeError } from "../../shared/api/client";
import { useApi } from "../../shared/api/context";
import type {
  FleetView,
  MissionView,
  ReportView,
  RevisionView,
  SlamView,
  ZoneView,
} from "../../shared/api/types";
import { BACKGROUND_INTERVAL_MS, usePoll } from "../../shared/poll";
import { Confirm } from "../../shared/ui/confirm";
import { Panel, clock } from "../../shared/ui/panel";
import {
  EXECUTION_STATE,
  MISSION_STATUS,
  Status,
  labelled,
} from "../../shared/ui/status";
import { SightingsPanel } from "../spatial-memory/SightingsPanel";
import { SLAM_LIVE_INTERVAL_MS, SlamPanel } from "../spatial-memory/SlamPanel";
import { FlightCard, openExecution } from "./ActiveFlight";
import {
  MissionFields,
  draftFrom,
  specFrom,
  type Draft,
} from "./MissionFields";
import { RouteSketch } from "./RouteSketch";
import { describeSurvey, refusedSurveyField, requestFor } from "./survey";

type Action = "approve" | "dispatch" | "defer" | "reject" | "reopen" | "modify";

const ACTIONS: Record<string, Action[]> = {
  pending_review: ["approve", "modify", "defer", "reject"],
  deferred: ["reopen", "reject"],
  approved: ["dispatch", "modify", "defer", "reject"],
};
const LABEL: Record<Action, string> = {
  approve: "Approve",
  dispatch: "Dispatch",
  defer: "Defer",
  reject: "Reject",
  reopen: "Reopen",
  modify: "Modify",
};

export function MissionPage({
  missionId,
  activeRunId,
}: {
  missionId: string;
  /** The active run: this mission's sightings refresh every 5 s while it is its run. */
  activeRunId?: string;
}) {
  const request = useApi();
  const [fast, setFast] = useState(false);
  const mission = usePoll(
    () => request<MissionView>("GET", `/missions/${missionId}`),
    fast ? 1000 : 5000,
    `mission-${missionId}`,
  );
  const view = mission.data;
  const flying = view ? openExecution(view) : undefined;
  if (Boolean(flying) !== fast) setFast(Boolean(flying));
  const fleet = usePoll(
    () => request<FleetView>("GET", "/fleet"),
    fast ? 1000 : 5000,
    "fleet",
  );
  const reports = usePoll(
    () =>
      view
        ? request<ReportView[]>("GET", `/reports?run_id=${view.run_id}`)
        : Promise.resolve([]),
    15000,
    `reports-${view?.run_id ?? "none"}`,
  );
  const zones = usePoll(
    () => request<ZoneView[]>("GET", "/zones"),
    60000,
    "zones",
  );
  const flown = (view?.executions.length ?? 0) > 0;
  const slam = usePoll(
    () =>
      flown
        ? request<SlamView[]>("GET", `/missions/${missionId}/slam`)
        : Promise.resolve([]),
    fast ? SLAM_LIVE_INTERVAL_MS : BACKGROUND_INTERVAL_MS,
    `slam-${missionId}-${flown}`,
  );
  // SLAM's aligned path of the newest flight, for the route sketch (#167).
  const slamPath = (slam.data?.[0]?.path.segments ?? []).map((segment) =>
    segment.map((p) => [p.east_m, p.north_m] as [number, number]),
  );

  if (!view) {
    return (
      <main>
        <p>
          <a href={href.home}>← All missions</a>
        </p>
        <Panel
          id="mission"
          title="Mission"
          updatedAt={mission.updatedAt}
          error={mission.error}
        >
          <p>Loading mission…</p>
        </Panel>
      </main>
    );
  }
  const current = view.revisions.find(
    (r) => r.revision === view.current_revision,
  );
  const cited = new Set(view.source_report_ids);
  const sources = (reports.data ?? []).filter((r) => cited.has(r.report_id));
  return (
    <main>
      <p>
        <a href={href.home}>← All missions</a>
      </p>
      <header className="mission-title">
        <h1>{current?.envelope.objective ?? "Mission"}</h1>
        <p>
          {labelled(MISSION_STATUS, view.status)}{" "}
          <span className="supporting">
            {view.origin === "agent"
              ? "Proposed by OpenClaw"
              : "Created by an operator"}{" "}
            · revision {view.current_revision} · created{" "}
            {clock(view.created_at)}
          </span>
        </p>
      </header>
      {mission.error ? (
        <p className="stale" role="alert">
          {describeError(mission.error)} Last data: {clock(mission.updatedAt)}.
        </p>
      ) : null}

      {flying ? (
        <FlightCard
          mission={view}
          execution={flying}
          uav={fleet.data?.uavs.find((u) => u.uav_id === flying.uav_id)}
          onChanged={() => void mission.refresh()}
        />
      ) : null}

      {flown ? (
        <SlamPanel
          flights={slam.data}
          updatedAt={slam.updatedAt}
          polledAt={slam.updatedAt}
          error={slam.error}
        />
      ) : null}

      {current ? (
        <ReviewActions
          mission={view}
          current={current}
          zones={zones.data ?? []}
          onChanged={() => void mission.refresh()}
        />
      ) : null}

      <Panel id="readiness" title="Readiness" updatedAt={mission.updatedAt}>
        {view.readiness.ready ? (
          <Status tone="ok">Ready to dispatch</Status>
        ) : (
          <>
            <Status tone="warn">Not ready</Status>
            <ul>
              {view.readiness.problems.map((problem) => (
                <li key={problem.code}>
                  <strong>{problem.code.replaceAll("_", " ")}</strong>:{" "}
                  {problem.detail}
                </li>
              ))}
            </ul>
          </>
        )}
        <p className="supporting">
          Checked again by the backend at dispatch, and by the UAV before
          takeoff.
        </p>
      </Panel>

      {view.origin === "agent" ? (
        <Panel
          id="rationale"
          title="OpenClaw rationale"
          updatedAt={mission.updatedAt}
        >
          <p>{view.rationale}</p>
        </Panel>
      ) : null}

      <Panel
        id="sources"
        title={`Source reports (${view.source_report_ids.length})`}
        updatedAt={reports.updatedAt}
        error={reports.error}
      >
        {view.source_report_ids.length === 0 ? (
          <p className="supporting">No reports were cited.</p>
        ) : (
          <ul className="reports">
            {view.source_report_ids.map((id) => {
              const report = sources.find((r) => r.report_id === id);
              return (
                <li key={id}>
                  {report ? (
                    <>
                      <p>{report.text}</p>
                      <p className="provenance">
                        {report.source_id} · item {report.item_id} · published{" "}
                        {clock(report.published_at)} · zone {report.zone_id} ·
                        feed line {report.line_number}
                      </p>
                    </>
                  ) : (
                    <p className="supporting">
                      Report {id} (not in the loaded report list)
                    </p>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </Panel>

      {current ? (
        <EnvelopePanel
          revision={current}
          updatedAt={mission.updatedAt}
          slamPath={slamPath}
        />
      ) : null}

      <SightingsPanel
        missionId={view.mission_id}
        runId={view.run_id}
        uavIds={[...new Set(view.executions.map((e) => e.uav_id))]}
        dispatched={view.executions.length > 0}
        active={Boolean(flying) || view.run_id === activeRunId}
      />

      <Panel id="history" title="History" updatedAt={mission.updatedAt}>
        <h3>Executions</h3>
        {view.executions.length === 0 ? (
          <p className="supporting">Never dispatched.</p>
        ) : (
          <ul>
            {view.executions.map((execution) => (
              <li key={execution.execution_id}>
                {labelled(EXECUTION_STATE, execution.state)}{" "}
                {clock(execution.issued_at)} · {execution.uav_id}
                {execution.outcome_detail
                  ? ` · ${execution.outcome_detail}`
                  : ""}
              </li>
            ))}
          </ul>
        )}
        <h3>Review decisions</h3>
        {view.decisions.length === 0 ? (
          <p className="supporting">None yet.</p>
        ) : (
          <ul>
            {view.decisions.map((decision) => (
              <li
                key={`${decision.decided_at}-${decision.action}-${decision.resulting_revision}`}
              >
                {clock(decision.decided_at)} · {decision.action} →{" "}
                {decision.resulting_status}
                {decision.note ? ` · “${decision.note}”` : ""}
              </li>
            ))}
          </ul>
        )}
        {view.approval ? (
          <p>
            Approved revision {view.approval.revision} at{" "}
            {clock(view.approval.approved_at)} ·{" "}
            <code>{view.approval.authorization_hash}</code>
          </p>
        ) : null}
      </Panel>
    </main>
  );
}

function EnvelopePanel({
  revision,
  updatedAt,
  slamPath,
}: {
  revision: RevisionView;
  updatedAt: number | undefined;
  slamPath: [number, number][][];
}) {
  const { envelope, route } = revision;
  return (
    <Panel
      id="route"
      title={`Route and limits (revision ${revision.revision})`}
      updatedAt={updatedAt}
    >
      <div className="split">
        <RouteSketch
          polygon={envelope.zone.polygon_m as [number, number][]}
          route={route}
          survey={envelope.survey}
          slamPath={slamPath}
        />
        <dl className="facts">
          <div>
            <dt>Zone · UAV</dt>
            <dd>
              {envelope.zone.zone_id} · {envelope.uav_ids.join(", ")}
            </dd>
          </div>
          <div>
            <dt>Survey pattern</dt>
            <dd>{describeSurvey(envelope.survey)}</dd>
          </div>
          <div>
            <dt>Altitude limits</dt>
            <dd>
              {envelope.limits.min_altitude_m}–{envelope.limits.max_altitude_m}{" "}
              m
            </dd>
          </div>
          <div>
            <dt>Max speed · duration</dt>
            <dd>
              {envelope.limits.max_speed_m_s} m/s ·{" "}
              {envelope.limits.max_duration_sim_s} s
            </dd>
          </div>
          <div>
            <dt>If the ground link is lost</dt>
            <dd>
              {envelope.interruption_policy === "return_to_launch"
                ? "Return to launch"
                : "Finish the approved route"}
            </dd>
          </div>
          {route ? (
            <>
              <div>
                <dt>Route</dt>
                <dd>
                  {route.pattern} at {route.altitude_m} m,{" "}
                  {route.cruise_speed_m_s} m/s · {route.length_m.toFixed(1)} m ·
                  about {Math.round(route.estimated_duration_sim_s)} s
                </dd>
              </div>
              <div>
                <dt>Waypoints (E, N in m)</dt>
                <dd className="waypoints">
                  {route.waypoints
                    .map((w) => `(${w.position.east_m}, ${w.position.north_m})`)
                    .join(" → ")}
                </dd>
              </div>
              <div>
                <dt>Route generator · hash</dt>
                <dd>
                  {route.generator_version} · <code>{revision.route_hash}</code>
                </dd>
              </div>
            </>
          ) : (
            <div>
              <dt>Route</dt>
              <dd>No compiled route</dd>
            </div>
          )}
          <div>
            <dt>Authorization hash</dt>
            <dd>
              <code>{revision.authorization_hash}</code>
            </dd>
          </div>
        </dl>
      </div>
    </Panel>
  );
}

function ReviewActions({
  mission,
  current,
  zones,
  onChanged,
}: {
  mission: MissionView;
  current: RevisionView;
  zones: ZoneView[];
  onChanged: () => void;
}) {
  const request = useApi();
  const [pending, setPending] = useState<Action | null>(null);
  const [note, setNote] = useState("");
  const [draft, setDraft] = useState<Draft>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  // Frozen when the operator starts an action: the poll may bring a newer revision, but the
  // decision must name the one that was on screen (the backend then answers stale_revision).
  const [reviewed, setReviewed] = useState<{
    revision: number;
    hash: string;
    route: string;
  }>();
  const actions = ACTIONS[mission.status] ?? [];
  if (actions.length === 0) return null;
  const snapshot = () =>
    setReviewed({
      revision: current.revision,
      hash: current.authorization_hash,
      route: current.route
        ? `${describeSurvey(current.envelope.survey)}, ${current.route.waypoints.length} waypoints, route hash ${current.route_hash}`
        : "no compiled route",
    });
  const changedMeanwhile =
    reviewed !== undefined && reviewed.revision !== current.revision;

  async function run(action: Action) {
    if (!reviewed) return;
    setBusy(true);
    setError(undefined);
    const base = `/missions/${mission.mission_id}`;
    const noteValue = note.trim() || undefined;
    try {
      if (action === "approve") {
        await request("POST", `${base}/approve`, {
          expected_revision: reviewed.revision,
          authorization_hash: reviewed.hash,
          note: noteValue,
        });
      } else if (action === "dispatch") {
        await request("POST", `${base}/dispatch`, {
          expected_revision: reviewed.revision,
        });
      } else {
        await request("POST", `${base}/review`, {
          action,
          expected_revision: reviewed.revision,
          note: noteValue,
          mission: action === "modify" && draft ? specFrom(draft) : undefined,
        });
      }
      setPending(null);
      setDraft(undefined);
      setNote("");
      onChanged();
    } catch (failure) {
      setError(describeError(failure));
      setPending(null); // close the confirmation so the backend's reason is visible
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel actions-panel" aria-labelledby="actions-title">
      <h2 id="actions-title">Your decision</h2>
      <p className="supporting">
        Acting on revision {current.revision}. The backend refuses if the
        mission has changed since.
      </p>
      {draft ? (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void run("modify");
          }}
        >
          <MissionFields
            draft={draft}
            zones={zones}
            refusal={error}
            onChange={setDraft}
          />
          <label>
            Note (optional)
            <input
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
          </label>
          <div className="button-row">
            <button
              type="button"
              onClick={() => setDraft(undefined)}
              disabled={busy}
            >
              Cancel
            </button>
            <button type="submit" className="primary" disabled={busy}>
              {busy ? "Saving…" : "Save as a new revision"}
            </button>
          </div>
        </form>
      ) : (
        <div className="button-row">
          {actions.map((action) => (
            <button
              key={action}
              type="button"
              className={
                action === "approve" || action === "dispatch"
                  ? "primary"
                  : undefined
              }
              onClick={() => {
                snapshot();
                if (action !== "modify") return setPending(action);
                const kept = requestFor(current.envelope.survey);
                setError(undefined);
                return setDraft({
                  ...draftFrom(
                    {
                      ...current.envelope,
                      zone_id: current.envelope.zone.zone_id,
                      survey: kept,
                    },
                    zones,
                  ),
                  kept,
                });
              }}
            >
              {LABEL[action]}
            </button>
          ))}
        </div>
      )}
      {error && !(draft && refusedSurveyField(error)) ? (
        <p className="error" role="alert">
          {error}
        </p>
      ) : null}
      <Confirm
        open={pending !== null}
        title={pending ? `${LABEL[pending]} this mission?` : ""}
        confirmLabel={pending ? LABEL[pending] : ""}
        danger={pending === "reject"}
        busy={busy}
        onCancel={() => setPending(null)}
        onConfirm={() => pending && void run(pending)}
      >
        {changedMeanwhile ? (
          <p className="error" role="alert">
            This mission changed to revision {current.revision} while this was
            open. Your decision still names revision {reviewed.revision}, so the
            backend will refuse it; cancel and review the new revision.
          </p>
        ) : null}
        {pending === "approve" ? (
          <p>
            You authorize revision {reviewed?.revision} exactly as shown, hash{" "}
            <code>{reviewed?.hash}</code>, including its route:{" "}
            {reviewed?.route}. Approval does not fly anything; dispatch is a
            separate step.
          </p>
        ) : pending === "dispatch" ? (
          <p>
            The backend rechecks the approval and readiness, then queues one
            command for {current.envelope.uav_ids.join(", ")}. The UAV checks
            again before takeoff.
          </p>
        ) : pending === "reject" ? (
          <p>Rejecting is final; a new proposal would be needed.</p>
        ) : (
          <p>
            {pending === "defer"
              ? "The mission waits; you can reopen it later."
              : "The mission returns to review."}
          </p>
        )}
        {pending !== "dispatch" ? (
          <label>
            Note (optional)
            <input
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
          </label>
        ) : null}
      </Confirm>
    </section>
  );
}
