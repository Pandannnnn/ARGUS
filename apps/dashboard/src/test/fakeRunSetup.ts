/**
 * The Run setup part of the controlled in-memory backend: catalog, profiles, launch
 * preparation, verification and configured run start. Its answers follow the real API's
 * shapes; whether the real backend answers this way is its own tests' and the real
 * session's business (docs/evidence/m2-ui01.md), not these.
 */

/* eslint-disable @typescript-eslint/no-explicit-any */
type Json = any;

export const PROFILE_ID = "99999999-9999-4999-8999-999999999999";
export const CONFIGURED_RUN_ID = "12121212-1212-4121-8121-121212121212";
export const LAUNCH_1 = "sha256:" + "1".repeat(64);
const T = "2026-12-10T10:00:00Z";
const OPERATOR = "77777777-7777-4777-8777-777777777777";

export const SETTINGS = {
  mode: "interactive",
  uav_ids: ["uav-1"],
  scenario: { scene_id: "flood-dev-a", variant: "baseline" },
  reports: {
    monitor_id: "demo",
    sources: null,
    zone_ids: null,
    max_age_s: null,
  },
  slam: { configuration_id: "orbslam3-stereo-inertial-v1" },
};

const variants = (available: boolean) =>
  ["baseline", "low_texture", "overcast", "occluded"].map((variant) => ({
    variant,
    available,
    reason: available ? null : "the scene is not available",
  }));

export const CATALOG = {
  max_participants: 1,
  modes: [
    { mode: "interactive", available: true, reason: null },
    {
      mode: "replay",
      available: false,
      reason: "replay runs are not available yet; they are M5 (ADR 0023)",
    },
  ],
  fleet_sizes: [1, 2, 3].map((count) => ({
    count,
    available: count === 1,
    reason:
      count === 1
        ? null
        : "configured runs support 1 UAV in this milestone (M2); validated UAV subsets are M4 (#119)",
  })),
  uavs: [
    {
      uav_id: "uav-1",
      model: "gz_x500_stereo",
      namespace: "uav_1",
      available: true,
      reason: null,
    },
  ],
  scenes: [
    {
      scene_id: "flood-dev-a",
      split: "development",
      available: true,
      reason: null,
      variants: variants(true),
    },
    {
      scene_id: "flood-dev-b",
      split: "development",
      available: true,
      reason: null,
      variants: variants(true),
    },
    {
      scene_id: "flood-eval-a",
      split: "evaluation",
      available: false,
      reason:
        "flood-eval-a is in the evaluation split; run profiles offer development scenes only (sealed evaluation scenes are for M5 locked profiles)",
      variants: variants(false),
    },
  ],
  monitors: [
    {
      monitor_id: "demo",
      available: true,
      reason: null,
      sources: ["synthetic-barangay", "synthetic-ndrrmc"],
      zone_ids: ["demo-zone-a"],
      max_age_s: 21600,
      window_options_s: [300, 900, 1800, 3600, 10800],
    },
  ],
  slam: [
    {
      configuration_id: null,
      pipeline: "none",
      label: "No SLAM",
      admission: null,
      available: true,
      reason: null,
    },
    {
      configuration_id: "orbslam3-stereo-inertial-v1",
      pipeline: "orbslam3_stereo_inertial",
      label: "ORB-SLAM3 stereo-inertial",
      admission: "admitted",
      available: true,
      reason: null,
    },
    {
      configuration_id: null,
      pipeline: "vins_fusion_stereo_inertial",
      label: "VINS-Fusion stereo-inertial",
      admission: null,
      available: false,
      reason:
        "not admitted: its loop fusion closed no loop in this scene, so it cannot provide the primary history (#99, docs/evidence/m2-vin01.md); selecting admitted pipelines is #111 (M3)",
    },
    {
      configuration_id: null,
      pipeline: "kimera_vio",
      label: "Kimera-VIO",
      admission: null,
      available: false,
      reason:
        "not admitted: Kimera-VIO is conditional and has no admission (#112, M3)",
    },
  ],
};

export function profileView(extra: Json = {}): Json {
  return {
    profile_id: PROFILE_ID,
    name: "Dev A",
    revision: 1,
    settings: structuredClone(SETTINGS),
    settings_sha256: "sha256:" + "5".repeat(64),
    origin: "created",
    origin_ref: null,
    created_at: T,
    created_by: OPERATOR,
    updated_at: T,
    updated_by: OPERATOR,
    problems: [],
    ...extra,
  };
}

const COMPONENTS = [
  "configuration",
  "report_monitor",
  "uav-1.fleet",
  "uav-1.runtime",
  "uav-1.executor",
  "uav-1.scenario",
  "uav-1.slam",
];
/** A profile with no SLAM (#190) has no `uav-1.slam` line. */
const NO_SLAM_COMPONENTS = COMPONENTS.filter((c) => c !== "uav-1.slam");

/** A verification answer: each component OK unless `problems` names it. */
export function verification(
  problems: { component: string; code: string; detail: string }[],
  notChecked: string[] = [],
  components: string[] = COMPONENTS,
): Json {
  return {
    verified: problems.length === 0,
    problems,
    components: components.map((component) => {
      const own = problems.filter((p) => p.component === component);
      const skipped = notChecked.includes(component);
      return {
        component,
        status: own[0]?.code ?? (skipped ? "not_checked" : "ok"),
        problems: own,
        waiting_for: skipped && !own.length ? "uav-1.runtime" : null,
      };
    }),
  };
}

export const NOT_LAUNCHED = verification(
  [
    {
      component: "uav-1.fleet",
      code: "missing",
      detail: "no telemetry from uav-1; is its executor running?",
    },
    {
      component: "uav-1.runtime",
      code: "missing",
      detail:
        "uav-1's executor has reported no runtime identity; launch it against this backend",
    },
  ],
  ["uav-1.executor", "uav-1.scenario", "uav-1.slam"],
);

export const SLAM_MISMATCH = verification([
  {
    component: "uav-1.slam",
    code: "mismatch",
    detail:
      "settings_sha256 is 'sha256:9240f283', the prepared configuration requires 'sha256:b68bc06f'",
  },
]);

export const READY = verification([]);
export const READY_NO_SLAM = verification([], [], NO_SLAM_COMPONENTS);

export function snapshot(profile: Json): Json {
  return {
    schema_version: 1,
    profile: {
      profile_id: profile.profile_id,
      name: profile.name,
      revision: profile.revision,
      settings_sha256: profile.settings_sha256,
      settings: profile.settings,
    },
    resolved_at: T,
    mode: "interactive",
    participants: [
      { uav_id: "uav-1", model: "gz_x500_stereo", namespace: "uav_1" },
    ],
    scenario: {
      kind: "flood_scene",
      scene_id: profile.settings.scenario.scene_id,
      variant: profile.settings.scenario.variant,
      split: "development",
      world_name: "flood_dev_a_baseline",
      config_sha256: "sha256:" + "c".repeat(64),
    },
    reports: {
      monitor_id: "demo",
      sources: ["synthetic-barangay", "synthetic-ndrrmc"],
      zone_ids: ["demo-zone-a"],
      max_age_s: 21600,
    },
    slam: profile.settings.slam
      ? {
          configuration_id: "orbslam3-stereo-inertial-v1",
          pipeline: "orbslam3_stereo_inertial",
          admission: { status: "admitted", issue: 91 },
          runtime: { settings_sha256: "sha256:b68bc06f" + "0".repeat(56) },
        }
      : null,
  };
}

export function makeSetupState() {
  return {
    catalog: structuredClone(CATALOG) as Json,
    profiles: [] as Json[],
    /** Extra problems `/run-profiles/check` reports for any document. */
    checkProblems: [] as Json[],
    verification: structuredClone(NOT_LAUNCHED) as Json,
    startRefusal: null as Json | null,
    clipboard: [] as string[],
    configuredRun: null as Json | null,
    runtime: { matches: true, problems: [] } as Json,
  };
}

export type SetupState = ReturnType<typeof makeSetupState>;

function check(state: SetupState, document: Json): Json[] {
  if (document?.format !== "argus-run-profile")
    return [
      {
        path: "format",
        code: "malformed",
        detail: "not an argus-run-profile document",
      },
    ];
  const problems: Json[] = [];
  if (!document.name)
    problems.push({
      path: "name",
      code: "malformed",
      detail: "String should have at least 1 character",
    });
  const settings = document.settings ?? {};
  if (settings.scenario?.scene_id === "flood-eval-a")
    problems.push({
      path: "scenario.scene_id",
      code: "unsupported",
      detail: "flood-eval-a is in the evaluation split",
    });
  if (!(settings.uav_ids ?? []).every((uav: string) => uav === "uav-1"))
    problems.push({
      path: "uav_ids[0]",
      code: "missing",
      detail: `${settings.uav_ids?.[0]} is not a registered UAV`,
    });
  if (
    Array.isArray(settings.reports?.sources) &&
    !settings.reports.sources.length
  )
    problems.push({
      path: "settings.reports.sources",
      code: "malformed",
      detail: "Tuple should have at least 1 item after validation, not 0",
    });
  return [...problems, ...state.checkProblems];
}

type Reply = (status: number, body: Json) => Response;

/** Answer a Run setup request, or `undefined` when the path is not one of these. */
export function runSetupRoute(
  root: { run: Json; setup: SetupState },
  method: string,
  path: string,
  body: Json,
  reply: Reply,
  refuse: (
    status: number,
    reason: string,
    detail: string,
    extra?: Json,
  ) => Response,
): Response | undefined {
  const state = root.setup;
  const find = (id: string) =>
    state.profiles.find((p: Json) => p.profile_id === id);
  if (method === "GET" && path === "/run-profiles/catalog")
    return reply(200, state.catalog);
  if (method === "GET" && path === "/run-profiles")
    return reply(200, state.profiles);
  if (method === "POST" && path === "/run-profiles/check") {
    const problems = check(state, body);
    return reply(200, { valid: problems.length === 0, problems });
  }
  if (method === "POST" && path === "/run-profiles") {
    const problems = check(state, { format: "argus-run-profile", ...body });
    if (problems.length)
      return refuse(
        422,
        "unresolved_reference",
        `the profile does not resolve: ${problems.map((p) => `${p.path}: ${p.detail}`).join("; ")}`,
      );
    const created = profileView({
      profile_id: `00000000-0000-4000-8000-00000000000${state.profiles.length + 1}`,
      name: body.name,
      settings: body.settings,
    });
    state.profiles.push(created);
    return reply(201, created);
  }
  if (method === "POST" && path === "/run-profiles/import") {
    const taken = state.profiles.some((p: Json) => p.name === body.name);
    const created = profileView({
      profile_id: `00000000-0000-4000-8000-0000000000${10 + state.profiles.length}`,
      name: taken ? `${body.name} (2)` : body.name,
      settings: body.settings,
      origin: "imported",
    });
    state.profiles.push(created);
    return reply(201, created);
  }
  const match =
    /^\/run-profiles\/([0-9a-f-]{36})(\/[a-z-]+)?$/.exec(path) ?? undefined;
  if (match) {
    const profile = find(match[1]);
    if (!profile)
      return refuse(404, "not_found", `run profile ${match[1]} does not exist`);
    const action = match[2] ?? "";
    const stale = () =>
      refuse(
        409,
        "stale_revision",
        `profile '${profile.name}' changed since it was loaded; reload it`,
        {
          expected_revision: body.expected_revision,
          actual_revision: profile.revision,
        },
      );
    if (
      body?.expected_revision !== undefined &&
      body.expected_revision !== null &&
      body.expected_revision !== profile.revision
    )
      return stale();
    switch (`${method} ${action}`) {
      case "GET ":
        return reply(200, profile);
      case "PUT /settings":
        profile.settings = body.settings;
        profile.revision += 1;
        return reply(200, profile);
      case "POST /rename":
        if (state.profiles.some((p: Json) => p.name === body.name))
          return refuse(
            409,
            "duplicate",
            `a profile named '${body.name}' exists`,
          );
        profile.name = body.name;
        profile.revision += 1;
        return reply(200, profile);
      case "POST /duplicate": {
        const copy = profileView({
          profile_id: "abababab-abab-4bab-8bab-abababababab",
          name: `${profile.name} (copy)`,
          settings: structuredClone(profile.settings),
          origin: "duplicated",
        });
        state.profiles.push(copy);
        return reply(201, copy);
      }
      case "GET /export":
        return reply(200, {
          format: "argus-run-profile",
          schema_version: 1,
          name: profile.name,
          settings: profile.settings,
          exported_from: {
            profile_id: profile.profile_id,
            revision: profile.revision,
            settings_sha256: profile.settings_sha256,
            exported_at: T,
          },
        });
      case "POST /launch-configuration":
        return reply(200, {
          profile_id: profile.profile_id,
          profile_revision: profile.revision,
          launch_sha256: LAUNCH_1,
          prepared_at: T,
          configuration: snapshot(profile),
          expected_runtime: { world_name: "flood_dev_a_baseline" },
          instructions: [
            {
              component: "scenario",
              action:
                "Generate the flood scene's worlds if data/scenes/flood-dev-a/baseline/flood_dev_a_baseline.sdf does not exist yet.",
              command:
                "python3 simulation/scripts/generate_flood_scene.py simulation/scenes/flood-dev-a.json",
            },
            {
              component: "report_monitor",
              action:
                "Run this backend with a report monitor that has exactly these filters.",
              config: {
                feed_path: "data/feeds/demo.jsonl",
                poll_interval_s: 5,
                sources: ["synthetic-barangay", "synthetic-ndrrmc"],
                zone_ids: ["demo-zone-a"],
                max_age_s: 21600,
                future_tolerance_s: 60,
              },
            },
            {
              component: "uav-1.px4_executor",
              action:
                "Start PX4 SITL, Gazebo and the executor for uav-1 against this backend.",
              command:
                "ARGUS_VEHICLE=x500_stereo PX4_GZ_WORLD=flood_dev_a_baseline ARGUS_EXECUTOR_KEY=<uav-1 executor token> bash simulation/scripts/sitl_executor.sh external",
            },
            ...(profile.settings.slam
              ? [
                  {
                    component: "uav-1.slam",
                    action:
                      "Start the ORB-SLAM3 node and adapter beside uav-1's stack.",
                    command:
                      "experiments/slam/orbslam3/scripts/run_adapter.sh live <name> --px4-run <R>",
                  },
                ]
              : []),
            {
              component: "verification",
              action:
                "Verify, then start the configured run with this launch_sha256.",
              command: `POST /api/v1/run-profiles/${profile.profile_id}/launch-verification, then POST /api/v1/runs`,
            },
          ],
        });
      case "POST /launch-verification": {
        const answer = structuredClone(state.verification);
        return reply(200, {
          profile_id: profile.profile_id,
          profile_revision: profile.revision,
          launch_sha256: body.launch_sha256,
          checked_at: T,
          observed: {},
          ...answer,
        });
      }
    }
  }
  if (method === "POST" && path === "/runs" && body?.profile_id) {
    if (state.startRefusal)
      return refuse(
        state.startRefusal.status,
        state.startRefusal.reason,
        state.startRefusal.detail,
      );
    if (root.run?.status === "active")
      return refuse(409, "invalid_transition", "a run is already active");
    const profile = find(body.profile_id);
    root.run = {
      run_id: CONFIGURED_RUN_ID,
      label: body.label ?? null,
      clock_kind: "simulation",
      status: "active",
      created_at: T,
      ended_at: null,
      started_by: OPERATOR,
      profile_id: body.profile_id,
      participant_uav_ids: ["uav-1"],
    };
    state.configuredRun = {
      run_id: CONFIGURED_RUN_ID,
      profile_id: body.profile_id,
      profile_revision: profile.revision,
      configuration_sha256: "sha256:" + "e".repeat(64),
      resolved_at: T,
      configuration: snapshot(profile),
    };
    return reply(201, root.run);
  }
  if (method === "GET" && path === `/runs/${CONFIGURED_RUN_ID}/configuration`)
    return state.configuredRun
      ? reply(200, state.configuredRun)
      : refuse(404, "not_found", "not configured");
  if (method === "GET" && path === `/runs/${CONFIGURED_RUN_ID}/runtime`)
    return reply(200, {
      run_id: CONFIGURED_RUN_ID,
      checked_at: T,
      observed: {},
      ...state.runtime,
    });
  return undefined;
}
