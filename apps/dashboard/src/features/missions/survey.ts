import type {
  SurveyRequest,
  SurveySelection,
  ZoneView,
} from "../../shared/api/types";

/** One line saying which survey pattern a revision flies and with which settings. */
export function describeSurvey(survey: SurveySelection | null | undefined) {
  if (!survey) return "Lawnmower over the whole zone (its reviewed passes)";
  switch (survey.pattern) {
    case "expanding_square":
      return `Expanding square from ${survey.landmark.label} (${survey.landmark.landmark_id}): ${survey.max_legs} legs, ${survey.track_spacing_m} m spacing`;
    case "perimeter_sweep":
      return `Perimeter sweep ${survey.inset_m} m inside the zone boundary`;
    case "sector_search":
      return `Sector search around ${survey.landmark.label} (${survey.landmark.landmark_id}), radius ${survey.radius_m} m`;
    case "corridor_scan":
      return `Corridor scan along ${survey.corridor.label} (${survey.corridor.corridor_id}), ${survey.width_m} m wide`;
  }
}

/** The request that resolves to ``survey`` again, so a modify keeps the reviewed pattern. */
export function requestFor(
  survey: SurveySelection | null | undefined,
): SurveyRequest | null {
  if (!survey) return null;
  switch (survey.pattern) {
    case "expanding_square":
      return {
        pattern: survey.pattern,
        landmark_id: survey.landmark.landmark_id,
        track_spacing_m: survey.track_spacing_m,
        max_legs: survey.max_legs,
      };
    case "perimeter_sweep":
      return { pattern: survey.pattern, inset_m: survey.inset_m };
    case "sector_search":
      return {
        pattern: survey.pattern,
        landmark_id: survey.landmark.landmark_id,
        radius_m: survey.radius_m,
      };
    case "corridor_scan":
      return {
        pattern: survey.pattern,
        corridor_id: survey.corridor.corridor_id,
        width_m: survey.width_m,
      };
  }
}

const SETTING_LABELS: [keyof SurveyRequest, string, string][] = [
  ["landmark_id", "landmark", ""],
  ["corridor_id", "corridor", ""],
  ["track_spacing_m", "spacing", " m"],
  ["max_legs", "legs", ""],
  ["inset_m", "inset", " m"],
  ["radius_m", "radius", " m"],
  ["width_m", "width", " m"],
];

/** A request's pattern and settings, for the Modify form. */
export function describeRequest(request: SurveyRequest) {
  const settings = SETTING_LABELS.filter(
    ([key]) => request[key] !== undefined && request[key] !== null,
  ).map(([key, label, unit]) => `${label} ${request[key]}${unit}`);
  const name = request.pattern.replaceAll("_", " ");
  return settings.length ? `${name}: ${settings.join(", ")}` : name;
}

export type RoutePattern = SurveyRequest["pattern"];
export type SurveyChoice = ZoneView["survey_patterns"][number];
export type SettingName = SurveyChoice["settings"][number]["name"];

export const PATTERN_LABEL: Record<RoutePattern, string> = {
  lawnmower: "Lawnmower over the whole zone",
  expanding_square: "Expanding square",
  perimeter_sweep: "Perimeter sweep",
  sector_search: "Sector search",
  corridor_scan: "Corridor scan",
};

export const SETTING_LABEL: Record<SettingName, [string, string]> = {
  track_spacing_m: ["Track spacing", "m"],
  max_legs: ["Legs", ""],
  inset_m: ["Inset from the boundary", "m"],
  radius_m: ["Radius", "m"],
  width_m: ["Width", "m"],
};

/** Which catalog reference a pattern names (the request fields, as the backend checks them). */
const REFERENCE: Partial<Record<RoutePattern, "landmark" | "corridor">> = {
  expanding_square: "landmark",
  sector_search: "landmark",
  corridor_scan: "corridor",
};

/** A survey pattern being edited: its reference and settings as typed. */
export type SurveyDraft = {
  pattern: Exclude<RoutePattern, "lawnmower">;
  /** The landmark_id or corridor_id; "" for a pattern without one. */
  reference: string;
  settings: Partial<Record<SettingName, string>>;
};

const SETTING_NAMES = Object.keys(SETTING_LABEL) as SettingName[];

/** The draft of ``request``; null for the lawnmower. */
export function surveyDraftOf(
  request: SurveyRequest | null | undefined,
): SurveyDraft | null {
  if (!request || request.pattern === "lawnmower") return null;
  const settings: SurveyDraft["settings"] = {};
  for (const name of SETTING_NAMES) {
    const value = request[name];
    if (value !== undefined && value !== null) settings[name] = String(value);
  }
  return {
    pattern: request.pattern,
    reference: request.landmark_id ?? request.corridor_id ?? "",
    settings,
  };
}

/** The request the backend validates and compiles; an empty setting takes the catalog default. */
export function requestOf(draft: SurveyDraft): SurveyRequest {
  const request: SurveyRequest = { pattern: draft.pattern };
  const kind = REFERENCE[draft.pattern];
  if (kind === "landmark") request.landmark_id = draft.reference;
  if (kind === "corridor") request.corridor_id = draft.reference;
  for (const name of SETTING_NAMES) {
    const value = draft.settings[name]?.trim();
    if (value) request[name] = Number(value);
  }
  return request;
}

/** ``choice`` with the catalog defaults, keeping the previous reference when it still applies. */
export function defaultsFor(
  choice: SurveyChoice,
  zone: ZoneView,
  previous: SurveyDraft | null,
): SurveyDraft | null {
  if (choice.pattern === "lawnmower") return null;
  const ids =
    choice.reference === "landmark"
      ? zone.landmarks.map((m) => m.landmark_id)
      : choice.reference === "corridor"
        ? zone.corridors.map((c) => c.corridor_id)
        : [];
  const keep =
    previous && ids.includes(previous.reference) ? previous.reference : "";
  return {
    pattern: choice.pattern,
    reference: keep || (ids[0] ?? ""),
    settings: Object.fromEntries(
      choice.settings.map((s) => [s.name, String(s.default)]),
    ),
  };
}

export type SurveyField = SettingName | "reference" | "pattern";

/**
 * The survey field a backend refusal names, so the form can show it beside that field.
 * Every survey refusal names its setting, its landmark or corridor, or the pattern the zone
 * does not permit; anything else (limits, stale revision) is not a survey refusal.
 */
export function refusedSurveyField(
  detail: string | undefined,
): SurveyField | undefined {
  if (!detail) return undefined;
  const setting = (
    ["max_legs", "track_spacing_m", "inset_m", "radius_m", "width_m"] as const
  ).find((name) => new RegExp(`\\b${name}\\b`).test(detail));
  if (setting) return setting;
  if (/\b(landmark|corridor)(_id)?\b/.test(detail)) return "reference";
  if (/\bdoes not permit\b|\bno longer fits\b|\bcatalog changed\b/.test(detail))
    return "pattern";
  return undefined;
}
