import { useApi } from "../../shared/api/context";
import type {
  RunConfigurationView,
  RunRuntimeView,
  RunView,
} from "../../shared/api/types";
import { usePoll } from "../../shared/poll";
import { Panel, clock } from "../../shared/ui/panel";
import { Status } from "../../shared/ui/status";
import { ResolvedSettings, shortHash } from "./ResolvedSettings";

/**
 * A configured run's settings, frozen when it started, and (while it is active) whether the
 * running components still match them. Drift is recorded by the backend, never hidden here.
 */
export function RunConfigurationPanel({ run }: { run: RunView }) {
  const request = useApi();
  const active = run.status === "active";
  const configuration = usePoll(
    () =>
      request<RunConfigurationView>("GET", `/runs/${run.run_id}/configuration`),
    60_000,
    `configuration-${run.run_id}`,
  );
  const runtime = usePoll(
    () =>
      active
        ? request<RunRuntimeView>("GET", `/runs/${run.run_id}/runtime`)
        : Promise.resolve(null),
    5000,
    `runtime-${run.run_id}-${active}`,
  );
  const view = configuration.data;
  return (
    <Panel
      id="run-configuration"
      title="Run configuration (fixed at start)"
      updatedAt={configuration.updatedAt}
      error={configuration.error}
    >
      {view ? (
        <>
          <p className="supporting">
            Resolved at {clock(view.resolved_at)} · configuration{" "}
            <code>{shortHash(view.configuration_sha256)}</code>. Editing the
            profile later does not change this run.
          </p>
          <ResolvedSettings configuration={view.configuration} />
        </>
      ) : null}
      {active && runtime.data ? (
        runtime.data.matches ? (
          <p>
            <Status tone="ok">Runtime matches</Status>{" "}
            <span className="supporting">
              checked {clock(runtime.data.checked_at)}
            </span>
          </p>
        ) : (
          <div className="alert" role="status">
            <p>
              <Status tone="warn">Runtime drift</Status> The running components
              no longer match this run's configuration. The change is recorded
              in the run.
            </p>
            <ul>
              {runtime.data.problems.map((problem) => (
                <li key={`${problem.component}-${problem.detail}`}>
                  <code>{problem.component}</code> ({problem.code}):{" "}
                  {problem.detail}
                </li>
              ))}
            </ul>
          </div>
        )
      ) : null}
    </Panel>
  );
}
