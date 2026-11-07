import { useState } from "react";
import { href } from "../../app/route";
import { describeError } from "../../shared/api/client";
import { useApi } from "../../shared/api/context";
import type { AgentStatus, AnalysisView } from "../../shared/api/types";
import { usePoll } from "../../shared/poll";
import { Panel, clock } from "../../shared/ui/panel";
import { ANALYSIS_STATUS, labelled } from "../../shared/ui/status";

export function AnalysesPanel({
  runId,
  activeRun,
  agent,
}: {
  runId: string | undefined;
  activeRun: boolean;
  agent: AgentStatus | undefined;
}) {
  const request = useApi();
  const [error, setError] = useState<string>();
  const [requested, setRequested] = useState(false);
  const analyses = usePoll(
    () =>
      runId
        ? request<AnalysisView[]>("GET", `/agent/analyses?run_id=${runId}`)
        : Promise.resolve([]),
    5000,
    `analyses-${runId ?? "none"}`,
  );
  const canAnalyze = Boolean(agent?.configured && activeRun && !agent.busy);

  async function analyze() {
    setError(undefined);
    try {
      await request("POST", "/agent/analyze");
      setRequested(true);
      window.setTimeout(() => setRequested(false), 5000);
      void analyses.refresh();
    } catch (failure) {
      setError(describeError(failure));
    }
  }

  return (
    <Panel
      id="analyses"
      title="OpenClaw analyses"
      updatedAt={analyses.updatedAt}
      error={analyses.error}
      actions={
        <button
          type="button"
          onClick={() => void analyze()}
          disabled={!canAnalyze}
        >
          Analyze now
        </button>
      }
    >
      {requested ? (
        <p className="notice" role="status">
          Analysis requested; it appears here when OpenClaw answers.
        </p>
      ) : null}
      {error ? (
        <p className="error" role="alert">
          {error}
        </p>
      ) : null}
      {(analyses.data ?? []).length === 0 ? (
        <p className="supporting">
          {agent && !agent.configured
            ? "OpenClaw is not configured on this backend."
            : "No analyses in this run yet. New reports are analyzed automatically about 30 s after they arrive."}
        </p>
      ) : (
        <ul className="analyses">
          {(analyses.data ?? []).slice(0, 6).map((analysis) => (
            <li key={analysis.analysis_id}>
              {labelled(ANALYSIS_STATUS, analysis.status)}{" "}
              <span className="supporting">
                {clock(analysis.started_at)} · {analysis.trigger} ·{" "}
                {analysis.report_ids.length} report(s) · {analysis.model}
              </span>
              {analysis.mission_id ? (
                <>
                  {" "}
                  ·{" "}
                  <a href={href.mission(analysis.mission_id)}>open proposal</a>
                </>
              ) : null}
              {analysis.reason ? (
                <p className="analysis-reason">
                  {analysis.failure_kind
                    ? `${analysis.failure_kind.replaceAll("_", " ")}: `
                    : ""}
                  {analysis.reason}
                </p>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
