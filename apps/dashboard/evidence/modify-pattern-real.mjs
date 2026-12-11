// MIS-PAT02 (#163) real session: choose the survey pattern on Modify against a real backend.
// docs/evidence/mis-pat02.md records a run of it. No flight: it approves one revision at the
// end and never dispatches, so nothing takes off.
//
// Not a CI test and not a dependency of the dashboard. Prerequisites:
//   - the backend, started by hand, with an operator who has a dashboard password
//     (argus-admin principals set-password) and the demo-zone-a catalog;
//   - the dashboard dev server pointed at it (ARGUS_API_URL=http://127.0.0.1:<port>);
//   - Playwright installed somewhere (PLAYWRIGHT_DIR) with its Chromium.
//
//   CONSOLE_URL=http://127.0.0.1:5173 USERNAME=… PASSWORD=… OUT=data/pat02/real \
//   PLAYWRIGHT_DIR=/path/with/node_modules node apps/dashboard/evidence/modify-pattern-real.mjs
//
// Sequence: start a run if none is active → create a manual lawnmower mission → on a desktop
// page Modify it to each permitted pattern in turn (catalog defaults, one landmark changed),
// saving each as a new revision → a sector search that does not fit (refused beside the
// setting) → back to the lawnmower → modify to a sector search and approve it → on a phone-size
// page, Modify by keyboard only. Screenshots and the backend's answers go to OUT.

/* eslint-disable no-await-in-loop -- each revision is saved in turn by design */
import { mkdirSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";

const require = createRequire(
  join(resolve(process.env.PLAYWRIGHT_DIR ?? "."), "/"),
);
const { chromium } = require("playwright");

const ROOT = resolve(import.meta.dirname, "../../..");
const URL = process.env.CONSOLE_URL ?? "http://127.0.0.1:5173";
const OUT = resolve(ROOT, process.env.OUT ?? "data/pat02/real");
const ZONE = process.env.ZONE_ID ?? "demo-zone-a";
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

/** The backend API with the operator's session (for setup and read-back only). */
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
if (!runs.some((r) => r.status === "active"))
  await api(token, "POST", "/runs", { label: "mis-pat02 dashboard session" });
const zones = await api(token, "GET", "/zones");
const zone = zones.find((z) => z.zone_id === ZONE);
save("zone.json", zone);
const mission = await api(token, "POST", "/missions/manual", {
  objective: "MIS-PAT02: lawnmower mission to modify",
  zone_id: ZONE,
  uav_ids: [zone.uav_ids[0]],
  task_classes: ["zone_survey"],
  limits: zone.caps,
});
note(`mission ${mission.mission_id} (lawnmower, revision 1)`);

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
  await page.goto(`${URL}/#/missions/${mission.mission_id}`);
  return page;
}

async function shot(page, view, name) {
  const file = join(OUT, `${name}-${view}.png`);
  await page.screenshot({ path: file, fullPage: true });
  note(`screenshot ${file}`);
}

const revisionHeading = (page, n) =>
  page.getByRole("heading", { name: `Route and limits (revision ${n})` });

/** Save the open Modify form and wait for the backend's new revision. */
async function saveRevision(page, n) {
  await page.getByRole("button", { name: "Save as a new revision" }).click();
  await revisionHeading(page, n).waitFor({ timeout: 15_000 });
  const view = await api(token, "GET", `/missions/${mission.mission_id}`);
  const current = view.revisions.at(-1);
  return {
    revision: current.revision,
    survey: current.envelope.survey ?? null,
    pattern: current.route.pattern,
    generator: current.route.generator_version,
    waypoints: current.route.waypoints.length,
    length_m: current.route.length_m,
    route_hash: current.route_hash,
    authorization_hash: current.authorization_hash,
  };
}

const summary = { mission_id: mission.mission_id, revisions: [] };
const desktop = await open("desktop");
try {
  await revisionHeading(desktop, 1).waitFor();
  await desktop.getByRole("button", { name: "Modify" }).click();
  const picker = desktop.getByLabel("Pattern");
  summary.picker_options = await picker
    .locator("option")
    .evaluateAll((options) => options.map((o) => o.textContent));
  summary.lawnmower_default = await picker.inputValue();
  await shot(desktop, "desktop", "01-modify-lawnmower");

  // Every permitted pattern in turn, at the catalog defaults.
  let n = 1;
  const patterns = zone.survey_patterns.slice(1).map((c) => c.pattern);
  for (const [i, pattern] of patterns.entries()) {
    if (i > 0) await desktop.getByRole("button", { name: "Modify" }).click();
    await desktop.getByLabel("Pattern").selectOption(pattern);
    if (pattern === "sector_search")
      await desktop.getByLabel("Landmark").selectOption("school-side");
    await shot(desktop, "desktop", `02-${pattern}-form`);
    n += 1;
    const saved = await saveRevision(desktop, n);
    summary.revisions.push(saved);
    note(`revision ${n}: ${saved.generator}, route hash ${saved.route_hash}`);
    await shot(desktop, "desktop", `03-${pattern}-revision`);
  }

  // A sector search that does not fit: the backend's refusal beside the radius.
  await desktop.getByRole("button", { name: "Modify" }).click();
  await desktop.getByLabel("Pattern").selectOption("sector_search");
  await desktop.getByLabel("Landmark").selectOption("school-side");
  await desktop.getByLabel("Radius (m)").fill("6");
  await desktop.getByRole("button", { name: "Save as a new revision" }).click();
  const refusal = desktop.getByRole("alert");
  await refusal.waitFor();
  summary.refusal = {
    text: await refusal.textContent(),
    radius_invalid: await desktop
      .getByLabel("Radius (m)")
      .getAttribute("aria-invalid"),
    revisions_after: (
      await api(token, "GET", `/missions/${mission.mission_id}`)
    ).revisions.length,
  };
  await shot(desktop, "desktop", "04-refused-radius");

  // Back to the lawnmower: the survey is cleared.
  await desktop.getByLabel("Pattern").selectOption("lawnmower");
  n += 1;
  summary.revisions.push(await saveRevision(desktop, n));
  await shot(desktop, "desktop", "05-lawnmower-again");

  // Sector search at its defaults, then approve exactly that revision (no dispatch).
  await desktop.getByRole("button", { name: "Modify" }).click();
  await desktop.getByLabel("Pattern").selectOption("sector_search");
  n += 1;
  summary.revisions.push(await saveRevision(desktop, n));
  await desktop.getByRole("button", { name: "Approve" }).click();
  const dialog = desktop.getByRole("dialog");
  summary.approve_dialog = await dialog.textContent();
  await shot(desktop, "desktop", "06-approve-dialog");
  await dialog.getByRole("button", { name: "Approve" }).click();
  await desktop.getByText(/^Approved revision/).waitFor();
  const approved = await api(token, "GET", `/missions/${mission.mission_id}`);
  summary.approval = approved.approval;
  await shot(desktop, "desktop", "07-approved");
} finally {
  save("summary.json", summary);
}

// Phone size, keyboard only: Modify, change the pattern and a setting, then cancel.
const phone = await open("phone");
await revisionHeading(phone, summary.revisions.at(-1).revision).waitFor();
await phone.getByRole("button", { name: "Modify" }).focus();
await phone.keyboard.press("Enter");
await phone.getByLabel("Pattern").focus();
await phone.keyboard.press("ArrowDown"); // sector search → corridor scan
await phone.getByLabel("Width (m)").focus();
await phone.keyboard.press("ArrowUp");
summary.phone = {
  pattern: await phone.getByLabel("Pattern").inputValue(),
  width: await phone.getByLabel("Width (m)").inputValue(),
};
await shot(phone, "phone", "08-modify-keyboard");
await phone.getByRole("button", { name: "Cancel" }).focus();
await phone.keyboard.press("Enter");
save("summary.json", summary);
writeFileSync(join(OUT, "session.log"), `${log.join("\n")}\n`);
await browser.close();
