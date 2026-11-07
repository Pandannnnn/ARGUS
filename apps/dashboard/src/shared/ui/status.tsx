/** Status is always text plus a symbol, never colour alone. */
export type Tone = "ok" | "info" | "warn" | "bad" | "muted";

const SYMBOL: Record<Tone, string> = {
  ok: "●",
  info: "◆",
  warn: "▲",
  bad: "✕",
  muted: "○",
};

export function Status({ tone, children }: { tone: Tone; children: string }) {
  return (
    <span className={`status status-${tone}`}>
      <span aria-hidden="true">{SYMBOL[tone]}</span> {children}
    </span>
  );
}

export const MISSION_STATUS: Record<string, [Tone, string]> = {
  pending_review: ["info", "Needs review"],
  deferred: ["muted", "Deferred"],
  rejected: ["muted", "Rejected"],
  approved: ["ok", "Approved"],
  dispatched: ["info", "Dispatched"],
  completed: ["ok", "Completed"],
};

export const EXECUTION_STATE: Record<string, [Tone, string]> = {
  queued: ["info", "Queued"],
  received: ["info", "Received by UAV"],
  started: ["ok", "Flying"],
  completed: ["ok", "Completed"],
  failed: ["bad", "Failed"],
  aborted: ["warn", "Aborted"],
  uncertain: ["bad", "Uncertain"],
};

export const AVAILABILITY: Record<string, [Tone, string]> = {
  available: ["ok", "Available"],
  busy: ["info", "Busy"],
  unavailable: ["warn", "Unavailable"],
};

export const ANALYSIS_STATUS: Record<string, [Tone, string]> = {
  running: ["info", "Analyzing"],
  proposed: ["ok", "Proposed"],
  no_proposal: ["muted", "No proposal"],
  failed: ["bad", "Failed"],
};

export function labelled(table: Record<string, [Tone, string]>, value: string) {
  const [tone, text] = table[value] ?? ["muted", value];
  return <Status tone={tone}>{text}</Status>;
}
