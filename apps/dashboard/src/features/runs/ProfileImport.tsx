import { useId, useRef, useState } from "react";
import { useApi } from "../../shared/api/context";
import type {
  ProblemView,
  ProfileCheck,
  ProfileView,
} from "../../shared/api/types";
import { FieldProblems } from "./ChoiceField";
import { refusal } from "./ProfileEditor";

function readText(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.addEventListener("load", () => resolve(String(reader.result)));
    reader.addEventListener("error", () =>
      reject(reader.error ?? new Error("unreadable")),
    );
    reader.readAsText(file);
  });
}

/**
 * Import an exported profile file. The backend checks it first and lists every problem by
 * field; a file that passes is saved as a new, separate profile (never over another one).
 */
export function ProfileImport({
  onImported,
}: {
  onImported: (profile: ProfileView, message: string) => void;
}) {
  const request = useApi();
  const inputId = useId();
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [file, setFile] = useState<string>();
  const [problems, setProblems] = useState<ProblemView[]>([]);
  const [error, setError] = useState<string>();

  async function upload(chosen: File) {
    setBusy(true);
    setFile(chosen.name);
    setProblems([]);
    setError(undefined);
    try {
      let body: unknown;
      try {
        body = JSON.parse(await readText(chosen));
      } catch (failure) {
        setError(
          `${chosen.name} is not a JSON file: ${failure instanceof Error ? failure.message : "unreadable"}`,
        );
        return;
      }
      const check = await request<ProfileCheck>(
        "POST",
        "/run-profiles/check",
        body,
      );
      if (!check.valid) {
        setProblems(check.problems);
        return;
      }
      const imported = await request<ProfileView>(
        "POST",
        "/run-profiles/import",
        body,
      );
      onImported(
        imported,
        `Imported ${chosen.name} as a new profile, "${imported.name}".`,
      );
      setFile(undefined);
    } catch (failure) {
      setError(refusal(failure));
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }

  return (
    <div className="field">
      <label htmlFor={inputId}>Import a profile file (JSON)</label>
      <input
        id={inputId}
        ref={input}
        type="file"
        accept=".json,application/json"
        disabled={busy}
        aria-describedby={`${inputId}-notes`}
        onChange={(event) => {
          const chosen = event.target.files?.[0];
          if (chosen) void upload(chosen);
        }}
      />
      <div id={`${inputId}-notes`} aria-live="polite">
        <p className="hint">
          An import is always saved as a new profile; nothing is overwritten.
        </p>
        {busy ? <p className="supporting">Checking {file}…</p> : null}
        {problems.length > 0 ? (
          <div className="error" role="alert">
            <p>
              {file} was not imported. The backend found{" "}
              {problems.length === 1
                ? "a problem"
                : `${problems.length} problems`}
              :
            </p>
            <FieldProblems problems={problems} />
          </div>
        ) : null}
        {error ? (
          <p className="error" role="alert">
            {error}
          </p>
        ) : null}
      </div>
    </div>
  );
}
