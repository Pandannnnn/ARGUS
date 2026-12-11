import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createClient } from "../shared/api/client";
import { ApiContext, useApi } from "../shared/api/context";
import type {
  AgentStatus,
  FleetView,
  MissionSummary,
  RunView,
} from "../shared/api/types";
import { usePoll } from "../shared/poll";
import { LoginPage } from "../features/auth/LoginPage";
import {
  loadSession,
  saveSession,
  type Session,
} from "../features/auth/session";
import { ManualMissionPage } from "../features/missions/ManualMissionPage";
import { MissionPage } from "../features/missions/MissionPage";
import { RunBar } from "../features/runs/RunBar";
import { RunSetupPage } from "../features/runs/RunSetupPage";
import { AttentionContext, useAttentionState } from "./attention";
import { Home } from "./Home";
import { href, useRoute } from "./route";

export default function App() {
  const [session, setSession] = useState<Session | null>(() => loadSession());
  const [notice, setNotice] = useState<string>();

  const signIn = (next: Session) => {
    saveSession(next);
    setSession(next);
    setNotice(undefined);
  };
  const signOut = useCallback((message?: string) => {
    saveSession(null);
    setSession(null);
    setNotice(message);
  }, []);

  if (!session) return <LoginPage notice={notice} onSignedIn={signIn} />;
  return <Console session={session} onSignOut={signOut} />;
}

function Console({
  session,
  onSignOut,
}: {
  session: Session;
  onSignOut: (message?: string) => void;
}) {
  const request = useMemo(
    () =>
      createClient(session.token, () =>
        onSignOut("Your session is no longer valid. Sign in again."),
      ),
    [session.token, onSignOut],
  );
  return (
    <ApiContext.Provider value={request}>
      <ConsoleBody session={session} onSignOut={onSignOut} />
    </ApiContext.Provider>
  );
}

function ConsoleBody({
  session,
  onSignOut,
}: {
  session: Session;
  onSignOut: (message?: string) => void;
}) {
  const request = useApi();
  const route = useRoute();
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const runs = usePoll(() => request<RunView[]>("GET", "/runs"), 5000, "runs");
  const activeRun = runs.data?.find((run) => run.status === "active");
  const run = selectedRunId
    ? runs.data?.find((candidate) => candidate.run_id === selectedRunId)
    : activeRun;
  const runId = run?.run_id;
  const activeRunId = activeRun?.run_id;
  // Live flights, notifications and the review badge always follow the active run (a run
  // cannot end while an execution is open), whichever run the operator is browsing.
  const activeMissions = usePoll(
    () =>
      activeRunId
        ? request<MissionSummary[]>("GET", `/missions?run_id=${activeRunId}`)
        : Promise.resolve([]),
    5000,
    `missions-${activeRunId ?? "none"}`,
  );
  const browsingPastRun = runId !== undefined && runId !== activeRunId;
  const pastMissions = usePoll(
    () =>
      browsingPastRun
        ? request<MissionSummary[]>("GET", `/missions?run_id=${runId}`)
        : Promise.resolve([]),
    5000,
    `past-missions-${browsingPastRun ? runId : "none"}`,
  );
  const missions = browsingPastRun ? pastMissions : activeMissions;
  const flights = (activeMissions.data ?? []).filter(
    (m) => m.status === "dispatched",
  );
  const flying = flights.length > 0;
  const fleet = usePoll(
    () => request<FleetView>("GET", "/fleet"),
    flying ? 1000 : 5000,
    "fleet",
  );
  const agent = usePoll(
    () => request<AgentStatus>("GET", "/agent/status"),
    5000,
    "agent",
  );
  const pending = (activeMissions.data ?? []).filter(
    (m) => m.status === "pending_review",
  );
  const attention = useAttentionState(pending.length);
  useMissionNotifications(
    activeRunId,
    activeMissions.data,
    attention.context.notify,
  );

  async function signOut() {
    try {
      await request("POST", "/auth/logout");
    } catch {
      // already invalid or backend unreachable: forget it locally anyway
    }
    onSignOut("Signed out.");
  }

  return (
    <AttentionContext.Provider value={attention.context}>
      <a className="skip-link" href="#main-content">
        Skip to content
      </a>
      <header className="app-header">
        <a className="wordmark" href={href.home} aria-label="ARGUS home">
          ARGUS
        </a>
        <nav className="console-nav" aria-label="Console">
          <a
            href={href.home}
            aria-current={route.page === "setup" ? undefined : "page"}
          >
            Missions
          </a>
          <a
            href={href.setup}
            aria-current={route.page === "setup" ? "page" : undefined}
          >
            Run setup
          </a>
        </nav>
        <div className="header-tools">
          {attention.permission === "default" ? (
            <button
              type="button"
              onClick={() => void attention.requestPermission()}
            >
              Enable notifications
            </button>
          ) : null}
          <label className="inline">
            <input
              type="checkbox"
              checked={attention.sound}
              onChange={(event) => attention.setSound(event.target.checked)}
            />
            Sound for urgent alerts
          </label>
          <span className="supporting">Signed in as {session.name}</span>
          <button type="button" onClick={() => void signOut()}>
            Sign out
          </button>
        </div>
      </header>
      <RunBar
        runs={runs.data}
        selected={run}
        onSelect={setSelectedRunId}
        onChanged={() => {
          setSelectedRunId(null);
          void runs.refresh();
        }}
      />
      <div id="main-content">
        {route.page === "mission" ? (
          <MissionPage
            key={route.missionId}
            missionId={route.missionId}
            activeRunId={activeRunId}
          />
        ) : route.page === "new" ? (
          <ManualMissionPage runId={activeRun?.run_id} />
        ) : route.page === "setup" ? (
          <RunSetupPage
            activeRun={activeRun}
            onRunStarted={() => {
              setSelectedRunId(null);
              void runs.refresh();
            }}
          />
        ) : (
          <Home
            run={run}
            activeRun={run !== undefined && run === activeRun}
            agent={agent.data}
            fleet={fleet}
            missions={missions}
            flights={flights}
            onFlightChanged={() => void activeMissions.refresh()}
          />
        )}
      </div>
      <footer>Agentic Reconnaissance and Guided UAV System</footer>
    </AttentionContext.Provider>
  );
}

/** New proposals and finished flights, noticed from the mission list. */
function useMissionNotifications(
  runId: string | undefined,
  missions: MissionSummary[] | undefined,
  notify: (title: string, body: string, urgent?: boolean) => void,
) {
  const previous = useRef<{
    runId: string | undefined;
    statuses: Map<string, string>;
  } | null>(null);
  useEffect(() => {
    if (!missions) return;
    const now = new Map(missions.map((m) => [m.mission_id, m.status]));
    // A different run (or the first data) only sets the baseline: nothing in it is "new".
    const last = previous.current;
    const before = last && last.runId === runId ? last.statuses : null;
    if (before) {
      for (const mission of missions) {
        const was = before.get(mission.mission_id);
        if (mission.status === "pending_review" && was !== "pending_review") {
          notify(
            "New mission to review",
            `${mission.zone_id}: ${mission.objective}`,
          );
        }
        if (was === "dispatched" && mission.status !== "dispatched") {
          const finished =
            mission.status === "completed"
              ? "completed"
              : "ended without completing";
          notify(
            `Flight ${finished}`,
            mission.objective,
            mission.status !== "completed",
          );
        }
      }
    }
    previous.current = { runId, statuses: now };
  }, [runId, missions, notify]);
}
