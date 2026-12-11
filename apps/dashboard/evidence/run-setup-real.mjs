// M2-UI01 (#98) real session: drive Run setup against a real backend and a real, manually
// launched stack (docs/evidence/m2-ui01.md has the exact machine-tab steps). No flight: the
// script never approves or dispatches anything, and the UAV stays on the pad.
//
// Not a CI test and not a dependency of the dashboard. Prerequisites:
//   - the backend, started by hand, with a registered uav-1 and an operator who has a
//     dashboard password (argus-admin principals set-password);
//   - the dashboard dev server pointed at it (ARGUS_API_URL=http://127.0.0.1:8000);
//   - Playwright 1.64 installed somewhere (PLAYWRIGHT_DIR) with its Chromium.
//
//   CONSOLE_URL=http://127.0.0.1:5173 USERNAME=… PASSWORD=… OUT=data/ui01/real \
//   PLAYWRIGHT_DIR=/path/with/node_modules node apps/dashboard/evidence/run-setup-real.mjs
//
// Sequence: sign in → Run setup → create the profile in the editor (flood-dev-a/baseline,
// the demo monitor or MONITOR_ID, ORB-SLAM3) → save → prepare → write OUT/prepared (the
// operator now launches the stack by hand) → wait until the checklist is green (READY_TIMEOUT_S, default 1200) →
// the same on a phone-size page → Start run → the mission screen with the frozen settings →
// Download export. Screenshots and every relevant API answer go to OUT.

/* eslint-disable no-await-in-loop -- the readiness wait is a sequential poll by design */
import { mkdirSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";

const require = createRequire(
  join(resolve(process.env.PLAYWRIGHT_DIR ?? "."), "/"),
);
const { chromium } = require("playwright");

const ROOT = resolve(import.meta.dirname, "../../..");
const URL = process.env.CONSOLE_URL ?? "http://127.0.0.1:5173";
const OUT = resolve(ROOT, process.env.OUT ?? "data/ui01/real");
const PROFILE = process.env.PROFILE_NAME ?? "ui01 dev A";
const LABEL = process.env.RUN_LABEL ?? "m2-ui01 dashboard session";
// M2-QA01 (#101) selects a flight-only monitor that names the flood-dev-a zone.
const MONITOR = process.env.MONITOR_ID ?? "demo";
const READY_TIMEOUT_MS = Number(process.env.READY_TIMEOUT_S ?? 1200) * 1000;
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

const browser = await chromium.launch({ headless: !HEADED });
const views = {
  desktop: { viewport: { width: 1440, height: 1000 }, acceptDownloads: true },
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
  return page;
}

async function shot(page, view, name) {
  const file = join(OUT, `${name}-${view}.png`);
  await page.screenshot({ path: file, fullPage: true });
  note(`screenshot ${file}`);
}

async function signIn(page) {
  await page.goto(URL);
  await page.getByLabel("Username").fill(process.env.USERNAME ?? "operator");
  await page.getByLabel("Password").fill(process.env.PASSWORD ?? "");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByText(/Signed in as/).waitFor();
}

/** Select the saved profile, prepare it and return the backend's prepared launch. */
async function prepare(page, view, profileId) {
  await page.goto(`${URL}/#/setup`);
  await page.getByRole("heading", { level: 1, name: "Run setup" }).waitFor();
  await page.getByRole("option", { name: new RegExp(`^${PROFILE} `) }).waitFor({
    state: "attached",
  });
  await page.getByLabel("Saved profile").selectOption(profileId);
  const answer = page.waitForResponse((r) =>
    r.url().endsWith("/launch-configuration"),
  );
  await page.getByRole("button", { name: /^Prepare (launch|again)$/ }).click();
  const prepared = await (await answer).json();
  await page.getByRole("heading", { name: "Resolved run settings" }).waitFor();
  note(`${view}: prepared ${prepared.launch_sha256}`);
  return prepared;
}

async function lastVerification(page) {
  const answer = await page.waitForResponse(
    (r) => r.url().endsWith("/launch-verification"),
    { timeout: 15_000 },
  );
  return answer.json();
}

const desktop = await open("desktop");
const summary = { profile: PROFILE, label: LABEL };
try {
  await signIn(desktop);

  // 1. Create the profile in the editor (dropdowns from the backend catalog).
  await desktop.goto(`${URL}/#/setup`);
  await desktop.getByRole("heading", { level: 1, name: "Run setup" }).waitFor();
  const catalog = await (
    await desktop.waitForResponse((r) =>
      r.url().endsWith("/run-profiles/catalog"),
    )
  ).json();
  save("catalog.json", catalog);
  await desktop.getByRole("button", { name: "New profile" }).click();
  await desktop.getByLabel("Profile name").fill(PROFILE);
  await desktop.getByLabel("Flood scene").selectOption("flood-dev-a");
  await desktop.getByLabel("Scene variant").selectOption("baseline");
  await desktop.getByLabel("Report source (monitor)").selectOption(MONITOR);
  await desktop
    .getByLabel("SLAM configuration")
    .selectOption("orbslam3-stereo-inertial-v1");
  await desktop
    .getByText("The backend resolves every choice in this profile.")
    .waitFor();
  await shot(desktop, "desktop", "01-new-profile");
  const created = desktop.waitForResponse(
    (r) => r.url().endsWith("/run-profiles") && r.request().method() === "POST",
  );
  await desktop.getByRole("button", { name: "Save profile" }).click();
  const profile = await (await created).json();
  save("profile.json", profile);
  summary.profile_id = profile.profile_id;
  note(`profile ${profile.profile_id} created from the dashboard`);
  await desktop.getByText(`Created profile "${PROFILE}".`).waitFor();

  // 2. Prepare; the launch commands as the dashboard shows them.
  await desktop.getByRole("button", { name: "Rename" }).waitFor();
  const prepared = await prepare(desktop, "desktop", profile.profile_id);
  save("prepared.json", prepared);
  summary.launch_sha256 = prepared.launch_sha256;
  const commands = await desktop.locator(".instructions").innerText();
  writeFileSync(join(OUT, "dashboard-instructions.txt"), commands);
  await shot(desktop, "desktop", "02-prepared");
  save("verify-0-before-launch.json", await lastVerification(desktop));
  await desktop.getByText(/Not ready:/).waitFor();
  await shot(desktop, "desktop", "03-not-ready");
  writeFileSync(join(OUT, "prepared"), `${prepared.launch_sha256}\n`);
  note(`launch the stack by hand now (${join(OUT, "prepared")} written)`);

  // 3. Wait for the checklist to turn green (the operator's manual launch).
  let last = "";
  const deadline = Date.now() + READY_TIMEOUT_MS;
  let shots = 0;
  while (Date.now() < deadline) {
    const answer = await lastVerification(desktop);
    const state = answer.components
      .map((c) => `${c.component}=${c.status}`)
      .join(" ");
    if (state !== last) {
      note(`checklist: ${state}`);
      last = state;
      shots += 1;
      save(`verify-${shots}.json`, answer);
      if (!answer.verified && shots <= 6)
        await shot(desktop, "desktop", `04-checklist-${shots}`);
    }
    if (answer.verified) break;
  }
  await desktop.getByText("Ready to start").waitFor({ timeout: 10_000 });
  await shot(desktop, "desktop", "05-ready");

  // The same checklist on a phone-size page.
  const phone = await open("phone");
  await signIn(phone);
  await prepare(phone, "phone", profile.profile_id);
  await phone.getByText("Ready to start").waitFor({ timeout: 15_000 });
  await shot(phone, "phone", "05-ready");

  // 4. Start the configured run; it lands on the mission screen.
  const label = desktop.getByLabel("Run label (optional)").last();
  await label.fill(LABEL);
  const started = desktop.waitForResponse(
    (r) => r.url().endsWith("/api/v1/runs") && r.request().method() === "POST",
  );
  await desktop
    .getByRole("region", { name: "5. Start run" })
    .getByRole("button", { name: "Start run" })
    .click();
  const start = await started;
  summary.start_status = start.status();
  save("start.json", await start.json());
  note(`start: HTTP ${start.status()}`);
  if (start.status() !== 201)
    throw new Error("the configured run did not start");
  const run = await start.json();
  summary.run_id = run.run_id;
  await desktop
    .getByRole("heading", { level: 1, name: "Mission supervision" })
    .waitFor();
  await desktop
    .getByRole("region", { name: "Run configuration (fixed at start)" })
    .getByText("Runtime matches")
    .waitFor({ timeout: 15_000 });
  await shot(desktop, "desktop", "06-mission-screen");
  await phone.goto(`${URL}/#/`);
  await phone
    .getByRole("region", { name: "Run configuration (fixed at start)" })
    .waitFor();
  await shot(phone, "phone", "06-mission-screen");

  // 5. The export, from the run bar.
  const download = desktop.waitForEvent("download");
  await desktop.getByRole("button", { name: "Download export" }).click();
  const file = join(OUT, "run-export.json");
  await (await download).saveAs(file);
  note(`export saved to ${file}`);
  summary.ok = true;
} catch (error) {
  summary.ok = false;
  summary.error = String(error.stack ?? error);
  note(`FAILED: ${summary.error}`);
  await shot(desktop, "desktop", "99-failure").catch(() => undefined);
} finally {
  await browser.close();
}
save("summary.json", { ...summary, log });
process.exit(summary.ok ? 0 : 1);
