import { useCallback, useEffect, useRef, useState } from "react";
import { href } from "../../app/route";
import { ApiError, describeError } from "../../shared/api/client";
import { useApi } from "../../shared/api/context";
import type {
  ComponentStatusView,
  LaunchVerificationView,
  PreparedLaunchView,
  ProfileView,
  RunProfileCatalog,
  RunView,
} from "../../shared/api/types";
import { usePoll, useNow } from "../../shared/poll";
import { ago, clock } from "../../shared/ui/panel";
import { Status, type Tone } from "../../shared/ui/status";
import { LaunchInstructions, componentLabel } from "./LaunchInstructions";
import { ProfileEditor, refusal } from "./ProfileEditor";
import { ProfileImport } from "./ProfileImport";
import { ResolvedSettings, shortHash } from "./ResolvedSettings";
import { firstChoices } from "./profileForm";

/** How often the readiness checklist asks the backend again while the page is open. */
export const READINESS_INTERVAL_MS = 5000;

const STEPS = [
  "Profile",
  "Prepare launch",
  "Launch by hand",
  "Readiness",
  "Start run",
];

type Selection =
  { kind: "none" } | { kind: "new" } | { kind: "profile"; id: string };

/**
 * Run setup (M2-UI01): choose or create a profile → prepare the launch → launch by hand →
 * readiness checklist → start the configured run → the mission screen. The backend decides
 * every choice, every readiness answer and the start; this page never approves a mission
 * or takes off (mission limits stay in mission proposal and review).
 */
export function RunSetupPage({
  activeRun,
  onRunStarted,
}: {
  activeRun: RunView | undefined;
  onRunStarted: () => void;
}) {
  const request = useApi();
  const catalog = usePoll(
    () => request<RunProfileCatalog>("GET", "/run-profiles/catalog"),
    15_000,
    "run-profile-catalog",
  );
  const profiles = usePoll(
    () => request<ProfileView[]>("GET", "/run-profiles"),
    15_000,
    "run-profiles",
  );
  const [selection, setSelection] = useState<Selection>({ kind: "none" });
  const [dirty, setDirty] = useState(false);
  const [notice, setNotice] = useState<string>();
  const [prepared, setPrepared] = useState<PreparedLaunchView | null>(null);
  const [prepareError, setPrepareError] = useState<string>();
  const [preparing, setPreparing] = useState(false);
  const instructionsHeading = useRef<HTMLHeadingElement>(null);

  const profile =
    selection.kind === "profile"
      ? profiles.data?.find((p) => p.profile_id === selection.id)
      : undefined;
  // A prepared launch belongs to one profile revision; any edit or rename needs a new one.
  const current =
    prepared &&
    profile &&
    prepared.profile_id === profile.profile_id &&
    prepared.profile_revision === profile.revision
      ? prepared
      : null;

  const verification = usePoll(
    () =>
      current
        ? request<LaunchVerificationView>(
            "POST",
            `/run-profiles/${current.profile_id}/launch-verification`,
            {
              expected_revision: current.profile_revision,
              launch_sha256: current.launch_sha256,
            },
          )
        : Promise.resolve(null),
    READINESS_INTERVAL_MS,
    `verify-${current?.launch_sha256 ?? "none"}-${current?.profile_revision ?? 0}`,
  );
  const ready =
    current !== null &&
    verification.data?.verified === true &&
    verification.data.launch_sha256 === current.launch_sha256 &&
    !verification.error;

  const launched = verification.data?.components.some(
    (c) => c.component.endsWith(".runtime") && c.status !== "missing",
  );
  const step =
    !profile || dirty ? 0 : !current ? 1 : ready ? 4 : launched ? 3 : 2;

  const refreshProfiles = profiles.refresh;
  const choose = useCallback((next: Selection) => {
    setSelection(next);
    setDirty(false);
  }, []);
  const onSaved = useCallback(
    (saved: ProfileView, message: string) => {
      setNotice(message);
      choose({ kind: "profile", id: saved.profile_id });
      void refreshProfiles();
    },
    [choose, refreshProfiles],
  );

  async function prepare() {
    if (!profile) return;
    setPreparing(true);
    setPrepareError(undefined);
    try {
      const result = await request<PreparedLaunchView>(
        "POST",
        `/run-profiles/${profile.profile_id}/launch-configuration`,
        { expected_revision: profile.revision },
      );
      setPrepared(result);
      window.setTimeout(() => instructionsHeading.current?.focus(), 0);
    } catch (failure) {
      setPrepared(null);
      setPrepareError(refusal(failure));
      void refreshProfiles();
    } finally {
      setPreparing(false);
    }
  }

  const initial = catalog.data ? firstChoices(catalog.data) : null;

  return (
    <main className="run-setup">
      <h1>Run setup</h1>
      <p className="supporting">
        Prepare a configured run: choose a profile, launch the runtime by hand,
        wait until the backend reports every component ready, then start. Run
        setup approves no mission and never takes off; mission limits are set in
        mission proposal and review.
      </p>
      <ol className="steps" aria-label="Setup steps">
        {STEPS.map((name, index) => (
          <li
            key={name}
            aria-current={index === step ? "step" : undefined}
            className={
              index < step ? "done" : index === step ? "current" : undefined
            }
          >
            <span className="visually-hidden">
              {index < step ? "Done: " : index === step ? "Current: " : ""}
            </span>
            {index + 1}. {name}
          </li>
        ))}
      </ol>

      {notice ? (
        <p className="notice" role="status">
          {notice}
        </p>
      ) : null}

      <section className="panel" aria-labelledby="setup-profile">
        <header className="panel-header">
          <h2 id="setup-profile">1. Profile</h2>
        </header>
        {profiles.error || catalog.error ? (
          <p className="stale" role="alert">
            {describeError(profiles.error ?? catalog.error)}
          </p>
        ) : null}
        <div className="field-row">
          <div className="field">
            <label htmlFor="setup-profile-select">Saved profile</label>
            <select
              id="setup-profile-select"
              value={selection.kind === "profile" ? selection.id : ""}
              disabled={!profiles.data}
              onChange={(event) => {
                setNotice(undefined);
                choose(
                  event.target.value
                    ? { kind: "profile", id: event.target.value }
                    : { kind: "none" },
                );
              }}
            >
              <option value="">
                {profiles.data === undefined
                  ? "Loading profiles…"
                  : profiles.data.length === 0
                    ? "No saved profiles yet"
                    : "Choose a profile…"}
              </option>
              {(profiles.data ?? []).map((p) => (
                <option key={p.profile_id} value={p.profile_id}>
                  {p.name} (revision {p.revision})
                  {p.problems.length > 0 ? " (does not resolve here)" : ""}
                </option>
              ))}
            </select>
          </div>
          <ProfileImport onImported={onSaved} />
        </div>
        <div className="button-row">
          <button
            type="button"
            disabled={!catalog.data || selection.kind === "new"}
            onClick={() => {
              setNotice(undefined);
              choose({ kind: "new" });
            }}
          >
            New profile
          </button>
        </div>

        {profile && profile.problems.length > 0 && !dirty ? (
          <div className="alert" role="status">
            <p>This profile does not resolve on this installation now:</p>
            <ul>
              {profile.problems.map((problem) => (
                <li key={`${problem.path}-${problem.detail}`}>
                  <code>{problem.path}</code> ({problem.code}): {problem.detail}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {selection.kind === "new" && catalog.data ? (
          initial ? (
            <ProfileEditor
              key="new"
              catalog={catalog.data}
              profile={undefined}
              initial={initial}
              onSaved={onSaved}
              onCancel={() => choose({ kind: "none" })}
              onDirtyChange={setDirty}
            />
          ) : (
            <p className="alert" role="alert">
              This installation offers no complete set of choices: it needs a
              registered UAV, a development flood scene, a report monitor and an
              admitted SLAM configuration (see the catalog reasons below).
            </p>
          )
        ) : null}
        {profile && catalog.data ? (
          <ProfileEditor
            key={`${profile.profile_id}-${profile.revision}`}
            catalog={catalog.data}
            profile={profile}
            initial={profile.settings}
            onSaved={onSaved}
            onDirtyChange={setDirty}
          />
        ) : null}
        {selection.kind === "none" ? (
          <p className="supporting">
            Choose a saved profile, create a new one or import a file.
          </p>
        ) : null}
      </section>

      <section className="panel" aria-labelledby="setup-prepare">
        <header className="panel-header">
          <h2 id="setup-prepare">2. Prepare launch</h2>
        </header>
        {!profile ? (
          <p className="supporting">Choose or save a profile first.</p>
        ) : dirty ? (
          <p className="supporting">
            Save or discard your changes to the profile first.
          </p>
        ) : (
          <>
            <p className="supporting">
              The backend resolves "{profile.name}" (revision {profile.revision}
              ) exactly as a run start would and returns the launch commands.
              Preparing starts nothing.
            </p>
            <div className="button-row">
              <button
                type="button"
                className={current ? undefined : "primary"}
                disabled={preparing}
                onClick={() => void prepare()}
              >
                {current ? "Prepare again" : "Prepare launch"}
              </button>
              {current ? (
                <span className="supporting">
                  Prepared {clock(current.prepared_at)} · launch{" "}
                  <code>{shortHash(current.launch_sha256)}</code>
                </span>
              ) : null}
            </div>
            {prepareError ? (
              <p className="error" role="alert">
                Preparing was refused: {prepareError}
              </p>
            ) : null}
            {current ? (
              <>
                <h3>Resolved run settings</h3>
                <ResolvedSettings configuration={current.configuration} />
              </>
            ) : null}
          </>
        )}
      </section>

      <section className="panel" aria-labelledby="setup-launch">
        <header className="panel-header">
          <h2 id="setup-launch" ref={instructionsHeading} tabIndex={-1}>
            3. Launch by hand
          </h2>
        </header>
        {current ? (
          <>
            <p>
              Run these steps in order in a terminal on the simulation machine.
              Replace <code>&lt;R&gt;</code>, <code>&lt;name&gt;</code> and the
              executor token placeholder with your own values. ARGUS launches,
              stops and supervises nothing; the checklist below follows what the
              components report.
            </p>
            <LaunchInstructions prepared={current} />
          </>
        ) : (
          <p className="supporting">
            The launch commands appear here once the launch is prepared.
          </p>
        )}
      </section>

      <ReadinessSection
        prepared={current}
        verification={verification.data ?? undefined}
        updatedAt={verification.updatedAt}
        error={verification.error}
        onCheck={() => void verification.refresh()}
      />

      <StartSection
        key={profile?.profile_id ?? "none"}
        profile={profile}
        prepared={current}
        ready={ready}
        activeRun={activeRun}
        onRefused={() => void verification.refresh()}
        onStarted={onRunStarted}
      />
    </main>
  );
}

const STATUS: Record<ComponentStatusView["status"], [Tone, string]> = {
  ok: ["ok", "OK"],
  mismatch: ["bad", "Mismatch"],
  stale: ["warn", "Stale"],
  missing: ["warn", "Missing"],
  unavailable: ["warn", "Unavailable"],
  not_checked: ["muted", "Not checked yet"],
};

function ReadinessSection({
  prepared,
  verification,
  updatedAt,
  error,
  onCheck,
}: {
  prepared: PreparedLaunchView | null;
  verification: LaunchVerificationView | undefined;
  updatedAt: number | undefined;
  error: unknown;
  onCheck: () => void;
}) {
  const now = useNow();
  const problems = verification?.problems.length ?? 0;
  return (
    <section className="panel" aria-labelledby="setup-readiness">
      <header className="panel-header">
        <h2 id="setup-readiness">4. Readiness</h2>
        {prepared ? (
          <span className="freshness" aria-live="off">
            {updatedAt === undefined && !error
              ? "Checking…"
              : `Checked ${ago(updatedAt, now)} · every ${READINESS_INTERVAL_MS / 1000} s`}
          </span>
        ) : null}
        {prepared ? (
          <div className="panel-actions">
            <button type="button" onClick={onCheck}>
              Check now
            </button>
          </div>
        ) : null}
      </header>
      {!prepared ? (
        <p className="supporting">
          The checklist starts once the launch is prepared.
        </p>
      ) : (
        <>
          {error ? (
            <p className="stale" role="alert">
              The check failed: {refusal(error)}
              {error instanceof ApiError && error.reason === "stale_revision"
                ? " Prepare the launch again."
                : ""}
            </p>
          ) : null}
          {verification ? (
            <>
              <p role="status">
                {verification.verified ? (
                  <Status tone="ok">Ready to start</Status>
                ) : (
                  <Status tone="warn">
                    {`Not ready: ${problems} ${problems === 1 ? "problem" : "problems"}`}
                  </Status>
                )}
              </p>
              <ul className="checklist">
                {verification.components.map((component) => (
                  <ChecklistItem
                    key={component.component}
                    component={component}
                  />
                ))}
              </ul>
            </>
          ) : null}
        </>
      )}
    </section>
  );
}

function ChecklistItem({ component }: { component: ComponentStatusView }) {
  const [tone, text] = STATUS[component.status] ?? ["muted", component.status];
  return (
    <li>
      <div className="checklist-head">
        <span className="checklist-name">
          {componentLabel(component.component)}{" "}
          <code className="supporting">{component.component}</code>
        </span>
        <Status tone={tone}>{text}</Status>
      </div>
      {component.problems.map((problem) => (
        <p key={problem.detail} className="checklist-fix">
          {problem.detail}
        </p>
      ))}
      {component.status === "not_checked" && component.waiting_for ? (
        <p className="checklist-fix supporting">
          Checked once {componentLabel(component.waiting_for)} arrives.
        </p>
      ) : null}
    </li>
  );
}

function StartSection({
  profile,
  prepared,
  ready,
  activeRun,
  onRefused,
  onStarted,
}: {
  profile: ProfileView | undefined;
  prepared: PreparedLaunchView | null;
  ready: boolean;
  activeRun: RunView | undefined;
  onRefused: () => void;
  onStarted: () => void;
}) {
  const request = useApi();
  const [label, setLabel] = useState(profile?.name ?? "");
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string>();
  const refusedRef = useRef<HTMLParagraphElement>(null);
  // Move to the refusal once it is shown, so a keyboard user hears and reads it first.
  useEffect(() => {
    if (refused) refusedRef.current?.focus();
  }, [refused]);

  async function start() {
    if (!prepared) return;
    setBusy(true);
    setRefused(undefined);
    try {
      await request<RunView>("POST", "/runs", {
        label: label.trim() || undefined,
        profile_id: prepared.profile_id,
        profile_revision: prepared.profile_revision,
        launch_sha256: prepared.launch_sha256,
      });
      onStarted();
      window.location.hash = href.home;
    } catch (failure) {
      setRefused(
        failure instanceof ApiError
          ? `The backend refused the start (${failure.reason}): ${failure.message}`
          : describeError(failure),
      );
      onRefused();
    } finally {
      setBusy(false);
    }
  }

  const blocked = activeRun
    ? `A run is already active ("${activeRun.label ?? "Unnamed run"}"). End it from the run bar first.`
    : !prepared
      ? "Prepare the launch first."
      : !ready
        ? "Start is enabled when the backend reports every component OK."
        : undefined;

  return (
    <section className="panel" aria-labelledby="setup-start">
      <header className="panel-header">
        <h2 id="setup-start">5. Start run</h2>
      </header>
      <form
        className="stack"
        onSubmit={(event) => {
          event.preventDefault();
          void start();
        }}
      >
        <div className="field-row">
          <div className="field">
            <label htmlFor="setup-run-label">Run label (optional)</label>
            <input
              id="setup-run-label"
              value={label}
              maxLength={200}
              autoComplete="off"
              onChange={(event) => setLabel(event.target.value)}
            />
          </div>
        </div>
        <p className="supporting">
          Starting records the configured run with its settings fixed. It
          approves no mission and does not take off. The backend checks
          everything again before it starts.
        </p>
        <div className="button-row">
          <button
            type="submit"
            className="primary"
            disabled={busy || blocked !== undefined}
            aria-describedby="setup-start-why"
          >
            {busy ? "Starting…" : "Start run"}
          </button>
          <span id="setup-start-why" className="supporting">
            {blocked}
          </span>
        </div>
      </form>
      {refused ? (
        <p className="error" role="alert" tabIndex={-1} ref={refusedRef}>
          {refused}
        </p>
      ) : null}
    </section>
  );
}
