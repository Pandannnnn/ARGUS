/** Critical operator paths against a controlled API (not evidence of the real backend). */
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import {
  HASH_1,
  HASH_2,
  MISSION_ID,
  RUN_ID,
  execution,
  installFakeApi,
  makeState,
  sighting,
  signedIn,
  type FakeState,
} from "../test/fakeApi";
import App from "./App";

function setup(state: FakeState = makeState()) {
  installFakeApi(state);
  const user = userEvent.setup();
  render(<App />);
  return { state, user };
}

/** The fake mission, proposed with a sector search instead of the zone's lawnmower. */
function withSectorSearch() {
  const state = makeState();
  const first = state.mission.revisions[0];
  const survey = {
    pattern: "sector_search",
    landmark: {
      landmark_id: "school-side",
      label: "School side",
      position_m: [0, 4],
    },
    radius_m: 4,
  };
  first.envelope.survey = survey;
  first.route = {
    ...first.route,
    pattern: "sector_search",
    generator_version: "sector_search/1",
    survey,
    track_spacing_m: undefined,
  };
  return state;
}

const posts = (state: FakeState, path: string) =>
  state.calls.filter((c) => c.method === "POST" && c.path === path);

/** A journal stream as `GET /sync` lists it (#95). */
const syncStream = (uav: string, id: string) => ({
  stream_id: id,
  uav_id: uav,
  acked_through: uav === "uav-1" ? 41 : 7,
  highest_received: 41,
  entries: {},
  kinds: {},
  waiting: {},
  excluded: {},
  refused: [],
  vehicle_refusals: {},
  journal: null,
  stages: {},
  last_contact_at: "2026-12-11T09:00:00Z",
});

/** The fake mission, flown and landed by uav-1, opened on its page. */
function flownMissionPage(state: FakeState) {
  state.mission.status = "completed";
  state.mission.executions = [execution("completed")];
  window.location.hash = `#/missions/${MISSION_ID}`;
}

async function openMission(user: ReturnType<typeof userEvent.setup>) {
  const review = await screen.findByRole("region", {
    name: /Needs your review/,
  });
  await user.click(
    await within(review).findByRole("link", { name: /Survey demo-zone-a/ }),
  );
  await screen.findByRole("heading", { level: 1, name: /Survey demo-zone-a/ });
}

describe("sign-in", () => {
  it("refuses wrong credentials, then signs an operator in", async () => {
    const { user, state } = setup();
    await user.type(screen.getByLabelText("Username"), "pandan");
    await user.type(screen.getByLabelText("Password"), "nope");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "wrong username or password",
    );
    await user.type(screen.getByLabelText("Password"), "correct horse battery");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Signed in as pandan")).toBeInTheDocument();
    expect(
      JSON.parse(window.localStorage.getItem("argus.session")!).token,
    ).toBe("argus_s_pandan");
    const authed = state.calls.find((c) => c.path === "/runs");
    expect(authed?.token).toBe("argus_s_pandan");
  });

  it("does not let a non-operator principal in", async () => {
    const state = makeState();
    state.users.robot = { password: "correct horse battery", kind: "agent" };
    const { user } = setup(state);
    await user.type(screen.getByLabelText("Username"), "robot");
    await user.type(screen.getByLabelText("Password"), "correct horse battery");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Only operators",
    );
  });

  it("returns to sign-in when the session is no longer valid", async () => {
    signedIn("revoked");
    setup();
    expect(
      await screen.findByRole("heading", { name: "Sign in" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("no longer valid");
  });

  it("signs out on the backend and locally", async () => {
    signedIn();
    const { user, state } = setup();
    await user.click(await screen.findByRole("button", { name: "Sign out" }));
    expect(
      await screen.findByRole("heading", { name: "Sign in" }),
    ).toBeInTheDocument();
    expect(posts(state, "/auth/logout")).toHaveLength(1);
    expect(window.localStorage.getItem("argus.session")).toBeNull();
  });
});

describe("review and authorization", () => {
  it("shows the evidence, then approves exactly the revision and hash that were reviewed", async () => {
    signedIn();
    const { user, state } = setup();
    await openMission(user);
    expect(screen.getByText(/Proposed by OpenClaw/)).toBeInTheDocument();
    expect(screen.getByText(/describes a family stranded/)).toBeInTheDocument();
    expect(
      await screen.findByText(/Family of four stranded on a rooftop/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/synthetic-ndrrmc · item item-1/),
    ).toBeInTheDocument();
    expect(
      screen.getByText("(0, 0) → (-8, -8) → (8, -8) → (0, 0)"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: /compiled route of 4 waypoints/ }),
    ).toBeInTheDocument();
    expect(screen.getAllByText(HASH_1).length).toBeGreaterThan(0);

    await user.click(screen.getByRole("button", { name: "Approve" }));
    const dialog = await screen.findByRole("dialog", {
      name: "Approve this mission?",
    });
    expect(dialog).toHaveTextContent(
      `revision 1 exactly as shown, hash ${HASH_1}`,
    );
    await user.click(within(dialog).getByRole("button", { name: "Approve" }));
    await waitFor(() =>
      expect(posts(state, `/missions/${MISSION_ID}/approve`)).toHaveLength(1),
    );
    expect(posts(state, `/missions/${MISSION_ID}/approve`)[0].body).toEqual({
      expected_revision: 1,
      authorization_hash: HASH_1,
    });
    expect(
      await screen.findByRole("button", { name: "Dispatch" }),
    ).toBeInTheDocument();
  });

  it("explains a stale revision instead of retrying", async () => {
    signedIn();
    const state = makeState();
    const { user } = setup(state);
    await openMission(user);
    state.mission.current_revision = 2; // someone revised it meanwhile
    await user.click(screen.getByRole("button", { name: "Approve" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", {
        name: "Approve",
      }),
    );
    expect(
      await screen.findByText(/changed since you opened it \(now revision 2\)/),
    ).toBeInTheDocument();
    expect(posts(state, `/missions/${MISSION_ID}/approve`)).toHaveLength(1);
  });

  it("keeps the reviewed revision and hash when a newer revision arrives during confirmation", async () => {
    signedIn();
    const state = makeState();
    const { user } = setup(state);
    await openMission(user);
    await user.click(screen.getByRole("button", { name: "Approve" }));
    const dialog = await screen.findByRole("dialog", {
      name: "Approve this mission?",
    });
    // Someone saves revision 2 while the dialog is open; the 5 s poll brings it in.
    const second = structuredClone(state.mission.revisions[0]);
    second.revision = 2;
    second.authorization_hash = HASH_2;
    second.revision_id = "99999999-9999-4999-8999-999999999999";
    state.mission.revisions.push(second);
    state.mission.current_revision = 2;
    expect(
      await within(dialog).findByText(
        /changed to revision 2 while this was open/,
        {},
        { timeout: 7000 },
      ),
    ).toBeInTheDocument();
    expect(dialog).toHaveTextContent(
      `revision 1 exactly as shown, hash ${HASH_1}`,
    );
    await user.click(within(dialog).getByRole("button", { name: "Approve" }));
    await waitFor(() =>
      expect(posts(state, `/missions/${MISSION_ID}/approve`)).toHaveLength(1),
    );
    expect(posts(state, `/missions/${MISSION_ID}/approve`)[0].body).toEqual({
      expected_revision: 1,
      authorization_hash: HASH_1,
    });
    expect(
      await screen.findByText(/changed since you opened it \(now revision 2\)/),
    ).toBeInTheDocument();
  }, 15_000);

  it("modifies a mission as a new revision with the operator's limits", async () => {
    signedIn();
    const { user, state } = setup();
    await openMission(user);
    await user.click(screen.getByRole("button", { name: "Modify" }));
    const altitude = await screen.findByLabelText("Maximum altitude (m)");
    await user.clear(altitude);
    await user.type(altitude, "6");
    await user.click(screen.getByLabelText("Return to launch"));
    await user.click(
      screen.getByRole("button", { name: "Save as a new revision" }),
    );
    await waitFor(() =>
      expect(posts(state, `/missions/${MISSION_ID}/review`)).toHaveLength(1),
    );
    const sent = posts(state, `/missions/${MISSION_ID}/review`)[0].body;
    expect(sent.action).toBe("modify");
    expect(sent.expected_revision).toBe(1);
    expect(sent.mission.limits.max_altitude_m).toBe(6);
    expect(sent.mission.interruption_policy).toBe("return_to_launch");
    expect(
      await screen.findByText(/Route and limits \(revision 2\)/),
    ).toBeInTheDocument();
  });

  it("shows the chosen survey pattern and binds the approval text to its route", async () => {
    signedIn();
    const { user } = setup(withSectorSearch());
    await openMission(user);
    expect(
      screen.getByText(
        "Sector search around School side (school-side), radius 4 m",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(/sector_search\/1/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Approve" }));
    const dialog = await screen.findByRole("dialog", {
      name: "Approve this mission?",
    });
    expect(dialog).toHaveTextContent(
      `including its route: Sector search around School side (school-side), radius 4 m, 4 waypoints, route hash ${HASH_2}`,
    );
  });

  it("keeps the survey pattern on modify by default", async () => {
    signedIn();
    const { user, state } = setup(withSectorSearch());
    await openMission(user);
    await user.click(screen.getByRole("button", { name: "Modify" }));
    expect(
      await screen.findByText(
        /flies: sector search: landmark school-side, radius 4 m\. Kept unless/,
      ),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Pattern")).toHaveValue("sector_search");
    expect(screen.getByLabelText("Landmark")).toHaveValue("school-side");
    expect(screen.getByLabelText("Radius (m)")).toHaveValue(4);
    await user.click(
      screen.getByRole("button", { name: "Save as a new revision" }),
    );
    await waitFor(() =>
      expect(posts(state, `/missions/${MISSION_ID}/review`)).toHaveLength(1),
    );
    expect(
      posts(state, `/missions/${MISSION_ID}/review`)[0].body.mission.survey,
    ).toEqual({
      pattern: "sector_search",
      landmark_id: "school-side",
      radius_m: 4,
    });
  });

  it("can fly the zone's lawnmower instead of the proposed pattern", async () => {
    signedIn();
    const { user, state } = setup(withSectorSearch());
    await openMission(user);
    await user.click(screen.getByRole("button", { name: "Modify" }));
    await user.selectOptions(
      await screen.findByLabelText("Pattern"),
      "Lawnmower over the whole zone",
    );
    expect(screen.queryByLabelText("Landmark")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Radius (m)")).not.toBeInTheDocument();
    expect(screen.getByText(/Saving changes it/)).toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: "Save as a new revision" }),
    );
    await waitFor(() =>
      expect(posts(state, `/missions/${MISSION_ID}/review`)).toHaveLength(1),
    );
    expect(
      posts(state, `/missions/${MISSION_ID}/review`)[0].body.mission,
    ).not.toHaveProperty("survey");
  });

  it("offers a lawnmower mission every permitted pattern, with catalog references and bounded defaults", async () => {
    signedIn();
    const { user, state } = setup();
    await openMission(user);
    await user.click(screen.getByRole("button", { name: "Modify" }));
    const picker = await screen.findByLabelText("Pattern");
    expect(picker).toHaveValue("lawnmower");
    expect(screen.getByText(/flies: the zone's lawnmower/)).toBeInTheDocument();
    expect(
      within(picker)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual([
      "Lawnmower over the whole zone",
      "Expanding square",
      "Perimeter sweep",
      "Sector search",
      "Corridor scan",
    ]);

    await user.selectOptions(picker, "Expanding square");
    const landmark = screen.getByLabelText("Landmark");
    expect(
      within(landmark)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual(["Staging pad (staging-pad)", "School side (school-side)"]);
    const spacing = screen.getByLabelText("Track spacing (m)");
    const legs = screen.getByLabelText("Legs");
    expect(spacing).toHaveValue(2);
    expect(spacing).toHaveAttribute("min", "1.5");
    expect(spacing).toHaveAttribute("max", "4");
    expect(spacing).toHaveAccessibleDescription("1.5–4 m, default 2 m");
    expect(legs).toHaveValue(8);
    expect(legs).toHaveAttribute("step", "1");
    expect(legs).toHaveAccessibleDescription("4–16, default 8");

    await user.selectOptions(landmark, "school-side");
    await user.clear(legs);
    await user.type(legs, "6");
    await user.click(
      screen.getByRole("button", { name: "Save as a new revision" }),
    );
    await waitFor(() =>
      expect(posts(state, `/missions/${MISSION_ID}/review`)).toHaveLength(1),
    );
    expect(
      posts(state, `/missions/${MISSION_ID}/review`)[0].body.mission.survey,
    ).toEqual({
      pattern: "expanding_square",
      landmark_id: "school-side",
      track_spacing_m: 2,
      max_legs: 6,
    });
    // The new revision shows the backend's compiled route, its hash and the sketch's landmark.
    expect(
      await screen.findByText(/Route and limits \(revision 2\)/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Expanding square from School side (school-side): 6 legs, 2 m spacing",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(/expanding_square\/1/)).toBeInTheDocument();
    expect(screen.getByText("sha256:" + "2".repeat(64))).toBeInTheDocument();
    expect(screen.getByText(/◆ landmark/)).toBeInTheDocument();
  });

  it("starts each pattern at its catalog defaults and can return to the kept one", async () => {
    signedIn();
    const { user, state } = setup(withSectorSearch());
    await openMission(user);
    await user.click(screen.getByRole("button", { name: "Modify" }));
    const radius = await screen.findByLabelText("Radius (m)");
    await user.clear(radius);
    await user.type(radius, "3");
    const picker = screen.getByLabelText("Pattern");
    await user.selectOptions(picker, "Perimeter sweep");
    expect(screen.getByLabelText("Inset from the boundary (m)")).toHaveValue(2);
    expect(
      screen.getByText("demo-zone-a's catalog flies this loop 2 times."),
    ).toBeInTheDocument();
    await user.selectOptions(picker, "Corridor scan");
    expect(screen.getByLabelText("Corridor")).toHaveValue("school-axis");
    expect(screen.getByLabelText("Width (m)")).toHaveValue(4);
    // Back to the revision's own pattern: its reviewed settings, not the edit or the defaults.
    await user.selectOptions(picker, "Sector search");
    expect(screen.getByLabelText("Radius (m)")).toHaveValue(4);
    expect(
      screen.getByText(/Kept unless you choose another/),
    ).toBeInTheDocument();
    await user.selectOptions(picker, "Corridor scan");
    await user.click(
      screen.getByRole("button", { name: "Save as a new revision" }),
    );
    await waitFor(() =>
      expect(posts(state, `/missions/${MISSION_ID}/review`)).toHaveLength(1),
    );
    expect(
      posts(state, `/missions/${MISSION_ID}/review`)[0].body.mission.survey,
    ).toEqual({
      pattern: "corridor_scan",
      corridor_id: "school-axis",
      width_m: 4,
    });
  });

  it("does not send a setting outside the catalog bounds", async () => {
    signedIn();
    const { user, state } = setup(withSectorSearch());
    await openMission(user);
    await user.click(screen.getByRole("button", { name: "Modify" }));
    const radius = await screen.findByLabelText("Radius (m)");
    await user.clear(radius);
    await user.type(radius, "9");
    expect(radius).toBeInvalid();
    await user.click(
      screen.getByRole("button", { name: "Save as a new revision" }),
    );
    expect(posts(state, `/missions/${MISSION_ID}/review`)).toHaveLength(0);
  });

  it("shows the backend's refusal beside the setting it names", async () => {
    signedIn();
    const state = withSectorSearch();
    const detail =
      "a sector search of radius 6 m around school-side leaves demo-zone-a's 2 m edge margin; at most 4 m fits there: choose a smaller radius_m";
    state.failNext.set(`POST /missions/${MISSION_ID}/review`, {
      status: 422,
      body: { schema_version: 1, reason: "out_of_envelope", detail },
    });
    const { user } = setup(state);
    await openMission(user);
    await user.click(screen.getByRole("button", { name: "Modify" }));
    const radius = await screen.findByLabelText("Radius (m)");
    await user.clear(radius);
    await user.type(radius, "6");
    await user.click(
      screen.getByRole("button", { name: "Save as a new revision" }),
    );
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(detail);
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    expect(radius).toHaveAttribute("aria-invalid", "true");
    expect(radius).toHaveAccessibleDescription(`2–8 m, default 4 m ${detail}`);
    // The form stays open with the operator's value, and no revision was made.
    expect(radius).toHaveValue(6);
    expect(
      screen.getByText(/Route and limits \(revision 1\)/),
    ).toBeInTheDocument();
  });

  it("defers and rejects through the review contract", async () => {
    signedIn();
    const { user, state } = setup();
    await openMission(user);
    await user.click(screen.getByRole("button", { name: "Defer" }));
    await user.type(
      within(await screen.findByRole("dialog")).getByLabelText(/Note/),
      "weather",
    );
    await user.click(
      within(screen.getByRole("dialog")).getByRole("button", { name: "Defer" }),
    );
    await screen.findByRole("button", { name: "Reopen" });
    expect(posts(state, `/missions/${MISSION_ID}/review`)[0].body).toEqual({
      action: "defer",
      expected_revision: 1,
      note: "weather",
    });
    await user.click(screen.getByRole("button", { name: "Reject" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", {
        name: "Reject",
      }),
    );
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Reopen" })).toBeNull(),
    );
    expect(screen.getAllByText("Rejected").length).toBeGreaterThan(0);
  });

  it("shows why dispatch was refused", async () => {
    signedIn();
    const state = makeState();
    state.mission.status = "approved";
    state.mission.readiness = {
      ...state.mission.readiness,
      ready: false,
      problems: [
        { code: "telemetry_stale", detail: "uav-1: no telemetry for 30 s" },
      ],
    };
    const { user } = setup(state);
    window.location.hash = `#/missions/${MISSION_ID}`;
    await screen.findByRole("heading", {
      level: 1,
      name: /Survey demo-zone-a/,
    });
    expect(screen.getByText(/Not ready/)).toBeInTheDocument();
    expect(screen.getByText("telemetry stale")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Dispatch" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", {
        name: "Dispatch",
      }),
    );
    expect(
      await screen.findByText(/not ready: telemetry_stale/),
    ).toBeInTheDocument();
    // The confirmation closes so the backend's reason is visible.
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("works from the keyboard: open a decision, cancel with Escape", async () => {
    signedIn();
    const { user } = setup();
    await openMission(user);
    const approve = screen.getByRole("button", { name: "Approve" });
    approve.focus();
    await user.keyboard("{Enter}");
    expect(
      await screen.findByRole("dialog", { name: "Approve this mission?" }),
    ).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });
});

describe("supervising a flight", () => {
  it("keeps the live flight and its abort while a past run is browsed, without false notifications", async () => {
    const shown: string[] = [];
    class FakeNotification {
      static permission = "granted";
      static requestPermission = async () => "granted";
      onclick: (() => void) | null = null;
      constructor(title: string) {
        shown.push(title);
      }
      close() {}
    }
    vi.stubGlobal("Notification", FakeNotification);
    signedIn();
    const state = makeState();
    state.mission.status = "dispatched";
    state.mission.executions = [execution("started")];
    const PAST = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
    state.pastRun = {
      ...state.run,
      run_id: PAST,
      label: "yesterday",
      status: "ended",
      ended_at: "2026-11-06T18:00:00Z",
    };
    state.extraMissions = [
      {
        ...structuredClone(state.mission),
        mission_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
        run_id: PAST,
        status: "pending_review",
        executions: [],
      },
    ];
    const { user } = setup(state);
    await screen.findByRole("article", { name: "Active flight" });

    await user.selectOptions(screen.getByLabelText("Show run"), PAST);
    expect(await screen.findByText("Past run")).toBeInTheDocument();
    await waitFor(() =>
      expect(
        state.calls.some((c) => c.path === `/missions?run_id=${PAST}`),
      ).toBe(true),
    );
    const flight = screen.getByRole("article", { name: "Active flight" });
    expect(
      within(flight).getByRole("button", { name: "Abort flight" }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("region", { name: /Needs your review \(1\)/ }),
    ).toBeInTheDocument(); // the past run's pending mission is listed …
    expect(shown).not.toContain("New mission to review"); // … but is not "new"

    // A new proposal in the active run is still noticed while browsing the past run.
    state.extraMissions.push({
      ...structuredClone(state.mission),
      mission_id: "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
      run_id: RUN_ID,
      status: "pending_review",
      executions: [],
    });
    await waitFor(() => expect(shown).toContain("New mission to review"), {
      timeout: 7000,
    });
  }, 15_000);

  it("shows live state and telemetry, flags uncertainty and aborts on confirmation", async () => {
    signedIn();
    const state = makeState();
    state.mission.status = "dispatched";
    state.mission.executions = [execution("started")];
    state.uav = {
      ...state.uav,
      armed: true,
      landed: false,
      flight_mode: "OFFBOARD",
      speed_m_s: 2.1,
    };
    state.uav.position = {
      frame_id: "mission_enu",
      east_m: -4.5,
      north_m: -4.5,
      up_m: 5,
    };
    const { user } = setup(state);
    const flight = await screen.findByRole("article", {
      name: "Active flight",
    });
    expect(within(flight).getByText("Flying")).toBeInTheDocument();
    expect(
      within(flight).getByText("-4.5 m, -4.5 m, 5.0 m"),
    ).toBeInTheDocument();
    expect(within(flight).getByText("2.1 m/s")).toBeInTheDocument();

    state.mission.executions = [
      execution("uncertain", { uncertain_reason: "uav-1 telemetry is stale" }),
    ];
    expect(
      await within(flight).findByRole("alert", {}, { timeout: 3000 }),
    ).toHaveTextContent("uav-1 telemetry is stale");
    await waitFor(() => expect(document.title).toBe("⚠ ARGUS"));

    await user.selectOptions(
      within(flight).getByLabelText("Abort action"),
      "land_here",
    );
    await user.click(
      within(flight).getByRole("button", { name: "Abort flight" }),
    );
    const dialog = await screen.findByRole("dialog", {
      name: "Abort and land here?",
    });
    await user.click(
      within(dialog).getByRole("button", { name: "Abort flight" }),
    );
    await waitFor(() =>
      expect(
        state.calls.find(
          (c) => c.method === "POST" && c.path.endsWith("/abort"),
        )?.body,
      ).toEqual({ action: "land_here" }),
    );
    expect(
      await within(flight).findByText(/Abort requested \(land here\)/),
    ).toBeInTheDocument();
  });

  it("keeps the last data and says so when the backend becomes unreachable", async () => {
    signedIn();
    const state = makeState();
    setup(state);
    const review = await screen.findByRole("region", {
      name: /Needs your review \(1\)/,
    });
    state.offline = true;
    expect(
      await within(review).findByRole("alert", {}, { timeout: 7000 }),
    ).toHaveTextContent(/cannot be reached.*Last data/);
    expect(
      within(review).getByRole("link", { name: /Survey demo-zone-a/ }),
    ).toBeInTheDocument();
  }, 10000);
});

describe("operator tools", () => {
  it("creates a manual mission for review", async () => {
    signedIn();
    const { user, state } = setup();
    await user.click(
      await screen.findByRole("link", { name: "New manual mission" }),
    );
    const objective = await screen.findByLabelText("Objective");
    await user.type(objective, "Check the clinic roof");
    await user.click(await screen.findByLabelText(/Family of four stranded/));
    await user.click(screen.getByRole("button", { name: "Create for review" }));
    await waitFor(() =>
      expect(posts(state, "/missions/manual")).toHaveLength(1),
    );
    const sent = posts(state, "/missions/manual")[0].body;
    expect(sent).toMatchObject({
      objective: "Check the clinic roof",
      zone_id: "demo-zone-a",
      uav_ids: ["uav-1"],
      task_classes: ["zone_survey"],
      interruption_policy: "complete_approved_route",
      limits: {
        min_altitude_m: 3,
        max_altitude_m: 10,
        max_speed_m_s: 3,
        max_duration_sim_s: 600,
      },
    });
    expect(sent.source_report_ids).toHaveLength(1);
    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Check the clinic roof",
      }),
    ).toBeInTheDocument();
  });

  it("creates a manual mission with a chosen survey pattern", async () => {
    signedIn();
    const { user, state } = setup();
    await user.click(
      await screen.findByRole("link", { name: "New manual mission" }),
    );
    await user.type(await screen.findByLabelText("Objective"), "Scan the axis");
    expect(screen.queryByText(/revision under review/)).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Pattern"), "Corridor scan");
    const width = screen.getByLabelText("Width (m)");
    await user.clear(width);
    await user.type(width, "6");
    await user.click(screen.getByRole("button", { name: "Create for review" }));
    await waitFor(() =>
      expect(posts(state, "/missions/manual")).toHaveLength(1),
    );
    expect(posts(state, "/missions/manual")[0].body.survey).toEqual({
      pattern: "corridor_scan",
      corridor_id: "school-axis",
      width_m: 6,
    });
  });

  it("starts a run and asks OpenClaw to analyze now", async () => {
    signedIn();
    const state = makeState();
    state.run = null;
    const { user } = setup(state);
    expect(
      await screen.findByText(/No active run — nothing is recorded/),
    ).toBeInTheDocument();
    await user.type(screen.getByLabelText("Run label"), "night watch");
    await user.click(
      screen.getByRole("button", { name: "Quick run (unconfigured)" }),
    );
    await waitFor(() =>
      expect(posts(state, "/runs")[0]?.body).toEqual({ label: "night watch" }),
    );
    await user.click(
      await screen.findByRole("button", { name: "Analyze now" }),
    );
    expect(await screen.findByText(/Analysis requested/)).toBeInTheDocument();
    expect(posts(state, "/agent/analyze")).toHaveLength(1);
  });

  it("lists the mission's sightings read-only on its page, with each description's state and model label", async () => {
    signedIn();
    const state = makeState();
    state.sightings = [
      sighting(),
      sighting({
        observation_id: "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
        capture_time_ns: 48_000_000_000,
        estimate_status: "unresolved",
        position_enu_m: null,
        unresolved_reason: "depth_unavailable",
        picture: "frame",
        annotation: {
          ...sighting().annotation,
          status: "skipped",
          reason: "queue_full",
          answer: null,
          raw_output: null,
        },
      }),
    ];
    flownMissionPage(state);
    setup(state);
    const panel = await screen.findByRole("region", {
      name: /Sightings \(2\)/,
    });
    expect(
      await within(panel).findByText(/E 11.8 m, N -10.1 m, U 2.8 m/),
    ).toBeInTheDocument();
    expect(within(panel).getByText("Described")).toBeInTheDocument();
    expect(
      within(panel).getByText(/Person: yes; on: roof/),
    ).toBeInTheDocument();
    expect(
      within(panel).getByText(/Position unresolved: depth unavailable/),
    ).toBeInTheDocument();
    expect(within(panel).getByText("Not described")).toBeInTheDocument();
    expect(within(panel).getByText(/queue full/)).toBeInTheDocument();
    expect(
      within(panel).getAllByText("development model, not admitted"),
    ).toHaveLength(2);
    expect(
      await within(panel).findByRole("img", {
        name: "The crop the model described",
      }),
    ).toHaveAttribute("src", "data:image/png;base64,iVBORw0KGgo=");
    expect(within(panel).queryByRole("button")).toBeNull(); // read-only
    expect(
      state.calls.filter((c) => c.method !== "GET" && c.path.includes("sight")),
    ).toHaveLength(0);
  });

  it("labels descriptions made after landing next to in-flight ones (#162)", async () => {
    signedIn();
    const state = makeState();
    state.sightings = [
      sighting(),
      sighting({
        observation_id: "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
        capture_time_ns: 48_000_000_000,
        confidence: 0.21,
        annotation: {
          ...sighting().annotation,
          annotation_id: "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
          kind: "after_landing",
        },
      }),
      sighting({
        observation_id: "ffffffff-ffff-4fff-8fff-ffffffffffff",
        capture_time_ns: 40_000_000_000,
        annotation_requests: 2,
        annotation: {
          ...sighting().annotation,
          annotation_id: "abababab-abab-4bab-8bab-abababababab",
          kind: "after_landing",
          status: "skipped",
          reason: "run_ended",
          answer: null,
          raw_output: null,
        },
      }),
    ];
    flownMissionPage(state);
    setup(state);
    const panel = await screen.findByRole("region", {
      name: /Sightings \(3\)/,
    });
    expect(await within(panel).findByText("Described")).toBeInTheDocument();
    expect(
      within(panel).getByText("Described after landing"),
    ).toBeInTheDocument();
    expect(
      within(panel).getByText("Not described after landing"),
    ).toBeInTheDocument();
    expect(within(panel).getByText(/run ended/)).toBeInTheDocument();
  });

  it("shows live-synchronized sightings with depth and description pending, and the vehicle's refusals", async () => {
    signedIn();
    const state = makeState();
    state.sightings = [
      sighting({
        estimate_status: "unresolved",
        position_enu_m: null,
        unresolved_reason: "depth_pending",
        depth: "pending",
        source: "live-sync",
        picture: "frame",
        annotation: {
          ...sighting().annotation,
          status: "pending",
          answer: null,
          finished_at: null,
        },
      }),
    ];
    state.syncStreams = [
      {
        stream_id: "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
        uav_id: "uav-1",
        acked_through: 412,
        highest_received: 412,
        entries: { applied: 400, waiting: 3 },
        kinds: { sighting: 20 },
        waiting: { awaiting_pose: 3 },
        excluded: {},
        refused: [],
        vehicle_refusals: { buffer_full: 2 },
        journal: { used_bytes: 107374182, limit_bytes: 2147483648 },
        stages: {},
        last_contact_at: "2026-12-11T09:00:00Z",
      },
    ];
    flownMissionPage(state);
    setup(state);
    const panel = await screen.findByRole("region", {
      name: /Sightings \(1\)/,
    });
    expect(await within(panel).findByText("Depth pending")).toBeInTheDocument();
    expect(within(panel).getByText("Description pending")).toBeInTheDocument();
    const line = await within(panel).findByTestId("sync-line");
    expect(line).toHaveTextContent(/received through entry 412/);
    expect(line).toHaveTextContent(/3 waiting/);
    expect(line).toHaveTextContent(/vehicle buffer 5.0 % of 2.0 GB/);
    expect(line).toHaveTextContent(/2 refused: buffer full/);
  });

  it("shows only this mission's sightings and the sync line of its own UAV (#165)", async () => {
    signedIn();
    const state = makeState();
    const OTHER = "dededede-dede-4ede-8ede-dededededede";
    const OUTSIDE = "cdcdcdcd-cdcd-4dcd-8dcd-cdcdcdcdcdcd";
    state.sightings = [
      sighting(),
      sighting({ observation_id: OTHER, capture_time_ns: 70_000_000_000 }),
      sighting({ observation_id: OUTSIDE, capture_time_ns: 90_000_000_000 }),
    ];
    // One from another mission's flight, one outside every flight window.
    state.sightingMission = {
      [OTHER]: "abababab-abab-4bab-8bab-abababababab",
      [OUTSIDE]: null,
    };
    state.syncStreams = [
      syncStream("uav-1", "dddddddd-dddd-4ddd-8ddd-dddddddddddd"),
      syncStream("uav-2", "edededed-eded-4ded-8ded-edededededed"),
    ];
    flownMissionPage(state);
    setup(state);
    const panel = await screen.findByRole("region", {
      name: /Sightings \(1\)/,
    });
    expect(await within(panel).findByText("t = 55.5 s")).toBeInTheDocument();
    expect(within(panel).queryByText("t = 70.0 s")).toBeNull();
    expect(within(panel).queryByText("t = 90.0 s")).toBeNull();
    const lines = await within(panel).findAllByTestId("sync-line");
    expect(lines).toHaveLength(1);
    expect(lines[0]).toHaveTextContent(
      /Live sync from uav-1: received through entry 41/,
    );
    expect(
      state.calls.some((c) => c.path === `/sightings?mission_id=${MISSION_ID}`),
    ).toBe(true);
  });

  it("says a mission that was never dispatched has not flown yet", async () => {
    signedIn();
    const state = makeState();
    state.sightings = [sighting()];
    state.sightingMission = { [sighting().observation_id]: null };
    window.location.hash = `#/missions/${MISSION_ID}`;
    setup(state);
    const panel = await screen.findByRole("region", {
      name: /Sightings \(0\)/,
    });
    expect(within(panel).getByText(/Not flown yet/)).toBeInTheDocument();
    expect(within(panel).queryByTestId("sync-line")).toBeNull();
  });

  it("refreshes the mission's sightings every 5 s during the flight", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      signedIn();
      const state = makeState();
      state.mission.status = "dispatched";
      state.mission.executions = [execution("started")];
      state.sightings = [sighting()];
      window.location.hash = `#/missions/${MISSION_ID}`;
      setup(state);
      await screen.findByRole("region", { name: /Sightings \(1\)/ });
      state.sightings = [
        sighting({
          observation_id: "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
          capture_time_ns: 60_000_000_000,
        }),
        sighting(),
      ];
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5000);
      });
      const panel = await screen.findByRole("region", {
        name: /Sightings \(2\)/,
      });
      expect(within(panel).getByText("t = 60.0 s")).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps only a sightings count and a link to the latest mission on the home page (#165)", async () => {
    signedIn();
    const state = makeState();
    state.mission.status = "completed";
    state.mission.executions = [execution("completed")];
    state.sightings = [
      sighting(),
      sighting({ observation_id: "cccccccc-cccc-4ccc-8ccc-cccccccccccc" }),
    ];
    // Outside every flight window, yet counted in the run.
    state.sightingMission = { "cccccccc-cccc-4ccc-8ccc-cccccccccccc": null };
    const { user } = setup(state);
    const line = await screen.findByTestId("sightings-summary");
    expect(line).toHaveTextContent(/2 sightings in this run/);
    expect(screen.queryByRole("region", { name: /^Sightings/ })).toBeNull();
    expect(screen.queryByRole("img")).toBeNull();
    expect(state.calls.some((c) => c.path.endsWith("/picture"))).toBe(false);
    const link = within(line).getByRole("link", {
      name: /Latest mission: Survey demo-zone-a/,
    });
    expect(link).toHaveAttribute("href", `#/missions/${MISSION_ID}`);
    await user.click(link);
    expect(
      await screen.findByRole("region", { name: /Sightings \(1\)/ }),
    ).toBeInTheDocument();
  });

  it("links the home summary to the flying mission during a flight", async () => {
    signedIn();
    const state = makeState();
    state.mission.status = "dispatched";
    state.mission.executions = [execution("started")];
    state.sightings = [sighting()];
    setup(state);
    const line = await screen.findByTestId("sightings-summary");
    expect(line).toHaveTextContent(/1 sighting in this run/);
    expect(
      within(line).getByRole("link", {
        name: /Flying now: Survey demo-zone-a/,
      }),
    ).toBeInTheDocument();
  });
});
