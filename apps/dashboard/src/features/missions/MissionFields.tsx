import type {
  MissionSpec,
  SurveyRequest,
  ZoneView,
} from "../../shared/api/types";
import { SurveyFields } from "./SurveyFields";
import { requestOf, surveyDraftOf, type SurveyDraft } from "./survey";

export type Draft = {
  objective: string;
  zone_id: string;
  uav_id: string;
  limits: {
    min_altitude_m: string;
    max_altitude_m: string;
    max_speed_m_s: string;
    max_duration_sim_s: string;
  };
  interruption_policy: "complete_approved_route" | "return_to_launch";
  /** The survey pattern to fly; null: the zone's lawnmower. */
  survey: SurveyDraft | null;
  /** On Modify, the pattern of the revision under review (null: its lawnmower), kept by
   * default; undefined for a new mission or after the zone changes. */
  kept?: SurveyRequest | null;
};

export function draftFrom(
  spec: Partial<MissionSpec> | undefined,
  zones: ZoneView[],
): Draft {
  const zone = zones.find((z) => z.zone_id === spec?.zone_id) ?? zones[0];
  const limits = spec?.limits ?? zone?.caps;
  return {
    objective: spec?.objective ?? "",
    zone_id: zone?.zone_id ?? "",
    uav_id: spec?.uav_ids?.[0] ?? zone?.uav_ids[0] ?? "",
    limits: {
      min_altitude_m: String(limits?.min_altitude_m ?? ""),
      max_altitude_m: String(limits?.max_altitude_m ?? ""),
      max_speed_m_s: String(limits?.max_speed_m_s ?? ""),
      max_duration_sim_s: String(limits?.max_duration_sim_s ?? ""),
    },
    interruption_policy: spec?.interruption_policy ?? "complete_approved_route",
    survey: surveyDraftOf(spec?.survey),
  };
}

export function specFrom(draft: Draft): MissionSpec {
  return {
    objective: draft.objective.trim(),
    zone_id: draft.zone_id,
    uav_ids: [draft.uav_id],
    task_classes: ["zone_survey"],
    limits: {
      min_altitude_m: Number(draft.limits.min_altitude_m),
      max_altitude_m: Number(draft.limits.max_altitude_m),
      max_speed_m_s: Number(draft.limits.max_speed_m_s),
      max_duration_sim_s: Number(draft.limits.max_duration_sim_s),
    },
    interruption_policy: draft.interruption_policy,
    ...(draft.survey ? { survey: requestOf(draft.survey) } : {}),
  };
}

const LIMIT_FIELDS: [keyof Draft["limits"], string, string][] = [
  ["min_altitude_m", "Minimum altitude", "m"],
  ["max_altitude_m", "Maximum altitude", "m"],
  ["max_speed_m_s", "Maximum speed", "m/s"],
  ["max_duration_sim_s", "Maximum duration", "s (simulated)"],
];

/** The mission fields an operator may set; the backend validates and compiles the route. */
export function MissionFields({
  draft,
  zones,
  refusal,
  onChange,
}: {
  draft: Draft;
  zones: ZoneView[];
  /** The backend's last refusal; the survey picker shows it when it names a survey field. */
  refusal?: string;
  onChange: (draft: Draft) => void;
}) {
  const zone = zones.find((z) => z.zone_id === draft.zone_id);
  return (
    <div className="stack">
      <label>
        Objective
        <input
          required
          maxLength={500}
          value={draft.objective}
          onChange={(event) =>
            onChange({ ...draft, objective: event.target.value })
          }
        />
      </label>
      <div className="field-row">
        <label>
          Zone
          <select
            value={draft.zone_id}
            onChange={(event) => {
              const next = zones.find((z) => z.zone_id === event.target.value);
              onChange({
                ...draftFrom({ zone_id: next?.zone_id }, zones),
                objective: draft.objective,
              });
            }}
          >
            {zones.map((z) => (
              <option key={z.zone_id} value={z.zone_id}>
                {z.zone_id}
                {z.scenario_verified ? "" : " (not scene-verified)"}
              </option>
            ))}
          </select>
        </label>
        <label>
          UAV
          <select
            value={draft.uav_id}
            onChange={(event) =>
              onChange({ ...draft, uav_id: event.target.value })
            }
          >
            {(zone?.uav_ids ?? []).map((uav) => (
              <option key={uav} value={uav}>
                {uav}
              </option>
            ))}
          </select>
        </label>
      </div>
      <fieldset>
        <legend>
          Limits{" "}
          {zone ? (
            <span className="supporting">
              (zone caps: {zone.caps.min_altitude_m}–{zone.caps.max_altitude_m}{" "}
              m, {zone.caps.max_speed_m_s} m/s, {zone.caps.max_duration_sim_s}{" "}
              s; route flies at {zone.route_altitude_m} m,{" "}
              {zone.route_cruise_speed_m_s} m/s)
            </span>
          ) : null}
        </legend>
        <div className="field-row">
          {LIMIT_FIELDS.map(([key, label, unit]) => (
            <label key={key}>
              {label} ({unit})
              <input
                type="number"
                inputMode="decimal"
                step="any"
                min={0}
                required
                value={draft.limits[key]}
                onChange={(event) =>
                  onChange({
                    ...draft,
                    limits: { ...draft.limits, [key]: event.target.value },
                  })
                }
              />
            </label>
          ))}
        </div>
      </fieldset>
      {zone ? (
        <SurveyFields
          zone={zone}
          survey={draft.survey}
          kept={draft.kept}
          refusal={refusal}
          onChange={(survey) => onChange({ ...draft, survey })}
        />
      ) : null}
      <fieldset>
        <legend>If the ground link is lost</legend>
        <label className="choice">
          <input
            type="radio"
            name="interruption_policy"
            checked={draft.interruption_policy === "complete_approved_route"}
            onChange={() =>
              onChange({
                ...draft,
                interruption_policy: "complete_approved_route",
              })
            }
          />
          Finish the approved route
        </label>
        <label className="choice">
          <input
            type="radio"
            name="interruption_policy"
            checked={draft.interruption_policy === "return_to_launch"}
            onChange={() =>
              onChange({ ...draft, interruption_policy: "return_to_launch" })
            }
          />
          Return to launch
        </label>
      </fieldset>
    </div>
  );
}
