import type { ReactNode } from "react";
import type { ProblemView } from "../../shared/api/types";

export interface Option {
  value: string;
  label: string;
  available: boolean;
  /** Why the backend does not offer it here; shown beside the field. */
  reason?: string | null;
}

/**
 * A dropdown filled from the backend catalog. Unavailable choices stay visible but disabled,
 * with the backend's reason listed under the field. A current value the catalog does not
 * offer is shown as it is (never silently replaced), and the backend's check names it.
 */
export function ChoiceField({
  id,
  label,
  value,
  options,
  onChange,
  problems,
  hint,
}: {
  id: string;
  label: string;
  value: string;
  options: Option[];
  onChange: (value: string) => void;
  problems?: ProblemView[];
  hint?: ReactNode;
}) {
  const known = options.some((option) => option.value === value);
  const unavailable = options.filter((option) => !option.available);
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select
        id={id}
        value={value}
        aria-describedby={`${id}-notes`}
        aria-invalid={problems && problems.length > 0 ? true : undefined}
        onChange={(event) => onChange(event.target.value)}
      >
        {known ? null : (
          <option value={value} disabled>
            {value} (not offered here)
          </option>
        )}
        {options.map((option) => (
          <option
            key={option.value}
            value={option.value}
            disabled={!option.available}
          >
            {option.available ? option.label : `${option.label} (unavailable)`}
          </option>
        ))}
      </select>
      <div id={`${id}-notes`}>
        {hint ? <p className="hint">{hint}</p> : null}
        {unavailable.length > 0 ? (
          <ul className="unavailable">
            {unavailable.map((option) => (
              <li key={option.value}>
                <span className="unavailable-name">{option.label}</span>:{" "}
                {option.reason ?? "not available"}
              </li>
            ))}
          </ul>
        ) : null}
        <FieldProblems problems={problems} />
      </div>
    </div>
  );
}

/** The backend's problems for one field, each with its code and what is wrong. */
export function FieldProblems({ problems }: { problems?: ProblemView[] }) {
  if (!problems || problems.length === 0) return null;
  return (
    <ul className="field-problems">
      {problems.map((problem) => (
        <li key={`${problem.path}-${problem.code}-${problem.detail}`}>
          <span aria-hidden="true">✕ </span>
          <code>{problem.path}</code> ({problem.code}): {problem.detail}
        </li>
      ))}
    </ul>
  );
}
