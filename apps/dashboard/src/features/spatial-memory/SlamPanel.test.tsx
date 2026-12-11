/** UI-SLM01 (#167): SLAM on the mission page, against a controlled API (not evidence of the
 * real backend; see test_slam_view.py and the real session in docs/evidence/ui-slm01.md). */
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  MISSION_ID,
  execution,
  installFakeApi,
  makeState,
  signedIn,
  slamFlight,
} from "../../test/fakeApi";
import App from "../../app/App";
import type { SlamView } from "../../shared/api/types";
import { RouteSketch } from "../missions/RouteSketch";
import { SlamPanel } from "./SlamPanel";

const S = 1_000_000_000;

function panel(flight: SlamView, flights: SlamView[] = [flight]) {
  render(
    <SlamPanel
      flights={flights}
      updatedAt={Date.now()}
      polledAt={Date.now()}
      error={undefined}
    />,
  );
  return screen.getByRole("region", { name: "SLAM" });
}

describe("the SLAM panel", () => {
  it("shows the tracking state, the map session and a warning per reset with its unplaced sightings", () => {
    const region = panel(slamFlight());
    expect(within(region).getByText("Tracking")).toBeInTheDocument();
    expect(region).toHaveTextContent("since t = 220.0 s");
    expect(region).toHaveTextContent("SLAM data updated 1 s ago");
    expect(region).toHaveTextContent(
      "Map session 2 of 2 (413bd872), started by a reset at t = 217.0 s",
    );
    expect(
      within(region).getByText(/Not aligned: its positions stay unresolved/),
    ).toBeInTheDocument();
    const resets = within(region).getByRole("list", { name: "Map resets" });
    expect(resets).toHaveTextContent("Map reset at t = 217.0 s");
    expect(resets).toHaveTextContent("14 sightings left unplaced");
  });

  it("shows placed and unplaced sightings with their reasons, and the path's breaks", () => {
    const region = panel(slamFlight());
    expect(region).toHaveTextContent(
      "5 of 20 placed in the mission frame · 15 unplaced: session reset 14, depth unavailable 1",
    );
    expect(region).toHaveTextContent(
      "20 of 40 SLAM poses drawn on the route sketch",
    );
    expect(region).toHaveTextContent(
      "Break after t = 180.0 s until t = 200.0 s: no SLAM poses",
    );
    expect(region).toHaveTextContent(
      "Break after t = 210.0 s to the end: a new map session with no alignment (20 poses not drawn)",
    );
  });

  it("marks degraded as a warning", () => {
    const degraded = panel(slamFlight({ tracking: "degraded" }));
    expect(within(degraded).getByText("Degraded")).toHaveClass("status-warn");
  });

  it("marks lost as a failure", () => {
    const lost = panel(slamFlight({ tracking: "lost" }));
    expect(within(lost).getByText("Lost")).toHaveClass("status-bad");
  });

  it("says when SLAM data is stale during a flight", () => {
    const region = panel(slamFlight({ freshness: "stale", age_s: 42 }));
    expect(within(region).getByRole("alert")).toHaveTextContent(
      "No new SLAM data for 42 s: the SLAM adapter or the link may be silent. Last record at t = 230.0 s.",
    );
  });

  it("says when there is no SLAM data at all, and when the flight has ended", () => {
    const none = panel(
      slamFlight({
        freshness: "no_data",
        tracking: null,
        session: null,
        sessions: [],
        resets: [],
        path: { ...slamFlight().path, poses: 0, segments: [], breaks: [] },
      }),
    );
    expect(within(none).getByRole("status")).toHaveTextContent(
      "No SLAM data No SLAM record of uav-1 covers this flight yet.",
    );
  });

  it("says the flight ended instead of calling old data stale", () => {
    const region = panel(
      slamFlight({
        freshness: "ended",
        age_s: 300,
        window: { start_ns: 100 * S, end_ns: 512 * S, ended: true },
      }),
    );
    expect(within(region).queryByRole("alert")).toBeNull();
    expect(region).toHaveTextContent("Flight ended at t = 512.0 s");
  });

  it("names earlier flights it does not show", () => {
    const region = panel(slamFlight(), [slamFlight(), slamFlight()]);
    expect(region).toHaveTextContent(
      "1 earlier flight of this mission not shown.",
    );
  });
});

describe("the route sketch", () => {
  it("draws each aligned segment on its own, so a break stays a gap", () => {
    render(
      <RouteSketch
        polygon={[
          [-10, -10],
          [10, -10],
          [10, 10],
          [-10, 10],
        ]}
        route={null}
        slamPath={[
          [
            [-9, -9],
            [9, -9],
          ],
          [
            [9, -5],
            [-9, -5],
          ],
        ]}
      />,
    );
    const lines = screen.getAllByTestId("slam-path");
    expect(lines).toHaveLength(2);
    expect(lines[0].getAttribute("points")).toBe("-9,9 9,9");
    expect(lines[1].getAttribute("points")).toBe("9,5 -9,5");
    expect(
      screen.getByRole("img", { name: /SLAM's estimated path in 2 segments/ }),
    ).toBeInTheDocument();
  });
});

describe("the mission page", () => {
  it("polls the mission's SLAM during the flight and draws its path next to the route", async () => {
    signedIn();
    const state = makeState();
    state.mission.status = "dispatched";
    state.mission.executions = [execution("started")];
    state.slam = [slamFlight()];
    installFakeApi(state);
    window.location.hash = `#/missions/${MISSION_ID}`;
    render(<App />);
    const region = await screen.findByRole("region", { name: "SLAM" });
    expect(await within(region).findByText("Tracking")).toBeInTheDocument();
    expect(await screen.findAllByTestId("slam-path")).toHaveLength(2);

    // A new reset arrives during the flight: the page follows without a reload.
    state.slam = [
      slamFlight({
        tracking: "lost",
        resets: [
          ...slamFlight().resets,
          {
            ...slamFlight().resets[0],
            time_ns: 260 * S,
            unplaced_sightings: 3,
          },
        ],
      }),
    ];
    expect(
      await within(region).findByText("Lost", {}, { timeout: 4000 }),
    ).toBeInTheDocument();
    expect(region).toHaveTextContent("Map reset at t = 260.0 s");
    expect(
      state.calls.some((c) => c.path === `/missions/${MISSION_ID}/slam`),
    ).toBe(true);
  });

  it("shows no SLAM panel and asks for none before the mission has flown", async () => {
    signedIn();
    const state = makeState();
    installFakeApi(state);
    window.location.hash = `#/missions/${MISSION_ID}`;
    render(<App />);
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByRole("region", { name: "SLAM" })).toBeNull();
    expect(state.calls.some((c) => c.path.endsWith("/slam"))).toBe(false);
  });
});
