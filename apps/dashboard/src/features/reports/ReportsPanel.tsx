import { useState } from "react";
import { useApi } from "../../shared/api/context";
import type { ReportRejectionView, ReportView } from "../../shared/api/types";
import { usePoll } from "../../shared/poll";
import { Panel, clock } from "../../shared/ui/panel";

const SHOWN = 8;

export function ReportsPanel({ runId }: { runId: string | undefined }) {
  const request = useApi();
  const [rejections, setRejections] = useState(false);
  const reports = usePoll(
    () =>
      runId
        ? request<ReportView[]>("GET", `/reports?run_id=${runId}`)
        : Promise.resolve([]),
    5000,
    `reports-${runId ?? "none"}`,
  );
  const refused = usePoll(
    () =>
      runId && rejections
        ? request<ReportRejectionView[]>(
            "GET",
            `/reports/rejections?run_id=${runId}`,
          )
        : Promise.resolve([]),
    10000,
    `rejections-${runId ?? "none"}-${rejections}`,
  );
  const list = reports.data ?? [];
  return (
    <Panel
      id="reports"
      title={`Reports${reports.data ? ` (${list.length})` : ""}`}
      updatedAt={reports.updatedAt}
      error={reports.error}
      actions={
        <button
          type="button"
          aria-pressed={rejections}
          onClick={() => setRejections(!rejections)}
        >
          {rejections ? "Hide rejected items" : "Show rejected items"}
        </button>
      }
    >
      {reports.data && list.length === 0 ? (
        <p className="supporting">No reports accepted in this run yet.</p>
      ) : (
        <ul className="reports">
          {list.slice(0, SHOWN).map((report) => (
            <li key={report.report_id}>
              <p>{report.text}</p>
              <p className="provenance">
                {report.zone_id} · {report.source_id} · published{" "}
                {clock(report.published_at)}
              </p>
            </li>
          ))}
        </ul>
      )}
      {list.length > SHOWN ? (
        <p className="supporting">
          {list.length - SHOWN} older report(s) not shown.
        </p>
      ) : null}
      {rejections ? (
        <>
          <h3>Rejected feed items</h3>
          {(refused.data ?? []).length === 0 ? (
            <p className="supporting">None.</p>
          ) : (
            <ul>
              {(refused.data ?? []).map((item) => (
                <li key={item.rejection_id}>
                  <strong>{item.reason.replaceAll("_", " ")}</strong>:{" "}
                  {item.detail}{" "}
                  <span className="supporting">
                    (line {item.line_number}, {clock(item.rejected_at)})
                  </span>
                </li>
              ))}
            </ul>
          )}
        </>
      ) : null}
    </Panel>
  );
}
