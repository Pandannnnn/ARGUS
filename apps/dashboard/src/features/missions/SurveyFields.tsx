import { useId } from "react";
import type { SurveyRequest, ZoneView } from "../../shared/api/types";
import {
  PATTERN_LABEL,
  SETTING_LABEL,
  defaultsFor,
  describeRequest,
  refusedSurveyField,
  requestOf,
  surveyDraftOf,
  type RoutePattern,
  type SurveyDraft,
  type SurveyField,
} from "./survey";

/**
 * The survey pattern picker (MIS-PAT02): only the patterns, landmarks and corridors the zone's
 * catalog permits, each setting bounded by it and starting at its default. The backend checks
 * the choice again and compiles the route; nothing here draws or edits waypoints.
 */
export function SurveyFields({
  zone,
  survey,
  kept,
  refusal,
  onChange,
}: {
  zone: ZoneView;
  survey: SurveyDraft | null;
  /** The pattern of the revision being modified; undefined when there is none (a new mission). */
  kept: SurveyRequest | null | undefined;
  /** The backend's last refusal; shown here when it names a survey field. */
  refusal: string | undefined;
  onChange: (survey: SurveyDraft | null) => void;
}) {
  const id = useId();
  const pattern: RoutePattern = survey?.pattern ?? "lawnmower";
  const choice = zone.survey_patterns.find((c) => c.pattern === pattern);
  const refused = refusedSurveyField(refusal);
  const shownFields: SurveyField[] = [
    "pattern",
    ...(choice?.reference ? (["reference"] as const) : []),
    ...(choice?.settings.map((s) => s.name) ?? []),
  ];
  // A refusal about a field no longer on screen is shown under the pattern.
  const refusedAt =
    refused && shownFields.includes(refused) ? refused : refused && "pattern";
  const refusalId = `${id}-refusal`;
  const refusalFor = (field: SurveyField) =>
    refusedAt === field ? (
      <p className="error" role="alert" id={refusalId}>
        {refusal}
      </p>
    ) : null;
  const invalid = (field: SurveyField) =>
    refusedAt === field
      ? { "aria-invalid": true as const, "aria-describedby": refusalId }
      : {};
  const keptPattern = kept?.pattern ?? "lawnmower";
  const keptDraft = kept === undefined ? undefined : surveyDraftOf(kept);
  const changed =
    kept !== undefined &&
    JSON.stringify(survey ? requestOf(survey) : null) !==
      JSON.stringify(keptDraft ? requestOf(keptDraft) : null);

  function choose(next: RoutePattern) {
    if (kept !== undefined && next === keptPattern) {
      onChange(keptDraft ?? null);
      return;
    }
    const target = zone.survey_patterns.find((c) => c.pattern === next);
    onChange(target ? defaultsFor(target, zone, survey) : null);
  }

  const references =
    choice?.reference === "landmark"
      ? zone.landmarks.map((m) => ({ id: m.landmark_id, label: m.label }))
      : choice?.reference === "corridor"
        ? zone.corridors.map((c) => ({ id: c.corridor_id, label: c.label }))
        : [];

  return (
    <fieldset className="survey-fields">
      <legend>Survey pattern</legend>
      {kept !== undefined ? (
        <p className="supporting">
          The revision under review flies:{" "}
          {kept ? describeRequest(kept) : "the zone's lawnmower"}.
          {changed ? " Saving changes it." : " Kept unless you choose another."}
        </p>
      ) : null}
      <label>
        Pattern
        <select
          value={pattern}
          onChange={(event) => choose(event.target.value as RoutePattern)}
          {...invalid("pattern")}
        >
          {zone.survey_patterns.map((c) => (
            <option key={c.pattern} value={c.pattern}>
              {PATTERN_LABEL[c.pattern]}
            </option>
          ))}
          {choice ? null : (
            <option value={pattern}>
              {PATTERN_LABEL[pattern]} (not permitted by {zone.zone_id})
            </option>
          )}
        </select>
      </label>
      {refusalFor("pattern")}
      {survey && choice?.reference ? (
        <>
          <label>
            {choice.reference === "landmark" ? "Landmark" : "Corridor"}
            <select
              value={survey.reference}
              onChange={(event) =>
                onChange({ ...survey, reference: event.target.value })
              }
              {...invalid("reference")}
            >
              {references.some((r) => r.id === survey.reference) ? null : (
                <option value={survey.reference}>
                  {survey.reference} (not in {zone.zone_id}&apos;s catalog)
                </option>
              )}
              {references.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.label} ({r.id})
                </option>
              ))}
            </select>
          </label>
          {refusalFor("reference")}
        </>
      ) : null}
      {survey && choice?.settings.length ? (
        <div className="field-row">
          {choice.settings.map((setting) => {
            const [label, unit] = SETTING_LABEL[setting.name];
            const suffix = unit ? ` ${unit}` : "";
            const boundsId = `${id}-${setting.name}-bounds`;
            const describedBy =
              refusedAt === setting.name
                ? `${boundsId} ${refusalId}`
                : boundsId;
            return (
              <div key={setting.name}>
                <label>
                  {label}
                  {unit ? ` (${unit})` : ""}
                  <input
                    type="number"
                    inputMode={setting.integer ? "numeric" : "decimal"}
                    step={setting.integer ? 1 : "any"}
                    min={setting.min}
                    max={setting.max}
                    required
                    value={survey.settings[setting.name] ?? ""}
                    aria-invalid={refusedAt === setting.name || undefined}
                    aria-describedby={describedBy}
                    onChange={(event) =>
                      onChange({
                        ...survey,
                        settings: {
                          ...survey.settings,
                          [setting.name]: event.target.value,
                        },
                      })
                    }
                  />
                </label>
                <span className="provenance" id={boundsId}>
                  {setting.min}–{setting.max}
                  {suffix}, default {setting.default}
                  {suffix}
                </span>
                {refusalFor(setting.name)}
              </div>
            );
          })}
        </div>
      ) : null}
      {choice?.laps ? (
        <p className="supporting">
          {zone.zone_id}&apos;s catalog flies this loop {choice.laps} times.
        </p>
      ) : null}
      <p className="supporting">
        The backend checks the choice against {zone.zone_id}&apos;s catalog and
        compiles the route; you review that route on the new revision before
        approving it.
      </p>
      {survey ? (
        <div className="button-row">
          <button
            type="button"
            onClick={() =>
              choice && onChange(defaultsFor(choice, zone, survey))
            }
          >
            Use the catalog defaults
          </button>
        </div>
      ) : null}
    </fieldset>
  );
}
