/**
 * Run profile form helpers. They only shape what the operator picked into the backend's
 * document and route the backend's problems to the field they name; whether a choice is
 * valid is always the backend's answer (catalog, `/run-profiles/check`, save, import).
 */
import type {
  ProblemView,
  ProfileDocument,
  ProfileSettings,
  RunProfileCatalog,
} from "../../shared/api/types";

/** The catalog's "No SLAM" choice (#190); a profile saves it as `"slam": null`. */
export const NO_SLAM_PIPELINE = "none";
/** The SLAM dropdown's value for "No SLAM" (a configuration ID is never empty). */
export const NO_SLAM = "";

/** The form fields a backend problem path can point at. */
export type Field =
  | "name"
  | "mode"
  | "uavs"
  | "scene"
  | "variant"
  | "monitor"
  | "sources"
  | "zones"
  | "window"
  | "slam"
  | "other";

const FIELD_OF: [RegExp, Field][] = [
  [/^name$/, "name"],
  [/^mode$/, "mode"],
  [/^uav_ids/, "uavs"],
  [/^scenario\.variant/, "variant"],
  [/^scenario/, "scene"],
  [/^reports\.sources/, "sources"],
  [/^reports\.zone_ids/, "zones"],
  [/^reports\.max_age_s/, "window"],
  [/^reports/, "monitor"],
  [/^slam/, "slam"],
];

/** Which field a problem belongs to (`settings.` paths come from document schema checks). */
export function fieldOf(path: string): Field {
  const local = path.replace(/^settings\./, "");
  return FIELD_OF.find(([pattern]) => pattern.test(local))?.[1] ?? "other";
}

export function problemsByField(
  problems: ProblemView[],
): Partial<Record<Field, ProblemView[]>> {
  const grouped: Partial<Record<Field, ProblemView[]>> = {};
  for (const problem of problems) {
    (grouped[fieldOf(problem.path)] ??= []).push(problem);
  }
  return grouped;
}

/**
 * A starting point for a new profile: the first offered choice of each kind, and no SLAM
 * (the default for new profiles, #190).
 */
export function firstChoices(
  catalog: RunProfileCatalog,
): ProfileSettings | null {
  const uav = catalog.uavs.find((choice) => choice.available);
  const scene = catalog.scenes.find((choice) => choice.available);
  const variant = scene?.variants.find((choice) => choice.available);
  const monitor = catalog.monitors.find((choice) => choice.available);
  if (!uav || !scene || !variant || !monitor) return null;
  return {
    mode: "interactive",
    uav_ids: [uav.uav_id],
    scenario: { scene_id: scene.scene_id, variant: variant.variant },
    reports: { monitor_id: monitor.monitor_id },
    slam: null,
  };
}

export function document(
  name: string,
  settings: ProfileSettings,
): ProfileDocument {
  return { format: "argus-run-profile", schema_version: 1, name, settings };
}

/** Settings compare by content, as the backend's settings hash does (key order aside). */
export function sameSettings(a: ProfileSettings, b: ProfileSettings): boolean {
  return canonical(a) === canonical(b);
}

function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value && typeof value === "object")
    return `{${Object.entries(value)
      .filter(([, item]) => item !== undefined && item !== null)
      .toSorted(([a], [b]) => a.localeCompare(b))
      .map(([key, item]) => `${JSON.stringify(key)}:${canonical(item)}`)
      .join(",")}}`;
  return JSON.stringify(value);
}

/** "6 h", "30 min", "90 s". */
export function duration(seconds: number): string {
  if (seconds % 3600 === 0) return `${seconds / 3600} h`;
  if (seconds % 60 === 0) return `${seconds / 60} min`;
  return `${seconds} s`;
}

/** Offer a JSON document as a file download. */
export function downloadJson(body: unknown, filename: string): void {
  const blob = new Blob([JSON.stringify(body, null, 2)], {
    type: "application/json",
  });
  const link = window.document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = filename;
  link.click();
  URL.revokeObjectURL(link.href);
}

export function slug(name: string): string {
  return (
    name
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "") || "profile"
  );
}
