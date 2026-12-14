/** Run setup (M2-UI01) against a controlled API (not evidence of the real backend). */
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../../app/App";
import {
  installFakeApi,
  makeState,
  signedIn,
  type FakeState,
} from "../../test/fakeApi";
import {
  CONFIGURED_RUN_ID,
  LAUNCH_1,
  NOT_LAUNCHED,
  PROFILE_ID,
  READY,
  READY_NO_SLAM,
  SETTINGS,
  SLAM_MISMATCH,
  profileView,
  verification,
} from "../../test/fakeRunSetup";

/** A signed-in operator on Run setup, with no run active and (optionally) saved profiles. */
function setup(configure: (state: FakeState) => void = () => undefined) {
  const state = makeState();
  state.run = null;
  configure(state);
  installFakeApi(state);
  signedIn();
  window.location.hash = "#/setup";
  const user = userEvent.setup();
  render(<App />);
  return { state, user };
}

const withProfile = (state: FakeState) => {
  state.setup.profiles = [profileView()];
};

const calls = (state: FakeState, method: string, path: string) =>
  state.calls.filter((c) => c.method === method && c.path === path);

async function chooseProfile(user: ReturnType<typeof userEvent.setup>) {
  await user.selectOptions(
    await screen.findByLabelText("Saved profile"),
    await screen.findByRole("option", { name: /Dev A \(revision 1\)/ }),
  );
  await screen.findByRole("button", { name: "Rename" });
}

async function prepared(user: ReturnType<typeof userEvent.setup>) {
  await chooseProfile(user);
  await user.click(screen.getByRole("button", { name: "Prepare launch" }));
  await screen.findByRole("heading", { name: "Resolved run settings" });
}

const readBlob = (blob: Blob) =>
  new Promise<string>((resolve) => {
    const reader = new FileReader();
    reader.addEventListener("load", () => resolve(String(reader.result)));
    reader.readAsText(blob);
  });

const startButton = () =>
  within(screen.getByRole("region", { name: "5. Start run" })).getByRole(
    "button",
    { name: "Start run" },
  );
const checklist = () =>
  within(screen.getByRole("region", { name: "4. Readiness" }));

afterEach(() => {
  vi.useRealTimers();
});

describe("Run setup page", () => {
  it("is in the console nav and guides through the five steps", async () => {
    const { user } = setup();
    window.location.hash = "";
    await user.click(await screen.findByRole("link", { name: "Run setup" }));
    expect(
      await screen.findByRole("heading", { level: 1, name: "Run setup" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Run setup" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    const steps = screen.getByRole("list", { name: "Setup steps" });
    expect(
      within(steps)
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual([
      "Current: 1. Profile",
      "2. Prepare launch",
      "3. Launch by hand",
      "4. Readiness",
      "5. Start run",
    ]);
    expect(startButton()).toBeDisabled();
    // The run bar's unconfigured start is named apart from the configured Start run.
    expect(screen.getAllByRole("button", { name: "Start run" })).toEqual([
      startButton(),
    ]);
    expect(
      screen.getByRole("button", { name: "Quick run (unconfigured)" }),
    ).toBeInTheDocument();
    // No approval shortcut and no takeoff anywhere on the page.
    expect(
      screen.queryByRole("button", { name: /approve|dispatch|take ?off/i }),
    ).toBeNull();
  });

  it("fills every dropdown from the catalog and shows unavailable choices disabled with the reason", async () => {
    const { user } = setup();
    await user.click(
      await screen.findByRole("button", { name: "New profile" }),
    );

    const slam = await screen.findByLabelText("SLAM configuration");
    const vins = within(slam).getByRole("option", { name: /VINS-Fusion/ });
    const kimera = within(slam).getByRole("option", { name: /Kimera-VIO/ });
    expect(vins).toBeDisabled();
    expect(kimera).toBeDisabled();
    expect(
      within(slam).getByRole("option", { name: /ORB-SLAM3/ }),
    ).not.toBeDisabled();
    // No SLAM (#190) is offered first and is the new profile's choice.
    expect(within(slam).getAllByRole("option")[0]).toHaveTextContent("No SLAM");
    expect(slam).toHaveDisplayValue("No SLAM");
    expect(
      screen.getByText(/closed no loop in this scene/),
    ).toBeInTheDocument();
    expect(screen.getByText(/#112, M3/)).toBeInTheDocument();

    const scene = screen.getByLabelText("Flood scene");
    expect(
      within(scene).getByRole("option", { name: /flood-eval-a/ }),
    ).toBeDisabled();
    expect(
      screen.getByText(/development scenes only \(sealed evaluation scenes/),
    ).toBeInTheDocument();

    const size = screen.getByLabelText("UAVs in the run");
    expect(within(size).getByRole("option", { name: "1 UAV" })).toBeEnabled();
    for (const name of [/2 UAVs/, /3 UAVs/])
      expect(within(size).getByRole("option", { name })).toBeDisabled();
    expect(
      screen.getAllByText(/support 1 UAV in this milestone/).length,
    ).toBeGreaterThan(0);

    const mode = screen.getByLabelText("Run mode");
    expect(within(mode).getByRole("option", { name: /Replay/ })).toBeDisabled();

    // The UAV list is the registry; there is no free-text path or tuning control.
    expect(
      within(screen.getByLabelText("UAV")).getAllByRole("option"),
    ).toHaveLength(1);
    expect(screen.queryByLabelText(/path|tuning|nFeatures/i)).toBeNull();
    // Only the profile name is typed.
    expect(
      within(screen.getByRole("main"))
        .getAllByRole("textbox")
        .map((box) => box.id),
    ).toHaveLength(
      2, // the profile name and the run label
    );
  });

  it("creates a profile from the dropdowns after the backend checks it", async () => {
    const { state, user } = setup();
    await user.click(
      await screen.findByRole("button", { name: "New profile" }),
    );
    // The backend's check names the empty name at the name field.
    expect(
      await screen.findByText(/String should have at least 1 character/),
    ).toBeInTheDocument();
    await user.type(screen.getByLabelText("Profile name"), "Dev B overcast");
    await user.selectOptions(
      screen.getByLabelText("Flood scene"),
      "flood-dev-b",
    );
    await user.selectOptions(
      screen.getByLabelText("Scene variant"),
      "overcast",
    );
    await user.selectOptions(screen.getByLabelText("Look-back window"), "3600");
    await user.click(
      screen.getByRole("checkbox", { name: "synthetic-barangay" }),
    );
    expect(
      await screen.findByText(
        "The backend resolves every choice in this profile.",
      ),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save profile" }));

    expect(
      await screen.findByText('Created profile "Dev B overcast".'),
    ).toBeInTheDocument();
    expect(calls(state, "POST", "/run-profiles")[0].body).toEqual({
      name: "Dev B overcast",
      settings: {
        mode: "interactive",
        uav_ids: ["uav-1"],
        scenario: { scene_id: "flood-dev-b", variant: "overcast" },
        reports: {
          monitor_id: "demo",
          max_age_s: 3600,
          sources: ["synthetic-ndrrmc"],
        },
        slam: null, // No SLAM, the default for new profiles (#190)
      },
    });
    expect(
      await screen.findByRole("option", {
        name: /Dev B overcast \(revision 1\)/,
      }),
    ).toBeInTheDocument();
  });

  it("lists the backend's problems at the field they name, and its refusal on save", async () => {
    const { state, user } = setup((s) => {
      s.setup.checkProblems = [
        {
          path: "slam.configuration_id",
          code: "not_admitted",
          detail: "orbslam3-stereo-inertial-v1 admission is pending (#91)",
        },
      ];
    });
    await user.click(
      await screen.findByRole("button", { name: "New profile" }),
    );
    await user.type(screen.getByLabelText("Profile name"), "Pending");
    const slam = screen.getByLabelText("SLAM configuration");
    await waitFor(() => expect(slam).toHaveAttribute("aria-invalid", "true"));
    const notes = document.getElementById(
      slam.getAttribute("aria-describedby")!,
    )!;
    expect(notes).toHaveTextContent(
      "slam.configuration_id (not_admitted): orbslam3-stereo-inertial-v1 admission is pending (#91)",
    );
    // Unchecking every source is the backend's call too: it reports the empty filter.
    await user.click(
      screen.getByRole("checkbox", { name: "synthetic-barangay" }),
    );
    await user.click(
      screen.getByRole("checkbox", { name: "synthetic-ndrrmc" }),
    );
    expect(
      await screen.findByText(/Tuple should have at least 1 item/),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save profile" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /does not resolve.*admission is pending \(#91\).*unresolved_reference, HTTP 422/,
    );
    expect(state.setup.profiles).toHaveLength(0);
  });

  it("edits, renames, duplicates and exports a saved profile", async () => {
    const { state, user } = setup(withProfile);
    const created = vi.fn(() => "blob:profile");
    vi.stubGlobal(
      "URL",
      Object.assign(URL, {
        createObjectURL: created,
        revokeObjectURL: vi.fn(),
      }),
    );
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => undefined);
    await chooseProfile(user);

    // Edit → Save (optimistic revision).
    await user.selectOptions(
      screen.getByLabelText("Scene variant"),
      "occluded",
    );
    expect(screen.getByRole("button", { name: "Rename" })).toBeDisabled();
    expect(
      screen.getByText(/Save or discard your changes to the profile first/),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(
      await screen.findByText('Saved "Dev A" as revision 2.'),
    ).toBeInTheDocument();
    expect(
      calls(state, "PUT", `/run-profiles/${PROFILE_ID}/settings`)[0].body,
    ).toMatchObject({
      expected_revision: 1,
      settings: { scenario: { variant: "occluded" } },
    });

    // Rename.
    const name = await screen.findByLabelText("Name");
    await user.clear(name);
    await user.type(name, "Dev A occluded");
    await user.click(screen.getByRole("button", { name: "Rename" }));
    expect(
      await screen.findByText('Renamed to "Dev A occluded".'),
    ).toBeInTheDocument();
    expect(
      calls(state, "POST", `/run-profiles/${PROFILE_ID}/rename`)[0].body,
    ).toEqual({ expected_revision: 2, name: "Dev A occluded" });

    // Export downloads the backend's document.
    await user.click(screen.getByRole("button", { name: "Export JSON" }));
    await waitFor(() => expect(click).toHaveBeenCalled());
    const blob = (created.mock.calls[0] as unknown as [Blob])[0];
    expect(JSON.parse(await readBlob(blob))).toMatchObject({
      format: "argus-run-profile",
      name: "Dev A occluded",
    });

    // Duplicate selects the new copy.
    await user.click(screen.getByRole("button", { name: "Duplicate" }));
    expect(
      await screen.findByText('Duplicated as "Dev A occluded (copy)".'),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Saved profile")).toHaveDisplayValue(
      "Dev A occluded (copy) (revision 1)",
    );
    click.mockRestore();
  });

  it("shows a stale-revision refusal instead of overwriting", async () => {
    const { state, user } = setup(withProfile);
    await chooseProfile(user);
    state.setup.profiles[0].revision = 3; // someone else saved meanwhile
    await user.selectOptions(
      screen.getByLabelText("Scene variant"),
      "overcast",
    );
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "profile 'Dev A' changed since it was loaded; reload it (stale_revision, HTTP 409)",
    );
  });

  it("imports a valid file as a new profile and lists per-field problems of an invalid one", async () => {
    const { state, user } = setup(withProfile);
    const input = await screen.findByLabelText("Import a profile file (JSON)");

    const bad = {
      format: "argus-run-profile",
      schema_version: 1,
      name: "Elsewhere",
      settings: {
        uav_ids: ["uav-7"],
        scenario: { scene_id: "flood-eval-a", variant: "baseline" },
        reports: { monitor_id: "demo" },
        slam: { configuration_id: "orbslam3-stereo-inertial-v1" },
      },
    };
    await user.upload(
      input,
      new File([JSON.stringify(bad)], "elsewhere.json", {
        type: "application/json",
      }),
    );
    const refusal = await screen.findByText(/elsewhere.json was not imported/);
    const box = within(refusal.closest("div")!);
    expect(box.getByText(/scenario.scene_id/).closest("li")).toHaveTextContent(
      "scenario.scene_id (unsupported): flood-eval-a is in the evaluation split",
    );
    expect(box.getByText(/uav_ids\[0\]/).closest("li")).toHaveTextContent(
      "uav_ids[0] (missing): uav-7 is not a registered UAV",
    );
    expect(calls(state, "POST", "/run-profiles/import")).toHaveLength(0);

    await user.upload(
      input,
      new File(["{not json"], "broken.json", { type: "application/json" }),
    );
    expect(
      await screen.findByText(/broken.json is not a JSON file/),
    ).toBeInTheDocument();
    expect(calls(state, "POST", "/run-profiles/import")).toHaveLength(0);

    const good = { ...bad, name: "Dev A", settings: profileView().settings };
    await user.upload(
      input,
      new File([JSON.stringify(good)], "dev-a.json", {
        type: "application/json",
      }),
    );
    expect(
      await screen.findByText(
        'Imported dev-a.json as a new profile, "Dev A (2)".',
      ),
    ).toBeInTheDocument();
    expect(state.setup.profiles.map((p) => p.name)).toEqual([
      "Dev A",
      "Dev A (2)",
    ]);
  });

  it("prepares the launch and offers each command to copy", async () => {
    const { state, user } = setup(withProfile);
    const writeText = vi.fn(async (text: string) => {
      state.setup.clipboard.push(text);
    });
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });
    await prepared(user);
    expect(
      calls(
        state,
        "POST",
        `/run-profiles/${PROFILE_ID}/launch-configuration`,
      )[0].body,
    ).toEqual({ expected_revision: 1 });
    expect(
      within(
        screen.getByRole("region", { name: "2. Prepare launch" }),
      ).getByText("flood_dev_a_baseline", { selector: "code" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "3. Launch by hand" }),
    ).toHaveFocus();

    await user.click(
      screen.getByRole("button", {
        name: "Copy command (uav-1: PX4 SITL, Gazebo and executor)",
      }),
    );
    expect(state.setup.clipboard[0]).toContain("sitl_executor.sh external");
    expect(state.setup.clipboard[0]).toContain("<uav-1 executor token>");
    await user.click(
      screen.getByRole("button", {
        name: "Copy monitor file (Report monitor)",
      }),
    );
    expect(JSON.parse(state.setup.clipboard[1])).toMatchObject({
      max_age_s: 21600,
    });
    expect(screen.getAllByText("Copied.").length).toBeGreaterThan(0);
  });

  it("refuses to prepare a profile that does not resolve, with the backend's reason", async () => {
    const { state, user } = setup((s) => {
      s.setup.profiles = [
        profileView({
          problems: [
            {
              path: "uav_ids[0]",
              code: "missing",
              detail: "uav-1 is not a registered UAV",
            },
          ],
        }),
      ];
    });
    state.failNext.set(
      `POST /run-profiles/${PROFILE_ID}/launch-configuration`,
      {
        status: 422,
        body: {
          schema_version: 1,
          reason: "unresolved_reference",
          detail:
            "profile 'Dev A' does not resolve: uav_ids[0]: missing: uav-1 is not a registered UAV",
        },
      },
    );
    await user.selectOptions(
      await screen.findByLabelText("Saved profile"),
      await screen.findByRole("option", { name: /does not resolve here/ }),
    );
    expect(
      await screen.findByText(
        "This profile does not resolve on this installation now:",
      ),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Prepare launch" }));
    expect(
      await screen.findByText(
        /Preparing was refused: profile 'Dev A' does not resolve/,
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Resolved run settings" }),
    ).toBeNull();
  });
});

describe("readiness checklist", () => {
  it("shows each component's status with the backend's fix and keeps Start disabled", async () => {
    const { user } = setup(withProfile);
    await prepared(user);
    const list = await checklist().findByRole("list");
    const items = within(list).getAllByRole("listitem");
    expect(items.map((item) => item.textContent)).toEqual([
      expect.stringMatching(/^Prepared configuration.*OK$/),
      expect.stringMatching(/^Report monitor.*OK$/),
      expect.stringMatching(
        /uav-1: telemetry \(Fleet\).*Missing.*no telemetry from uav-1; is its executor running\?/,
      ),
      expect.stringMatching(
        /uav-1: runtime report.*Missing.*has reported no runtime identity/,
      ),
      expect.stringMatching(
        /uav-1: executor.*Not checked yet.*Checked once uav-1: runtime report arrives/,
      ),
      expect.stringMatching(/uav-1: Gazebo world.*Not checked yet/),
      expect.stringMatching(/uav-1: SLAM adapter.*Not checked yet/),
    ]);
    expect(checklist().getByText("Not ready: 2 problems")).toBeInTheDocument();
    expect(startButton()).toBeDisabled();
    expect(
      screen.getByText(
        "Start is enabled when the backend reports every component OK.",
      ),
    ).toBeInTheDocument();
    expect(
      within(screen.getByRole("list", { name: "Setup steps" })).getByText(
        /3\. Launch by hand/,
      ),
    ).toHaveAttribute("aria-current", "step");
  });

  it.each([
    [
      "mismatch",
      SLAM_MISMATCH,
      "uav-1: SLAM adapter",
      "Mismatch",
      /settings_sha256 is 'sha256:9240f283'/,
    ],
    [
      "stale",
      verification(
        [
          {
            component: "uav-1.runtime",
            code: "stale",
            detail:
              "the last runtime report is 12 s old (limit 5 s); is the executor running?",
          },
        ],
        ["uav-1.executor", "uav-1.scenario", "uav-1.slam"],
      ),
      "uav-1: runtime report",
      "Stale",
      /12 s old/,
    ],
    [
      "unavailable",
      verification([
        {
          component: "report_monitor",
          code: "unavailable",
          detail:
            "the backend runs no report monitor; start it with ARGUS_REPORT_MONITOR set",
        },
      ]),
      "Report monitor",
      "Unavailable",
      /runs no report monitor/,
    ],
    [
      "changed configuration",
      verification([
        {
          component: "configuration",
          code: "mismatch",
          detail:
            "the profile now resolves to sha256:2222, not the prepared sha256:1111; prepare again",
        },
      ]),
      "Prepared configuration",
      "Mismatch",
      /prepare again/,
    ],
  ])("names a %s with its fix", async (_name, answer, label, status, fix) => {
    const { user } = setup((s) => {
      withProfile(s);
      s.setup.verification = answer;
    });
    await prepared(user);
    const item = (await checklist().findByText(label)).closest("li")!;
    expect(item).toHaveTextContent(status);
    expect(item).toHaveTextContent(fix);
    expect(startButton()).toBeDisabled();
  });

  it("refreshes every 5 s and on Check now, then enables Start once ready", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { state, user } = setup(withProfile);
    const verify = () =>
      calls(state, "POST", `/run-profiles/${PROFILE_ID}/launch-verification`);
    await prepared(user);
    await checklist().findByText("Not ready: 2 problems");
    const first = verify().length;
    expect(verify()[0].body).toEqual({
      expected_revision: 1,
      launch_sha256: LAUNCH_1,
    });

    state.setup.verification = SLAM_MISMATCH;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    await checklist().findByText("Not ready: 1 problem");
    expect(verify().length).toBe(first + 1);

    state.setup.verification = READY;
    await user.click(checklist().getByRole("button", { name: "Check now" }));
    await checklist().findByText("Ready to start");
    expect(verify().length).toBe(first + 2);
    expect(startButton()).toBeEnabled();
  });

  it("shows a failed check and keeps Start disabled", async () => {
    const { state, user } = setup((s) => {
      withProfile(s);
      s.setup.verification = READY;
    });
    await prepared(user);
    await checklist().findByText("Ready to start");
    expect(startButton()).toBeEnabled();
    state.failNext.set(`POST /run-profiles/${PROFILE_ID}/launch-verification`, {
      status: 409,
      body: {
        schema_version: 1,
        reason: "stale_revision",
        detail: "profile 'Dev A' changed since it was loaded; reload it",
      },
    });
    await user.click(checklist().getByRole("button", { name: "Check now" }));
    expect(
      await checklist().findByText(
        /The check failed: profile 'Dev A' changed.*Prepare the launch again\./,
      ),
    ).toBeInTheDocument();
    expect(startButton()).toBeDisabled();
  });
});

describe("starting the configured run", () => {
  it("starts with the prepared launch and lands on the mission screen with the frozen settings", async () => {
    const { state, user } = setup((s) => {
      withProfile(s);
      s.setup.verification = READY;
    });
    await prepared(user);
    await checklist().findByText("Ready to start");
    const label = screen.getByLabelText("Run label (optional)");
    expect(label).toHaveValue("Dev A");
    await user.clear(label);
    await user.type(label, "ui01 session");
    await user.click(startButton());

    await screen.findByRole("heading", {
      level: 1,
      name: "Mission supervision",
    });
    expect(window.location.hash).toBe("#/");
    expect(calls(state, "POST", "/runs")[0].body).toEqual({
      label: "ui01 session",
      profile_id: PROFILE_ID,
      profile_revision: 1,
      launch_sha256: LAUNCH_1,
    });
    const panel = await screen.findByRole("region", {
      name: "Run configuration (fixed at start)",
    });
    expect(
      await within(panel).findByText(/flood_dev_a_baseline/),
    ).toBeInTheDocument();
    expect(
      within(panel).getByText(/orbslam3-stereo-inertial-v1 \(admitted, #91\)/),
    ).toBeInTheDocument();
    expect(
      await within(panel).findByText("Runtime matches"),
    ).toBeInTheDocument();
    expect(state.run.run_id).toBe(CONFIGURED_RUN_ID);
    // Starting approved nothing and dispatched nothing.
    expect(state.calls.some((c) => /approve|dispatch/.test(c.path))).toBe(
      false,
    );
  });

  it.each([
    [
      "not_ready",
      "the running components do not match the prepared configuration: uav-1.slam: mismatch: settings_sha256 is 'sha256:9240f283…'",
    ],
    [
      "hash_mismatch",
      "the profile now resolves to sha256:2222, not the prepared sha256:1111; prepare again, relaunch from the new instructions and verify",
    ],
  ])(
    "shows a last-moment %s refusal exactly and stays on the checklist",
    async (reason, detail) => {
      const { state, user } = setup((s) => {
        withProfile(s);
        s.setup.verification = READY;
        s.setup.startRefusal = { status: 409, reason, detail };
      });
      await prepared(user);
      await checklist().findByText("Ready to start");
      const before = calls(
        state,
        "POST",
        `/run-profiles/${PROFILE_ID}/launch-verification`,
      ).length;
      await user.click(startButton());
      const alert = await screen.findByText(
        `The backend refused the start (${reason}): ${detail}`,
      );
      expect(alert).toHaveFocus();
      expect(window.location.hash).toBe("#/setup");
      expect(
        screen.getByRole("heading", { level: 1, name: "Run setup" }),
      ).toBeInTheDocument();
      // The checklist is asked again at once.
      await waitFor(() =>
        expect(
          calls(
            state,
            "POST",
            `/run-profiles/${PROFILE_ID}/launch-verification`,
          ).length,
        ).toBeGreaterThan(before),
      );
      expect(state.run).toBeNull();
    },
  );

  it("does not offer Start while another run is active", async () => {
    const { user } = setup((s) => {
      withProfile(s);
      s.setup.verification = READY;
      s.run = { ...makeState().run, label: "demo" };
    });
    await prepared(user);
    await checklist().findByText("Ready to start");
    expect(startButton()).toBeDisabled();
    expect(
      screen.getByText(
        /A run is already active \("demo"\)\. End it from the run bar first\./,
      ),
    ).toBeInTheDocument();
  });

  it("shows drift of an active configured run on the mission screen", async () => {
    const { user } = setup((s) => {
      withProfile(s);
      s.setup.verification = READY;
      s.setup.runtime = {
        matches: false,
        problems: [
          {
            component: "uav-1.slam",
            code: "stale",
            detail:
              "the SLAM adapter's identity is 9 s old; is the adapter running?",
          },
        ],
      };
    });
    await prepared(user);
    await checklist().findByText("Ready to start");
    await user.click(startButton());
    const panel = await screen.findByRole("region", {
      name: "Run configuration (fixed at start)",
    });
    expect(await within(panel).findByText("Runtime drift")).toBeInTheDocument();
    expect(within(panel).getByText(/identity is 9 s old/)).toBeInTheDocument();
  });
});

describe("unconfigured runs", () => {
  it("leave the mission screen without a run configuration panel", async () => {
    const state = makeState();
    installFakeApi(state);
    signedIn();
    render(<App />);
    await screen.findByRole("heading", {
      level: 1,
      name: "Mission supervision",
    });
    expect(
      screen.queryByRole("region", {
        name: "Run configuration (fixed at start)",
      }),
    ).toBeNull();
    expect(NOT_LAUNCHED.verified).toBe(false);
  });
});

/** A saved profile with no SLAM (#190). */
const noSlam = (state: FakeState) => {
  state.setup.profiles = [
    profileView({ settings: { ...structuredClone(SETTINGS), slam: null } }),
  ];
};

describe("no SLAM (#190)", () => {
  it("switches between No SLAM and ORB-SLAM3 and saves the chosen configuration", async () => {
    const { state, user } = setup();
    await user.click(
      await screen.findByRole("button", { name: "New profile" }),
    );
    await user.type(screen.getByLabelText("Profile name"), "With ORB");
    const slam = screen.getByLabelText("SLAM configuration");
    await user.selectOptions(slam, "orbslam3-stereo-inertial-v1");
    await user.selectOptions(slam, "No SLAM");
    expect(slam).toHaveDisplayValue("No SLAM");
    await user.selectOptions(slam, "orbslam3-stereo-inertial-v1");
    await screen.findByText(
      "The backend resolves every choice in this profile.",
    );
    await user.click(screen.getByRole("button", { name: "Save profile" }));
    await screen.findByText('Created profile "With ORB".');
    expect(calls(state, "POST", "/run-profiles")[0].body.settings.slam).toEqual(
      { configuration_id: "orbslam3-stereo-inertial-v1" },
    );
  });

  it("keeps an existing ORB-SLAM3 profile's selection", async () => {
    const { user } = setup(withProfile);
    await chooseProfile(user);
    expect(screen.getByLabelText("SLAM configuration")).toHaveDisplayValue(
      /ORB-SLAM3 stereo-inertial \(orbslam3-stereo-inertial-v1\)/,
    );
  });

  it("prepares with no ORB-SLAM3 step, a checklist without a SLAM line, and starts", async () => {
    const { state, user } = setup((s) => {
      noSlam(s);
      s.setup.verification = READY_NO_SLAM;
    });
    await chooseProfile(user);
    expect(screen.getByLabelText("SLAM configuration")).toHaveDisplayValue(
      "No SLAM",
    );
    await user.click(screen.getByRole("button", { name: "Prepare launch" }));
    await screen.findByRole("heading", { name: "Resolved run settings" });
    expect(
      screen.getByText("No SLAM: sightings are recorded unplaced"),
    ).toBeInTheDocument();
    expect(screen.queryByText("Pinned SLAM settings")).toBeNull();
    expect(screen.queryByRole("heading", { name: /SLAM adapter/ })).toBeNull();
    expect(screen.queryByText(/run_adapter\.sh/)).toBeNull();
    const items = within(await checklist().findByRole("list")).getAllByRole(
      "listitem",
    );
    expect(items).toHaveLength(6);
    expect(items.map((item) => item.textContent).join(" ")).not.toMatch(
      /SLAM adapter/,
    );
    await checklist().findByText("Ready to start");
    await user.click(startButton());
    await screen.findByRole("heading", {
      level: 1,
      name: "Mission supervision",
    });
    expect(calls(state, "POST", "/runs")[0].body.profile_id).toBe(PROFILE_ID);
    const panel = await screen.findByRole("region", {
      name: "Run configuration (fixed at start)",
    });
    expect(
      await within(panel).findByText(
        "No SLAM: sightings are recorded unplaced",
      ),
    ).toBeInTheDocument();
  });

  it("needs no SLAM configuration for a complete set of choices", async () => {
    const { user } = setup((s) => {
      s.setup.catalog.slam = s.setup.catalog.slam.filter(
        (choice: { pipeline: string }) =>
          choice.pipeline !== "orbslam3_stereo_inertial",
      );
    });
    await user.click(
      await screen.findByRole("button", { name: "New profile" }),
    );
    expect(await screen.findByLabelText("Profile name")).toBeInTheDocument();
    expect(screen.queryByText(/admitted SLAM configuration/)).toBeNull();
  });
});
