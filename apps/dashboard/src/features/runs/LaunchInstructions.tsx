import { useState } from "react";
import type { PreparedLaunchView } from "../../shared/api/types";

const COMPONENT_LABEL: Record<string, string> = {
  configuration: "Prepared configuration",
  scenario: "Flood scene",
  report_monitor: "Report monitor",
  verification: "Verify and start",
};

export function componentLabel(component: string): string {
  if (COMPONENT_LABEL[component]) return COMPONENT_LABEL[component];
  const [uav, part] = component.split(".");
  const parts: Record<string, string> = {
    px4_executor: "PX4 SITL, Gazebo and executor",
    slam: "SLAM adapter",
    fleet: "telemetry (Fleet)",
    runtime: "runtime report",
    executor: "executor (PX4 namespace)",
    scenario: "Gazebo world",
  };
  return part ? `${uav}: ${parts[part] ?? part}` : component;
}

/** The backend's manual launch steps, each copyable. ARGUS runs none of them. */
export function LaunchInstructions({
  prepared,
}: {
  prepared: PreparedLaunchView;
}) {
  return (
    <ol className="instructions">
      {prepared.instructions.map((step, index) => {
        const component = String(step.component ?? `step ${index + 1}`);
        const command =
          typeof step.command === "string" ? step.command : undefined;
        const config =
          step.config !== undefined
            ? JSON.stringify(step.config, null, 2)
            : undefined;
        return (
          <li key={component}>
            <h4>{componentLabel(component)}</h4>
            <p>{String(step.action ?? "")}</p>
            {command ? (
              <CopyBlock text={command} what="command" label={component} />
            ) : null}
            {config ? (
              <CopyBlock text={config} what="monitor file" label={component} />
            ) : null}
          </li>
        );
      })}
    </ol>
  );
}

function CopyBlock({
  text,
  what,
  label,
}: {
  text: string;
  what: string;
  label: string;
}) {
  const [copied, setCopied] = useState<string>();
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied("Copied.");
    } catch {
      setCopied("Copying failed: select the text and copy it by hand.");
    }
  }
  return (
    <div className="copy-block">
      <pre>
        <code>{text}</code>
      </pre>
      <div className="button-row">
        <button
          type="button"
          aria-label={`Copy ${what} (${componentLabel(label)})`}
          onClick={() => void copy()}
        >
          Copy {what}
        </button>
        <span className="supporting" aria-live="polite">
          {copied}
        </span>
      </div>
    </div>
  );
}
