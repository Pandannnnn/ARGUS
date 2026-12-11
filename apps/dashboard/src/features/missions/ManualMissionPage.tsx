import { useState } from "react";
import { href } from "../../app/route";
import { describeError } from "../../shared/api/client";
import { useApi } from "../../shared/api/context";
import type { MissionView, ReportView, ZoneView } from "../../shared/api/types";
import { usePoll } from "../../shared/poll";
import { Panel, clock } from "../../shared/ui/panel";
import {
  MissionFields,
  draftFrom,
  specFrom,
  type Draft,
} from "./MissionFields";
import { refusedSurveyField } from "./survey";

/** An operator-written mission. It still goes to review and must be approved like any other. */
export function ManualMissionPage({ runId }: { runId: string | undefined }) {
  const request = useApi();
  const zones = usePoll(
    () => request<ZoneView[]>("GET", "/zones"),
    60000,
    "zones",
  );
  const reports = usePoll(
    () =>
      runId
        ? request<ReportView[]>("GET", `/reports?run_id=${runId}`)
        : Promise.resolve([]),
    10000,
    `reports-${runId ?? "none"}`,
  );
  const [draft, setDraft] = useState<Draft>();
  const [cited, setCited] = useState<Set<string>>(new Set());
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const current =
    draft ?? (zones.data ? draftFrom(undefined, zones.data) : undefined);

  async function submit() {
    if (!current) return;
    setBusy(true);
    setError(undefined);
    try {
      const mission = await request<MissionView>("POST", "/missions/manual", {
        ...specFrom(current),
        source_report_ids: [...cited],
        note: note.trim() || undefined,
      });
      window.location.hash = href.mission(mission.mission_id);
    } catch (failure) {
      setError(describeError(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main>
      <p>
        <a href={href.home}>← Back</a>
      </p>
      <h1>New manual mission</h1>
      <p className="supporting">
        ARGUS validates it and computes the route from the zone. It then waits
        for review and approval like an OpenClaw proposal; creating it
        authorizes nothing.
      </p>
      {!runId ? (
        <p className="notice" role="status">
          Start a run first: missions are recorded in the active run.
        </p>
      ) : null}
      <Panel
        id="manual"
        title="Mission"
        updatedAt={zones.updatedAt}
        error={zones.error}
      >
        {current && zones.data ? (
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void submit();
            }}
          >
            <MissionFields
              draft={current}
              zones={zones.data}
              refusal={error}
              onChange={setDraft}
            />
            <fieldset>
              <legend>Source reports (optional)</legend>
              {(reports.data ?? []).length === 0 ? (
                <p className="supporting">No reports in this run.</p>
              ) : (
                (reports.data ?? []).map((report) => (
                  <label className="choice" key={report.report_id}>
                    <input
                      type="checkbox"
                      checked={cited.has(report.report_id)}
                      onChange={(event) => {
                        const next = new Set(cited);
                        if (event.target.checked) next.add(report.report_id);
                        else next.delete(report.report_id);
                        setCited(next);
                      }}
                    />
                    {report.text}{" "}
                    <span className="supporting">
                      ({report.zone_id}, {clock(report.published_at)})
                    </span>
                  </label>
                ))
              )}
            </fieldset>
            <label>
              Note (optional)
              <input
                value={note}
                onChange={(event) => setNote(event.target.value)}
              />
            </label>
            {error && !refusedSurveyField(error) ? (
              <p className="error" role="alert">
                {error}
              </p>
            ) : null}
            <div className="button-row">
              <button
                type="submit"
                className="primary"
                disabled={busy || !runId}
              >
                {busy ? "Creating…" : "Create for review"}
              </button>
            </div>
          </form>
        ) : (
          <p>Loading zones…</p>
        )}
      </Panel>
    </main>
  );
}
