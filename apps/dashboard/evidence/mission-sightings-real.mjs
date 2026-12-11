// UI-SGT01 (#165) real session: a recorded run's sightings on its mission page, and the home
// page's summary line, against a real backend. docs/evidence/ui-sgt01.md has the steps and
// records a run of it. Read-only: it starts nothing, approves nothing and never dispatches.
//
// Not a CI test and not a dependency of the dashboard. Prerequisites:
//   - the backend, started by hand on a migrated COPY of a recorded run's database (with its
//     data directory for the pictures), and an operator with a dashboard password
//     (argus-admin principals set-password);
//   - the dashboard dev server pointed at it (ARGUS_API_URL=http://127.0.0.1:<port>);
//   - Playwright installed somewhere (PLAYWRIGHT_DIR) with its Chromium.
//
//   CONSOLE_URL=http://127.0.0.1:5173 USERNAME=… PASSWORD=… OUT=data/runs/ui-sgt01/real \
//   PLAYWRIGHT_DIR=/path/with/node_modules node apps/dashboard/evidence/mission-sightings-real.mjs
//
// Sequence: read back the run's and each mission's sightings from the API → on a desktop page,
// choose the run in the run bar, check the home page has the summary line and no Sightings
// panel, follow its link → the mission page's Sightings section (cards, pictures, the
// not-admitted label, the sync line) → the same mission page at a phone size.

/* eslint-disable no-await-in-loop -- each mission is read back in turn */
import { mkdirSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";

const require = createRequire(
  join(resolve(process.env.PLAYWRIGHT_DIR ?? "."), "/"),
);
const { chromium } = require("playwright");

const ROOT = resolve(import.meta.dirname, "../../..");
const URL = process.env.CONSOLE_URL ?? "http://127.0.0.1:5173";
const OUT = resolve(ROOT, process.env.OUT ?? "data/runs/ui-sgt01/real");
const HEADED = process.env.HEADED === "1";
mkdirSync(OUT, { recursive: true });

const log = [];
const note = (text) => {
  const line = `${new Date().toISOString()} ${text}`;
  log.push(line);
  process.stdout.write(`${line}\n`);
};
const save = (name, body) =>
  writeFileSync(join(OUT, name), JSON.stringify(body, null, 2));

/** The backend API with the operator's session (read-back only). */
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

const login = await api(null, "POST", "/auth/login", {
  username: process.env.USERNAME ?? "operator",
  password: process.env.PASSWORD ?? "",
});
const token = login.token;
const runs = await api(token, "GET", "/runs");
const run = process.env.RUN_ID
  ? runs.find((r) => r.run_id === process.env.RUN_ID)
  : runs[0];
if (!run) throw new Error("no run to show");
const missions = await api(token, "GET", `/missions?run_id=${run.run_id}`);
const runSightings = await api(token, "GET", `/sightings?run_id=${run.run_id}`);
const summary = {
  run_id: run.run_id,
  run_label: run.label,
  run_sightings: runSightings.length,
  missions: [],
};
for (const mission of missions) {
  const view = await api(token, "GET", `/missions/${mission.mission_id}`);
  const own = await api(
    token,
    "GET",
    `/sightings?mission_id=${mission.mission_id}`,
  );
  const times = own.map((s) => s.capture_time_ns);
  summary.missions.push({
    mission_id: mission.mission_id,
    objective: mission.objective,
    status: mission.status,
    executions: view.executions.map((e) => ({
      execution_id: e.execution_id,
      uav_id: e.uav_id,
      state: e.state,
    })),
    sightings: own.length,
    first_capture_s: times.length ? Math.min(...times) / 1e9 : null,
    last_capture_s: times.length ? Math.max(...times) / 1e9 : null,
  });
  note(`mission ${mission.mission_id}: ${own.length} sightings`);
}
note(`run ${run.run_id}: ${runSightings.length} sightings`);
save("summary.json", summary);

const browser = await chromium.launch({ headless: !HEADED });
const views = {
  desktop: { viewport: { width: 1440, height: 1000 } },
  phone: {
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
    deviceScaleFactor: 2,
  },
};

async function open(view) {
  const context = await browser.newContext(views[view]);
  const page = await context.newPage();
  page.on("console", (message) => {
    if (message.type() === "error")
      note(`${view} console error: ${message.text()}`);
  });
  await page.goto(URL);
  await page.getByLabel("Username").fill(process.env.USERNAME ?? "operator");
  await page.getByLabel("Password").fill(process.env.PASSWORD ?? "");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByText(/Signed in as/).waitFor();
  return page;
}

async function shot(page, view, name) {
  const file = join(OUT, `${name}-${view}.png`);
  await page.screenshot({ path: file, fullPage: true });
  note(`screenshot ${file}`);
}

const sightingsSection = (page) =>
  page.getByRole("region", { name: /^Sightings \(\d+\)/ });

/** Wait for the section and the first picture, and read what it shows. */
async function readSection(page) {
  const section = sightingsSection(page);
  await section.waitFor({ timeout: 60_000 });
  await section.locator("img.sighting-picture").first().waitFor({
    timeout: 60_000,
  });
  return {
    title: await section.getByRole("heading").first().textContent(),
    cards: await section.locator("ul.sightings > li").count(),
    pictures: await section.locator("img.sighting-picture").count(),
    model_labels: await section.locator(".model-label").count(),
    sync_lines: await section.getByTestId("sync-line").allTextContents(),
    more: await section.getByText(/older sighting\(s\) not shown/).count(),
  };
}

const desktop = await open("desktop");
try {
  await desktop.getByLabel("Show run").selectOption(run.run_id);
  const line = desktop.getByTestId("sightings-summary");
  await line.waitFor({ timeout: 60_000 });
  summary.home = {
    line: await line.textContent(),
    sightings_panel_on_home: await sightingsSection(desktop).count(),
    pictures_on_home: await desktop.locator("img.sighting-picture").count(),
  };
  await shot(desktop, "desktop", "01-home-summary");
  const link = line.getByRole("link");
  summary.home.link = await link.getAttribute("href");
  await link.click();
  summary.mission_page = await readSection(desktop);
  await shot(desktop, "desktop", "02-mission-sightings");
  await sightingsSection(desktop).screenshot({
    path: join(OUT, "03-mission-sightings-section-desktop.png"),
  });
} finally {
  save("summary.json", summary);
}

const phone = await open("phone");
await phone.goto(`${URL}/${summary.home.link}`);
summary.phone = await readSection(phone);
await sightingsSection(phone).screenshot({
  path: join(OUT, "04-mission-sightings-section-phone.png"),
});
save("summary.json", summary);
writeFileSync(join(OUT, "session.log"), `${log.join("\n")}\n`);
await browser.close();
