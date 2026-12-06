import type { SurveyRequest, SurveySelection } from "../../shared/api/types";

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
