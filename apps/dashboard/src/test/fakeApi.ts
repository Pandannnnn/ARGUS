/**
 * A controlled in-memory backend for component tests. It answers like the real API for the
 * paths the console uses, records every call, and can be told to fail. It is not evidence
 * that the real backend behaves this way; the backend's own tests and the real run are.
 */
import { vi } from "vitest";
import { makeSetupState, runSetupRoute } from "./fakeRunSetup";

/* eslint-disable @typescript-eslint/no-explicit-any */
type Json = any;

export const RUN_ID = "11111111-1111-4111-8111-111111111111";
export const MISSION_ID = "22222222-2222-4222-8222-222222222222";
export const REPORT_ID = "33333333-3333-4333-8333-333333333333";
export const EXECUTION_ID = "44444444-4444-4444-8444-444444444444";
export const HASH_1 = "sha256:" + "a".repeat(64);
export const HASH_2 = "sha256:" + "b".repeat(64);
const T = "2026-11-07T10:00:00Z";

const POLYGON = [
  [-10, -10],
  [10, -10],
  [10, 10],
  [-10, 10],
];
/** demo-zone-a's survey catalog, as `GET /zones` lists it (MIS-PAT02). */
export const LANDMARKS = [
  { landmark_id: "staging-pad", label: "Staging pad", position_m: [0, 0] },
  { landmark_id: "school-side", label: "School side", position_m: [0, 4] },
];
export const CORRIDORS = [
  {
    corridor_id: "school-axis",
    label: "School axis",
    path_m: [
      [0, -6],
      [0, 6],
    ],
  },
];
const bound = (name: string, d: number, min: number, max: number) => ({
  name,
  default: d,
  min,
  max,
  integer: name === "max_legs",
});
export const SURVEY_PATTERNS = [
  { pattern: "lawnmower", reference: null, settings: [], laps: null },
  {
    pattern: "expanding_square",
    reference: "landmark",
    settings: [
      bound("track_spacing_m", 2, 1.5, 4),
      bound("max_legs", 8, 4, 16),
    ],
    laps: null,
  },
  {
    pattern: "perimeter_sweep",
    reference: null,
    settings: [bound("inset_m", 2, 2, 6)],
    laps: 2,
  },
  {
    pattern: "sector_search",
    reference: "landmark",
    settings: [bound("radius_m", 4, 2, 8)],
    laps: null,
  },
  {
    pattern: "corridor_scan",
    reference: "corridor",
    settings: [bound("width_m", 4, 2, 12)],
    laps: null,
  },
];

/** A stand-in for the backend resolving a survey request (no geometry, no bounds). */
function resolved(request: Json): Json {
  if (!request || request.pattern === "lawnmower") return undefined;
  const { landmark_id, corridor_id, ...settings } = request;
  return {
    ...settings,
    ...(landmark_id
      ? { landmark: LANDMARKS.find((m) => m.landmark_id === landmark_id) }
      : {}),
    ...(corridor_id
      ? { corridor: CORRIDORS.find((c) => c.corridor_id === corridor_id) }
      : {}),
  };
}

const LIMITS = {
  min_altitude_m: 3,
  max_altitude_m: 10,
  max_speed_m_s: 3,
  max_duration_sim_s: 600,
};

function revision(
  number: number,
  hash: string,
  limits = LIMITS,
  surveyRequest: Json = undefined,
  routeHash = HASH_2,
): Json {
  const survey = resolved(surveyRequest);
  const made: Json = {
    revision_id: `rev-${number}`,
    revision: number,
    envelope: {
      objective: "Survey demo-zone-a for the stranded family",
      zone: {
        zone_id: "demo-zone-a",
        frame_id: "mission_enu",
        polygon_m: POLYGON,
      },
      uav_ids: ["uav-1"],
      task_classes: ["zone_survey"],
      limits,
      interruption_policy: "complete_approved_route",
    },
    authorization_hash: hash,
    route: {
      schema_version: 1,
      generator_version: "lawnmower/1",
      pattern: "lawnmower",
      zone_id: "demo-zone-a",
      zone_digest: HASH_1,
      altitude_m: 5,
      cruise_speed_m_s: 2,
      track_spacing_m: 4,
      edge_margin_m: 2,
      waypoints: [
        [0, 0],
        [-8, -8],
        [8, -8],
        [0, 0],
      ].map(([east_m, north_m]) => ({
        position: { frame_id: "mission_enu", east_m, north_m, up_m: 5 },
        hold_sim_s: 0,
      })),
      length_m: 118.6,
      estimated_duration_sim_s: 83.2,
    },
    route_hash: routeHash,
    created_by: "55555555-5555-4555-8555-555555555555",
    created_at: T,
  };
  if (survey) {
    made.envelope.survey = survey;
    made.route = {
      ...made.route,
      pattern: survey.pattern,
      generator_version: `${survey.pattern}/1`,
      survey,
      track_spacing_m: undefined,
    };
  }
  return made;
}

export function makeState() {
  return {
    users: {
      pandan: { password: "correct horse battery", kind: "operator" },
    } as Record<string, { password: string; kind: string }>,
    run: {
      run_id: RUN_ID,
      label: "demo",
      clock_kind: "simulation",
      status: "active",
      created_at: T,
      ended_at: null,
      started_by: null,
    } as Json,
    mission: {
      mission_id: MISSION_ID,
      run_id: RUN_ID,
      origin: "agent",
      status: "pending_review",
      current_revision: 1,
      proposal_id: "66666666-6666-4666-8666-666666666666",
      rationale:
        "Report 3333 describes a family stranded on a rooftop with rising water.",
      source_report_ids: [REPORT_ID],
      created_by: "55555555-5555-4555-8555-555555555555",
      created_at: T,
      revisions: [revision(1, HASH_1)],
      decisions: [],
      readiness: {
        ready: true,
        uav_id: "uav-1",
        evaluated_at: T,
        stale_after_s: 5,
        min_battery_pct: 50,
        problems: [],
      },
      approval: null,
      executions: [],
    } as Json,
    uav: {
      uav_id: "uav-1",
      model: "gz_x500",
      namespace: "uav_1",
      availability: "available",
      reasons: [],
      fresh: true,
      age_s: 0.4,
      received_at: new Date().toISOString(),
      sequence: 1,
      px4_timestamp_us: 1,
      position: {
        frame_id: "mission_enu",
        east_m: 0.4,
        north_m: -0.3,
        up_m: 0,
      },
      speed_m_s: 0,
      battery_pct: 96,
      armed: false,
      landed: true,
      flight_mode: "POSCTL",
      health_ok: true,
      preflight_ok: true,
      assigned_execution_id: null,
      reported_execution_id: null,
      telemetry_run_id: RUN_ID,
    } as Json,
    reports: [
      {
        report_id: REPORT_ID,
        run_id: RUN_ID,
        source_id: "synthetic-ndrrmc",
        item_id: "item-1",
        published_at: T,
        ingested_at: T,
        zone_id: "demo-zone-a",
        text: "Family of four stranded on a rooftop near the school.",
        content_sha256: HASH_1,
        feed_path: "data/feeds/demo.jsonl",
        feed_sha256: HASH_2,
        line_number: 1,
      },
    ] as Json[],
    analyses: [] as Json[],
    sightings: [] as Json[],
    /** Which mission's flight window each sighting fell in (default: the fake mission;
     * null: outside every window). The backend matches them by UAV and capture time. */
    sightingMission: {} as Record<string, string | null>,
    syncStreams: [] as Json[],
    /** `GET /missions/{id}/slam`: each flight's SLAM, newest first (#167). */
    slam: [] as Json[],
    failNext: new Map<string, { status: number; body: Json }>(),
    offline: false,
    calls: [] as {
      method: string;
      path: string;
      body: Json;
      token: string | null;
    }[],
    extraMissions: [] as Json[],
    pastRun: null as Json | null,
    setup: makeSetupState(),
  };
}

export type FakeState = ReturnType<typeof makeState>;

const summary = (m: Json) => ({
  mission_id: m.mission_id,
  run_id: m.run_id,
  origin: m.origin,
  status: m.status,
  current_revision: m.current_revision,
  objective: m.revisions.at(-1).envelope.objective,
  zone_id: m.revisions.at(-1).envelope.zone.zone_id,
  created_at: m.created_at,
});

function reply(status: number, body: Json): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const refuse = (
  status: number,
  reason: string,
  detail: string,
  extra: Json = {},
) => reply(status, { schema_version: 1, reason, detail, ...extra });

export function installFakeApi(state: FakeState) {
  const handler = async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    const path = url.pathname.replace(/^\/api\/v1/, "");
    const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    const headers = (init?.headers ?? {}) as Record<string, string>;
    const token = headers.Authorization?.replace("Bearer ", "") ?? null;
    state.calls.push({ method, path: path + url.search, body, token });
    if (state.offline) throw new TypeError("Failed to fetch");
    const failure = state.failNext.get(`${method} ${path}`);
    if (failure) {
      state.failNext.delete(`${method} ${path}`);
      return reply(failure.status, failure.body);
    }
    if (path === "/auth/login") {
      const user = state.users[body.username];
      if (!user || user.password !== body.password)
        return refuse(401, "wrong_principal", "wrong username or password");
      return reply(200, {
        token: `argus_s_${body.username}`,
        name: body.username,
        principal: {
          schema_version: 1,
          principal_id: "77777777-7777-4777-8777-777777777777",
          kind: user.kind,
          scopes: [],
          uav_id: null,
        },
      });
    }
    if (!token)
      return refuse(401, "malformed", "a bearer credential is required");
    if (token === "argus_s_revoked")
      return refuse(401, "wrong_principal", "unknown or revoked credential");
    const setupReply = runSetupRoute(state, method, path, body, reply, refuse);
    if (setupReply) return setupReply;
    const m = state.mission;
    const key = `${method} ${path}`;
    switch (key) {
      case "POST /auth/logout":
        return reply(200, { signed_out: true });
      case "GET /runs":
        return reply(
          200,
          [state.run, state.pastRun].filter((run): run is Json => Boolean(run)),
        );
      case "POST /runs":
        state.run = { ...makeState().run, label: body.label ?? null };
        return reply(201, state.run);
      case "GET /missions": {
        const runId = url.searchParams.get("run_id");
        return reply(
          200,
          [m, ...state.extraMissions]
            .filter((mission) => !runId || mission.run_id === runId)
            .map(summary),
        );
      }
      case "GET /fleet":
        return reply(200, {
          run_id: RUN_ID,
          generated_at: T,
          stale_after_s: 5,
          uavs: [state.uav],
        });
      case "GET /agent/status":
        return reply(200, {
          configured: true,
          busy: false,
          model: "openai/gpt-6-sol",
          openclaw_agent: "argus",
          pending_report_ids: [],
        });
      case "GET /agent/analyses":
        return reply(200, state.analyses);
      case "POST /agent/analyze":
        return reply(202, { accepted: true, report_ids: [REPORT_ID] });
      case "GET /reports":
        return reply(200, state.reports);
      case "GET /reports/rejections":
        return reply(200, []);
      case "GET /sightings": {
        const missionId = url.searchParams.get("mission_id");
        if (!missionId) return reply(200, state.sightings);
        return reply(
          200,
          state.sightings.filter(
            (s) =>
              (s.observation_id in state.sightingMission
                ? state.sightingMission[s.observation_id]
                : MISSION_ID) === missionId,
          ),
        );
      }
      case "GET /sync":
        return reply(200, state.syncStreams);
      case "GET /zones":
        return reply(200, [
          {
            zone_id: "demo-zone-a",
            frame_id: "mission_enu",
            polygon_m: POLYGON,
            uav_ids: ["uav-1"],
            caps: LIMITS,
            route_altitude_m: 5,
            route_cruise_speed_m_s: 2,
            scenario_verified: true,
            note: null,
            survey_patterns: SURVEY_PATTERNS,
            landmarks: LANDMARKS,
            corridors: CORRIDORS,
          },
        ]);
      case "POST /missions/manual": {
        const created = {
          ...structuredClone(m),
          mission_id: "88888888-8888-4888-8888-888888888888",
          origin: "manual",
          rationale: null,
          proposal_id: null,
          source_report_ids: body.source_report_ids ?? [],
          revisions: [revision(1, HASH_2, body.limits, body.survey)],
        };
        created.revisions[0].envelope.objective = body.objective;
        state.extraMissions.push(created);
        return reply(201, created);
      }
    }
    const picture = /^\/sightings\/([0-9a-f-]+)\/picture$/.exec(path);
    if (picture && method === "GET") {
      const found = state.sightings.find(
        (x) => x.observation_id === picture[1],
      );
      if (!found) return refuse(404, "not_found", "no such sighting");
      return reply(200, {
        observation_id: picture[1],
        view: found.picture,
        media_type: "image/png",
        sha256: HASH_1,
        data_base64: "iVBORw0KGgo=",
      });
    }
    const missionPath = /^\/missions\/([0-9a-f-]+)(\/\w+)?$/.exec(path);
    if (missionPath) {
      const target = [m, ...state.extraMissions].find(
        (x) => x.mission_id === missionPath[1],
      );
      if (!target) return refuse(404, "not_found", "no such mission");
      const action = missionPath[2];
      if (!action && method === "GET") return reply(200, target);
      if (action === "/slam" && method === "GET") return reply(200, state.slam);
      if (
        body?.expected_revision !== undefined &&
        body.expected_revision !== target.current_revision
      )
        return refuse(
          409,
          "stale_revision",
          "the mission changed since it was reviewed; reload it",
          {
            expected_revision: body.expected_revision,
            actual_revision: target.current_revision,
          },
        );
      if (action === "/approve") {
        const hash = target.revisions.at(-1).authorization_hash;
        if (body.authorization_hash !== hash)
          return refuse(
            409,
            "hash_mismatch",
            `revision has authorization hash ${hash}`,
          );
        target.status = "approved";
        target.approval = {
          approval_id: "a",
          revision: target.current_revision,
          authorization_hash: hash,
          operator_principal_id: "77777777-7777-4777-8777-777777777777",
          approved_at: T,
        };
        return reply(200, target);
      }
      if (action === "/dispatch") {
        if (!target.readiness.ready)
          return refuse(
            409,
            "not_ready",
            "not ready: telemetry_stale (uav-1: no telemetry for 30 s)",
          );
        target.status = "dispatched";
        target.executions = [execution("queued")];
        return reply(200, target);
      }
      if (action === "/review") {
        if (body.action === "modify") {
          target.current_revision += 1;
          target.revisions.push(
            revision(
              target.current_revision,
              HASH_2,
              body.mission.limits,
              body.mission.survey,
              "sha256:" + String(target.current_revision).repeat(64),
            ),
          );
          target.status = "pending_review";
        } else {
          target.status = {
            defer: "deferred",
            reject: "rejected",
            reopen: "pending_review",
          }[body.action as "defer"];
        }
        target.decisions.push({
          action: body.action,
          expected_revision: body.expected_revision,
          resulting_revision: target.current_revision,
          resulting_status: target.status,
          principal_id: "77777777-7777-4777-8777-777777777777",
          note: body.note ?? null,
          decided_at: T,
        });
        return reply(200, target);
      }
    }
    const executionPath = /^\/executions\/([0-9a-f-]+)\/(abort|resolve)$/.exec(
      path,
    );
    if (executionPath) {
      const open = m.executions[0];
      if (executionPath[2] === "abort") {
        open.abort = { action: body.action ?? "return_home", requested_at: T };
      } else {
        open.state = body.state;
        m.status = "approved";
      }
      return reply(200, open);
    }
    return refuse(404, "not_found", `fake API has no ${key}`);
  };
  const fetchMock = vi.fn(handler);
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

export function execution(state: string, extra: Json = {}): Json {
  return {
    execution_id: EXECUTION_ID,
    mission_id: MISSION_ID,
    run_id: RUN_ID,
    approval_id: "a",
    uav_id: "uav-1",
    revision: 1,
    authorization_hash: HASH_1,
    plan_id: "p",
    route_hash: HASH_2,
    state,
    uncertain_reason: null,
    outcome_detail: null,
    issued_at: T,
    expires_at: T,
    first_claimed_at: null,
    last_claimed_at: null,
    claim_count: 0,
    updated_at: T,
    abort: null,
    ...extra,
  };
}

const SESSION_A = "ee60a605-f376-4b92-8924-e6f563fd3821";
const SESSION_B = "413bd872-4faa-49f6-8e85-b7e8c2247082";
const S = 1_000_000_000;

/** One flight's SLAM as `GET /missions/{id}/slam` shows it (#167): tracking in session A,
 * then a reset into session B with no alignment; `overrides` replace any field. */
export function slamFlight(overrides: Json = {}): Json {
  const point = (t: number, east_m: number, north_m: number) => ({
    t_ns: t * S,
    east_m,
    north_m,
    up_m: 5,
  });
  return {
    uav_id: "uav-1",
    execution_id: EXECUTION_ID,
    window: { start_ns: 100 * S, end_ns: null, ended: false },
    estimator: {
      estimator_instance_id: "orbslam3-a",
      pipeline: "orb-slam3 stereo-inertial",
    },
    freshness: "live",
    updated_at: T,
    age_s: 1,
    stale_after_s: 10,
    latest_record_ns: 230 * S,
    tracking: "tracking",
    tracking_since_ns: 220 * S,
    native_reason: "ORB-SLAM3 Tracking::NOT_INITIALIZED -> OK",
    session: {
      map_session_id: SESSION_B,
      index: 2,
      started_ns: 217 * S,
      started_by: "reset",
      aligned: false,
    },
    sessions: [
      {
        map_session_id: SESSION_A,
        index: 1,
        started_ns: 0,
        started_by: "start",
        aligned: true,
      },
      {
        map_session_id: SESSION_B,
        index: 2,
        started_ns: 217 * S,
        started_by: "reset",
        aligned: false,
      },
    ],
    alignment: {
      status: "aligned",
      version: 3,
      map_session_id: SESSION_A,
      detail: null,
    },
    resets: [
      {
        time_ns: 217 * S,
        received_at: T,
        map_session_id: SESSION_B,
        previous_session_id: SESSION_A,
        tracking: "lost",
        native_reason: "ORB-SLAM3 new_map",
        unplaced_sightings: 14,
      },
    ],
    placement: {
      sightings: 20,
      placed: 5,
      unplaced: 15,
      reasons: { session_reset: 14, depth_unavailable: 1 },
    },
    path: {
      poses: 40,
      drawn_poses: 20,
      points: 4,
      downsampled: true,
      segments: [
        [point(170, -9, -9), point(180, 9, -9)],
        [point(200, 9, -5), point(210, -9, -5)],
      ],
      breaks: [
        {
          from_ns: 180 * S,
          to_ns: 200 * S,
          reason: "no_poses",
          first_pose_ns: 200 * S,
          poses: 0,
          map_session_id: SESSION_A,
        },
        {
          from_ns: 210 * S,
          to_ns: null,
          reason: "unaligned_session",
          first_pose_ns: 217 * S,
          poses: 20,
          map_session_id: SESSION_B,
        },
      ],
    },
    ...overrides,
  };
}

/** A sighting as the backend lists it (#94); `overrides` replace any field. */
export function sighting(overrides: Json = {}): Json {
  return {
    observation_id: "99999999-9999-4999-8999-999999999999",
    uav_id: "uav-1",
    capture_time_ns: 55_500_000_000,
    confidence: 0.62,
    estimate_status: "resolved",
    position_enu_m: { east_m: 11.79, north_m: -10.08, up_m: 2.8 },
    unresolved_reason: null,
    depth: "recorded",
    source: "ingest",
    memory_revision: 1,
    picture: "crop",
    annotation: {
      annotation_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
      capture_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
      kind: "first_sighting",
      uav_id: "uav-1",
      capture_time_ns: 55_500_000_000,
      observation_id: "99999999-9999-4999-8999-999999999999",
      image_id: "uav-1/left_camera_optical/55500000000",
      status: "completed",
      reason: null,
      answer: {
        person: "yes",
        support: "roof",
        landmarks: ["building"],
        conditions: ["flooding"],
        uncertain: [],
        description: "A person on a roof.",
      },
      raw_output: "{}",
      model: "google/gemma-4-E2B-it",
      model_revision: "4adf15748de9e1a0097b6274cee9c15836c41c37",
      admitted: false,
      model_label: "development model, not admitted",
      requested_at: T,
      finished_at: T,
      states: [
        { status: "pending", recorded_at: T },
        { status: "completed", recorded_at: T },
      ],
    },
    annotation_requests: 1,
    ...overrides,
  };
}

export function signedIn(name = "pandan") {
  window.localStorage.setItem(
    "argus.session",
    JSON.stringify({ token: `argus_s_${name}`, name }),
  );
}
