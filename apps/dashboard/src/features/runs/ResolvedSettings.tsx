import { duration } from "./profileForm";

/**
 * The resolved configuration snapshot the backend builds from a profile (Runs'
 * `resolve_for_run`): shown as returned, never recomputed here.
 */
interface Snapshot {
  profile?: { name?: string; revision?: number; settings_sha256?: string };
  participants?: { uav_id: string; model: string; namespace: string }[];
  scenario?: {
    scene_id?: string;
    variant?: string;
    world_name?: string;
    config_sha256?: string;
  };
  reports?: {
    monitor_id?: string;
    sources?: string[];
    zone_ids?: string[];
    max_age_s?: number;
    monitor_sha256?: string;
  };
  /** `null` for a run with no SLAM (#190). */
  slam?: {
    configuration_id?: string;
    pipeline?: string;
    admission?: { status?: string; issue?: number | null };
    runtime?: { settings_sha256?: string; native_tree?: string };
  } | null;
}

export function shortHash(value: string | undefined | null): string {
  if (!value) return "—";
  const [kind, hex] = value.includes(":") ? value.split(":") : ["", value];
  return `${kind ? `${kind}:` : ""}${hex.slice(0, 12)}…`;
}

export function ResolvedSettings({
  configuration,
}: {
  configuration: Record<string, unknown>;
}) {
  const snapshot = configuration as Snapshot;
  const { profile, scenario, reports, slam } = snapshot;
  return (
    <dl className="facts">
      <div>
        <dt>Profile</dt>
        <dd>
          {profile?.name ?? "—"} (revision {profile?.revision ?? "—"})
        </dd>
      </div>
      <div>
        <dt>UAV</dt>
        <dd>
          {(snapshot.participants ?? [])
            .map((p) => `${p.uav_id} (${p.model}, ${p.namespace})`)
            .join(", ") || "—"}
        </dd>
      </div>
      <div>
        <dt>Flood scene</dt>
        <dd>
          {scenario?.scene_id} / {scenario?.variant}: world{" "}
          <code>{scenario?.world_name}</code>
        </dd>
      </div>
      <div>
        <dt>Reports</dt>
        <dd>
          {reports?.monitor_id}: {(reports?.sources ?? []).join(", ")} ·{" "}
          {(reports?.zone_ids ?? []).join(", ")} ·{" "}
          {reports?.max_age_s ? duration(reports.max_age_s) : "—"} window
        </dd>
      </div>
      <div>
        <dt>SLAM configuration</dt>
        <dd>
          {slam ? (
            <>
              {slam.configuration_id} ({slam.admission?.status ?? "—"}
              {slam.admission?.issue ? `, #${slam.admission.issue}` : ""})
            </>
          ) : (
            "No SLAM: sightings are recorded unplaced"
          )}
        </dd>
      </div>
      {slam ? (
        <div>
          <dt>Pinned SLAM settings</dt>
          <dd>
            <code>{shortHash(slam.runtime?.settings_sha256)}</code>
          </dd>
        </div>
      ) : null}
    </dl>
  );
}
