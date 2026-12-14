import { useEffect, useId, useState } from "react";
import { ApiError, describeError } from "../../shared/api/client";
import { useApi } from "../../shared/api/context";
import type {
  ProblemView,
  ProfileCheck,
  ProfileDocument,
  ProfileSettings,
  ProfileView,
  RunProfileCatalog,
} from "../../shared/api/types";
import { ChoiceField, FieldProblems, type Option } from "./ChoiceField";
import {
  document,
  downloadJson,
  duration,
  NO_SLAM,
  NO_SLAM_PIPELINE,
  problemsByField,
  sameSettings,
  slug,
} from "./profileForm";

const MODE_LABEL: Record<string, string> = {
  interactive: "Interactive (live simulation)",
  replay: "Replay of recorded evidence",
};

/** The backend's refusal as a sentence; its detail names what to change. */
export function refusal(error: unknown): string {
  if (error instanceof ApiError)
    return `${error.message} (${error.reason}, HTTP ${error.status})`;
  return describeError(error);
}

/**
 * Edit one profile (or a new one). Every dropdown comes from the backend catalog; every
 * problem shown comes from the backend's check of the draft. There are no free-text paths
 * and no tuning: technical parameters live in the pinned files a SLAM configuration names.
 * "No SLAM" (#190) saves `"slam": null`.
 */
export function ProfileEditor({
  catalog,
  profile,
  initial,
  onSaved,
  onCancel,
  onDirtyChange,
}: {
  catalog: RunProfileCatalog;
  /** The saved profile; undefined for a new one. */
  profile: ProfileView | undefined;
  initial: ProfileSettings;
  onSaved: (profile: ProfileView, message: string) => void;
  onCancel?: () => void;
  onDirtyChange: (dirty: boolean) => void;
}) {
  const request = useApi();
  const prefix = useId();
  const [draft, setDraft] = useState<ProfileSettings>(initial);
  const [name, setName] = useState(profile?.name ?? "");
  const [problems, setProblems] = useState<ProblemView[]>(
    profile?.problems ?? [],
  );
  const [checkError, setCheckError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const dirty = profile === undefined || !sameSettings(draft, profile.settings);

  useEffect(() => onDirtyChange(dirty), [dirty, onDirtyChange]);

  // The backend checks every draft (debounced); its answer is the only validity shown.
  const checkName = profile ? profile.name : name.trim();
  useEffect(() => {
    let current = true;
    const timer = window.setTimeout(() => {
      request<ProfileCheck>(
        "POST",
        "/run-profiles/check",
        document(checkName, draft),
      ).then(
        (result) => {
          if (!current) return;
          setProblems(result.problems);
          setCheckError(undefined);
        },
        (failure: unknown) => {
          if (current) setCheckError(describeError(failure));
        },
      );
    }, 300);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [request, draft, checkName]);

  const byField = problemsByField(problems);
  const id = (field: string) => `${prefix}-${field}`;

  async function act(work: () => Promise<void>) {
    setBusy(true);
    setError(undefined);
    try {
      await work();
    } catch (failure) {
      setError(refusal(failure));
    } finally {
      setBusy(false);
    }
  }

  const save = () =>
    act(async () => {
      if (profile) {
        const saved = await request<ProfileView>(
          "PUT",
          `/run-profiles/${profile.profile_id}/settings`,
          { expected_revision: profile.revision, settings: draft },
        );
        onSaved(saved, `Saved "${saved.name}" as revision ${saved.revision}.`);
      } else {
        const saved = await request<ProfileView>("POST", "/run-profiles", {
          name: name.trim(),
          settings: draft,
        });
        onSaved(saved, `Created profile "${saved.name}".`);
      }
    });

  // --- the choices, from the catalog only ---------------------------------------------------
  const scene = catalog.scenes.find(
    (choice) => choice.scene_id === draft.scenario.scene_id,
  );
  const monitor = catalog.monitors.find(
    (choice) => choice.monitor_id === draft.reports.monitor_id,
  );
  const modes: Option[] = catalog.modes.map((choice) => ({
    value: choice.mode,
    label: MODE_LABEL[choice.mode] ?? choice.mode,
    available: choice.available,
    reason: choice.reason,
  }));
  const sizes: Option[] = catalog.fleet_sizes.map((choice) => ({
    value: String(choice.count),
    label: choice.count === 1 ? "1 UAV" : `${choice.count} UAVs`,
    available: choice.available,
    reason: choice.reason,
  }));
  const uavs: Option[] = catalog.uavs.map((choice) => ({
    value: choice.uav_id,
    label: `${choice.uav_id} (${choice.model}, namespace ${choice.namespace})`,
    available: choice.available,
    reason: choice.reason,
  }));
  const scenes: Option[] = catalog.scenes.map((choice) => ({
    value: choice.scene_id,
    label: `${choice.scene_id}${choice.split ? ` (${choice.split})` : ""}`,
    available: choice.available,
    reason: choice.reason,
  }));
  const variants: Option[] = (scene?.variants ?? []).map((choice) => ({
    value: choice.variant,
    label: choice.variant.replace("_", " "),
    available: choice.available,
    reason: choice.reason,
  }));
  const monitors: Option[] = catalog.monitors.map((choice) => ({
    value: choice.monitor_id,
    label: choice.monitor_id,
    available: choice.available,
    reason: choice.reason,
  }));
  const slams: Option[] = catalog.slam.map((choice) =>
    choice.pipeline === NO_SLAM_PIPELINE
      ? {
          value: NO_SLAM,
          label: choice.label,
          available: choice.available,
          reason: choice.reason,
        }
      : {
          value: choice.configuration_id ?? `pipeline:${choice.pipeline}`,
          label: choice.configuration_id
            ? `${choice.label} (${choice.configuration_id})`
            : choice.label,
          available: choice.available && choice.configuration_id !== null,
          reason: choice.reason,
        },
  );
  const windowValue = draft.reports.max_age_s ?? null;
  const windows: Option[] = [
    {
      value: "",
      label: monitor?.max_age_s
        ? `The monitor's window (${duration(monitor.max_age_s)})`
        : "The monitor's window",
      available: true,
    },
    ...(monitor?.window_options_s ?? []).map((seconds) => ({
      value: String(seconds),
      label: duration(seconds),
      available: true,
    })),
  ];
  if (
    windowValue !== null &&
    !windows.some((option) => option.value === String(windowValue))
  )
    windows.push({
      value: String(windowValue),
      label: `${duration(windowValue)} (this profile's)`,
      available: true,
    });

  const setReports = (reports: ProfileSettings["reports"]) =>
    setDraft({ ...draft, reports });
  function toggle(kind: "sources" | "zone_ids", item: string) {
    const all = monitor?.[kind] ?? [];
    const current = draft.reports[kind] ?? all;
    const next = current.includes(item)
      ? current.filter((value) => value !== item)
      : [...current, item].toSorted();
    // Every one of the monitor's: omit the filter (the backend's default).
    const everything =
      next.length === all.length && all.every((value) => next.includes(value));
    setReports({ ...draft.reports, [kind]: everything ? null : next });
  }

  return (
    <div className="stack">
      {profile ? null : (
        <div className="field">
          <label htmlFor={id("name")}>Profile name</label>
          <input
            id={id("name")}
            value={name}
            maxLength={100}
            autoComplete="off"
            aria-describedby={`${id("name")}-notes`}
            onChange={(event) => setName(event.target.value)}
          />
          <div id={`${id("name")}-notes`}>
            <FieldProblems problems={byField.name} />
          </div>
        </div>
      )}

      <div className="field-row">
        <ChoiceField
          id={id("mode")}
          label="Run mode"
          value={draft.mode ?? "interactive"}
          options={modes}
          problems={byField.mode}
          onChange={(mode) =>
            setDraft({ ...draft, mode: mode as ProfileSettings["mode"] })
          }
        />
        <ChoiceField
          id={id("size")}
          label="UAVs in the run"
          value={String(draft.uav_ids.length)}
          options={sizes}
          onChange={(value) => {
            const count = Number(value);
            const spare = catalog.uavs
              .map((choice) => choice.uav_id)
              .filter((uav) => !draft.uav_ids.includes(uav));
            setDraft({
              ...draft,
              uav_ids: [...draft.uav_ids, ...spare].slice(0, count),
            });
          }}
        />
        {draft.uav_ids.map((uav, index) => (
          <ChoiceField
            key={uav}
            id={id(`uav-${index}`)}
            label={draft.uav_ids.length > 1 ? `UAV ${index + 1}` : "UAV"}
            value={uav}
            options={uavs}
            problems={index === 0 ? byField.uavs : undefined}
            hint={
              catalog.uavs.length === 0
                ? "No UAV is registered. Register one with argus-admin uavs add."
                : "Registered UAVs. Live readiness is checked after launch."
            }
            onChange={(value) =>
              setDraft({
                ...draft,
                uav_ids: draft.uav_ids.map((item, at) =>
                  at === index ? value : item,
                ),
              })
            }
          />
        ))}
      </div>

      <div className="field-row">
        <ChoiceField
          id={id("scene")}
          label="Flood scene"
          value={draft.scenario.scene_id}
          options={scenes}
          problems={byField.scene}
          onChange={(scene_id) => {
            const next = catalog.scenes.find(
              (choice) => choice.scene_id === scene_id,
            );
            const keep = next?.variants.some(
              (choice) =>
                choice.available && choice.variant === draft.scenario.variant,
            );
            const variant = keep
              ? draft.scenario.variant
              : (next?.variants.find((choice) => choice.available)?.variant ??
                draft.scenario.variant);
            setDraft({ ...draft, scenario: { scene_id, variant } });
          }}
        />
        <ChoiceField
          id={id("variant")}
          label="Scene variant"
          value={draft.scenario.variant}
          options={variants}
          problems={byField.variant}
          onChange={(variant) =>
            setDraft({
              ...draft,
              scenario: { ...draft.scenario, variant },
            })
          }
        />
      </div>

      <fieldset>
        <legend>Reports</legend>
        <div className="field-row">
          <ChoiceField
            id={id("monitor")}
            label="Report source (monitor)"
            value={draft.reports.monitor_id}
            options={monitors}
            problems={byField.monitor}
            onChange={(monitor_id) => setReports({ monitor_id })}
          />
          <ChoiceField
            id={id("window")}
            label="Look-back window"
            value={windowValue === null ? "" : String(windowValue)}
            options={windows}
            problems={byField.window}
            onChange={(value) =>
              setReports({
                ...draft.reports,
                max_age_s: value === "" ? null : Number(value),
              })
            }
          />
        </div>
        <Checkboxes
          legend="Sources"
          items={monitor?.sources ?? []}
          selected={draft.reports.sources ?? monitor?.sources ?? []}
          onToggle={(item) => toggle("sources", item)}
          problems={byField.sources}
        />
        <Checkboxes
          legend="Watched locations"
          items={monitor?.zone_ids ?? []}
          selected={draft.reports.zone_ids ?? monitor?.zone_ids ?? []}
          onToggle={(item) => toggle("zone_ids", item)}
          problems={byField.zones}
        />
      </fieldset>

      <ChoiceField
        id={id("slam")}
        label="SLAM configuration"
        value={draft.slam?.configuration_id ?? NO_SLAM}
        options={slams}
        problems={byField.slam}
        hint="No SLAM (the default) records sightings unplaced; PX4 still flies with its own localization. A SLAM configuration must be admitted, and its tuning is pinned in versioned files that cannot be changed here."
        onChange={(configuration_id) =>
          setDraft({
            ...draft,
            slam: configuration_id === NO_SLAM ? null : { configuration_id },
          })
        }
      />

      {byField.other ? (
        <div>
          <p className="supporting">Other problems the backend reports:</p>
          <FieldProblems problems={byField.other} />
        </div>
      ) : null}
      {checkError ? (
        <p className="stale" role="alert">
          The backend could not check this profile: {checkError}
        </p>
      ) : problems.length === 0 ? (
        <p className="notice">
          The backend resolves every choice in this profile.
        </p>
      ) : null}

      <div className="button-row">
        <button
          type="button"
          className={dirty ? "primary" : undefined}
          disabled={busy || !dirty}
          onClick={() => void save()}
        >
          {profile ? "Save changes" : "Save profile"}
        </button>
        {profile && dirty ? (
          <button
            type="button"
            disabled={busy}
            onClick={() => setDraft(profile.settings)}
          >
            Discard changes
          </button>
        ) : null}
        {!profile && onCancel ? (
          <button type="button" disabled={busy} onClick={onCancel}>
            Cancel
          </button>
        ) : null}
      </div>
      {error ? (
        <p className="error" role="alert">
          {error}
        </p>
      ) : null}
      {profile ? (
        <ProfileActions profile={profile} onSaved={onSaved} dirty={dirty} />
      ) : null}
    </div>
  );
}

function Checkboxes({
  legend,
  items,
  selected,
  onToggle,
  problems,
}: {
  legend: string;
  items: string[];
  selected: string[];
  onToggle: (item: string) => void;
  problems?: ProblemView[];
}) {
  return (
    <fieldset className="checkboxes">
      <legend>{legend}</legend>
      {items.length === 0 ? (
        <p className="supporting">Choose an available monitor first.</p>
      ) : (
        items.map((item) => (
          <label key={item} className="choice">
            <input
              type="checkbox"
              checked={selected.includes(item)}
              onChange={() => onToggle(item)}
            />
            {item}
          </label>
        ))
      )}
      <FieldProblems problems={problems} />
    </fieldset>
  );
}

/** Rename, duplicate and export a saved profile. */
function ProfileActions({
  profile,
  dirty,
  onSaved,
}: {
  profile: ProfileView;
  dirty: boolean;
  onSaved: (profile: ProfileView, message: string) => void;
}) {
  const request = useApi();
  const nameId = useId();
  const [name, setName] = useState(profile.name);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  async function act(work: () => Promise<void>) {
    setBusy(true);
    setError(undefined);
    try {
      await work();
    } catch (failure) {
      setError(refusal(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <fieldset>
      <legend>Name, copy and file</legend>
      <form
        className="inline wrap"
        onSubmit={(event) => {
          event.preventDefault();
          void act(async () => {
            const renamed = await request<ProfileView>(
              "POST",
              `/run-profiles/${profile.profile_id}/rename`,
              { expected_revision: profile.revision, name: name.trim() },
            );
            onSaved(renamed, `Renamed to "${renamed.name}".`);
          });
        }}
      >
        <label htmlFor={nameId} className="inline">
          Name
        </label>
        <input
          id={nameId}
          value={name}
          maxLength={100}
          autoComplete="off"
          onChange={(event) => setName(event.target.value)}
        />
        <button
          type="submit"
          disabled={busy || name.trim() === profile.name || dirty}
        >
          Rename
        </button>
      </form>
      <div className="button-row">
        <button
          type="button"
          disabled={busy}
          onClick={() =>
            void act(async () => {
              const copy = await request<ProfileView>(
                "POST",
                `/run-profiles/${profile.profile_id}/duplicate`,
                {},
              );
              onSaved(copy, `Duplicated as "${copy.name}".`);
            })
          }
        >
          Duplicate
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() =>
            void act(async () => {
              const exported = await request<ProfileDocument>(
                "GET",
                `/run-profiles/${profile.profile_id}/export`,
              );
              downloadJson(
                exported,
                `argus-run-profile-${slug(profile.name)}.json`,
              );
            })
          }
        >
          Export JSON
        </button>
      </div>
      {dirty ? (
        <p className="supporting">
          Save or discard your changes before renaming. Duplicate and export use
          the saved revision {profile.revision}.
        </p>
      ) : null}
      {error ? (
        <p className="error" role="alert">
          {error}
        </p>
      ) : null}
    </fieldset>
  );
}
