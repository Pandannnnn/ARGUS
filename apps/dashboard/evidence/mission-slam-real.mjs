// UI-SLM01 (#167) real session: a mission page's SLAM section and path over recorded data.
// docs/evidence/ui-slm01.md records a run of it. Read-only: it signs in, opens one mission
// page and reads the API; it approves, dispatches and changes nothing.
//
// Not a CI test and not a dependency of the dashboard. Prerequisites:
//   - a backend started by hand on a copy of a run's database (for example #101's
//     data/runs/qa01-live-2), with an operator who has a dashboard password;
//   - the dashboard dev server pointed at it (ARGUS_API_URL=http://127.0.0.1:<port>);
//   - Playwright installed somewhere (PLAYWRIGHT_DIR) with its Chromium.
//
//   CONSOLE_URL=http://127.0.0.1:5267 USERNAME=… PASSWORD=… MISSION_ID=… OUT=data/slm01/real \
//   PLAYWRIGHT_DIR=/path/with/node_modules node apps/dashboard/evidence/mission-slam-real.mjs
//
// It saves the mission's SLAM view, the mission's sightings and their comparison, and
// screenshots of the SLAM section and the route sketch at a desktop and a phone size.

/* eslint-disable no-await-in-loop -- the two page sizes run in turn by design */
import { mkdirSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";

const require = createRequire(
  join(resolve(process.env.PLAYWRIGHT_DIR ?? "."), "/"),
);
const { chromium } = require("playwright");

const ROOT = resolve(import.meta.dirname, "../../..");
const URL = process.env.CONSOLE_URL ?? "http://127.0.0.1:5173";
const OUT = resolve(ROOT, process.env.OUT ?? "data/slm01/real");
const MISSION = process.env.MISSION_ID;
if (!MISSION) throw new Error("set MISSION_ID");
mkdirSync(OUT, { recursive: true });

const log = [];
const note = (text) => {
  const line = `${new Date().toISOString()} ${text}`;
  log.push(line);
  process.stdout.write(`${line}\n`);
};
const save = (name, body) =>
  writeFileSync(join(OUT, name), JSON.stringify(body, null, 2));

async function api(token, method, path, body) {
  const response = await fetch(`${URL}/api/v1${path}`, {
    method,
    headers: {
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
  const json = await response.json();
  if (!response.ok)
    throw new Error(`${method} ${path}: ${response.status} ${json.detail}`);
  return json;
}

const username = process.env.USERNAME ?? "operator";
const password = process.env.PASSWORD ?? "";
const login = await api(null, "POST", "/auth/login", { username, password });
const token = login.token;

// The API's answers: the SLAM view, and the mission's sightings for the placement check.
let started = Date.now();
const flights = await api(token, "GET", `/missions/${MISSION}/slam`);
note(`GET /missions/${MISSION}/slam: ${Date.now() - started} ms (first read)`);
started = Date.now();
await api(token, "GET", `/missions/${MISSION}/slam`);
note(`GET /missions/${MISSION}/slam: ${Date.now() - started} ms (second read)`);
save("slam.json", flights);
const sightings = await api(token, "GET", `/sightings?mission_id=${MISSION}`);
const [flight] = flights;
const inWindow = sightings.filter(
  (s) =>
    s.uav_id === flight.uav_id &&
    s.capture_time_ns >= flight.window.start_ns &&
    (flight.window.end_ns === null ||
      s.capture_time_ns <= flight.window.end_ns),
);
const reasons = {};
for (const s of inWindow)
  if (s.estimate_status !== "resolved")
    reasons[s.unresolved_reason] = (reasons[s.unresolved_reason] ?? 0) + 1;
const fromSightings = {
  sightings: inWindow.length,
  placed: inWindow.filter((s) => s.estimate_status === "resolved").length,
  reasons,
};
const same =
  fromSightings.sightings === flight.placement.sightings &&
  fromSightings.placed === flight.placement.placed &&
  JSON.stringify(Object.entries(reasons).toSorted()) ===
    JSON.stringify(Object.entries(flight.placement.reasons).toSorted());
save("placement-check.json", {
  slam_view: flight.placement,
  sightings_api: fromSightings,
  same,
});
note(
  `placement: SLAM view ${JSON.stringify(flight.placement)}; sightings API ${JSON.stringify(fromSightings)}; same=${same}`,
);
note(
  `state ${flight.tracking}, session ${flight.session?.index}/${flight.sessions.length}, ` +
    `${flight.resets.length} resets (${flight.resets.map((r) => r.unplaced_sightings).join(", ")} unplaced), ` +
    `path ${flight.path.drawn_poses}/${flight.path.poses} poses in ${flight.path.segments.length} segment(s), ` +
    `${flight.path.points} points, breaks ${flight.path.breaks.map((b) => b.reason).join(", ")}`,
);

const browser = await chromium.launch({ headless: process.env.HEADED !== "1" });
for (const [label, options] of [
  ["desktop", { viewport: { width: 1440, height: 1000 } }],
  [
    "phone",
    {
      viewport: { width: 390, height: 844 },
      isMobile: true,
      hasTouch: true,
      deviceScaleFactor: 2,
    },
  ],
]) {
  const context = await browser.newContext(options);
  const page = await context.newPage();
  await page.goto(URL);
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByRole("button", { name: "Sign out" }).waitFor();
  await page.goto(`${URL}/#/missions/${MISSION}`);
  const slam = page.getByRole("region", { name: "SLAM" });
  await slam.getByText("Sightings placed").waitFor();
  await slam.screenshot({ path: join(OUT, `${label}-slam.png`) });
  const route = page.locator("#route-title").locator("xpath=../..");
  await route.scrollIntoViewIfNeeded();
  await route.screenshot({ path: join(OUT, `${label}-route.png`) });
  await page.screenshot({
    path: join(OUT, `${label}-page.png`),
    fullPage: true,
  });
  const lines = await page.getByTestId("slam-path").count();
  const text = await slam.innerText();
  writeFileSync(join(OUT, `${label}-slam.txt`), text);
  note(`${label}: ${lines} SLAM path element(s) drawn; section text saved`);
  await context.close();
}
await browser.close();
writeFileSync(join(OUT, "session.log"), `${log.join("\n")}\n`);
