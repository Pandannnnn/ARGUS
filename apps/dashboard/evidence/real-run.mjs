// M1-UI01 evidence: drive the real first mission through the operator console with Playwright.
//
// Not a CI test and not a dependency of the dashboard. Prerequisites:
//   - `bash simulation/scripts/sitl_executor.sh console` running (real PX4/Gazebo SITL, the
//     ROS 2 executor, the backend with the report monitor and the OpenClaw agent);
//   - the dashboard dev server pointed at it: ARGUS_API_URL=http://127.0.0.1:8019 npm run dev;
//   - Playwright 1.64.0 installed somewhere (PLAYWRIGHT_DIR) with its Chromium.
//
//   CONSOLE_URL=http://127.0.0.1:5173 RUN_DIR=data/runs/exe01-console-… OUT=… \
//   PLAYWRIGHT_DIR=/path/with/node_modules node apps/dashboard/evidence/real-run.mjs
//
// Flight 1: report → OpenClaw proposal → review → approve → dispatch → flight → completed.
// Flight 2: a manual mission → approve → dispatch → ground link cut (uncertain) → restored →
// operator abort (return home) → aborted. Screenshots on desktop and phone, light and dark.

import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";

const require = createRequire(
  join(resolve(process.env.PLAYWRIGHT_DIR ?? "."), "/"),
);
const { chromium } = require("playwright");

const ROOT = resolve(import.meta.dirname, "../../..");
const URL = process.env.CONSOLE_URL ?? "http://127.0.0.1:5173";
const RUN_DIR = resolve(process.env.RUN_DIR);
const OUT = resolve(process.env.OUT ?? join(RUN_DIR, "console"));
const stack = JSON.parse(readFileSync(join(RUN_DIR, "console.json"), "utf8"));
mkdirSync(OUT, { recursive: true });
const log = [];
const note = (text) => {
  const line = `${new Date().toISOString()} ${text}`;
  log.push(line);
  process.stdout.write(`${line}\n`);
};

function emit(text) {
  const output = execFileSync(
    "uv",
    ["run", "--frozen", "argus-admin", "reports", "emit", "demo-zone-a", text],
    { cwd: ROOT, env: { ...process.env, ...stack.env }, encoding: "utf8" },
  );
  note(`emitted: ${output.trim()}`);
}

function control(name) {
  writeFileSync(join(RUN_DIR, "control", name), "");
  note(`control: ${name}`);
}

const browser = await chromium.launch();
const views = {
  desktop: { viewport: { width: 1440, height: 1000 } },
  mobile: {
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
    deviceScaleFactor: 2,
  },
};
const pages = Object.fromEntries(
  await Promise.all(
    Object.entries(views).map(async ([name, options]) => {
      const context = await browser.newContext(options);
      const page = await context.newPage();
      page.on("console", (message) => {
        if (message.type() === "error")
          note(`${name} console error: ${message.text()}`);
      });
      return [name, page];
    }),
  ),
);
const { desktop, mobile } = pages;

async function shot(page, name, scheme = "light") {
  await page.emulateMedia({ colorScheme: scheme });
  await page.waitForTimeout(300);
  const file = join(
    OUT,
    `${name}-${page === desktop ? "desktop" : "mobile"}-${scheme}.png`,
  );
  await page.screenshot({ path: file, fullPage: true });
  note(`screenshot ${file}`);
}

async function signIn(page) {
  await page.goto(URL);
  await page.getByLabel("Username").fill(stack.username);
  await page.getByLabel("Password").fill(stack.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByText(`Signed in as ${stack.username}`).waitFor();
}

async function confirmDialog(page, button) {
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: button }).click();
  await dialog.waitFor({ state: "hidden" });
}

try {
  await mobile.goto(URL);
  await shot(mobile, "00-sign-in");
  await signIn(desktop);
  await signIn(mobile);

  // --- flight 1: report → OpenClaw proposal → approval → flight -------------------------
  await desktop.getByLabel("Run label").fill("m1-ui01 real run");
  await desktop
    .getByRole("button", { name: "Quick run (unconfigured)" })
    .click();
  await desktop.getByText("Run active").waitFor();
  note("run started from the console");
  emit(
    "Family of four stranded on a rooftop near the school; water still rising.",
  );
  emit(
    "Barangay hall: two elderly residents not accounted for east of the school.",
  );
  await desktop
    .getByRole("heading", { name: "Needs your review (1)" })
    .waitFor({ timeout: 180_000 });
  note("OpenClaw proposal arrived in the review queue");
  await mobile.reload();
  await mobile
    .getByRole("heading", { name: "Needs your review (1)" })
    .waitFor();
  await shot(desktop, "01-home-proposal");
  await shot(mobile, "01-home-proposal");

  const review = desktop.getByRole("region", { name: /Needs your review/ });
  await review.locator("ul.missions a").first().click(); // the proposal, not "New manual mission"
  await desktop.getByRole("heading", { name: "Your decision" }).waitFor();
  await desktop.getByText(/Proposed by OpenClaw/).waitFor();
  await desktop.waitForTimeout(1500); // source reports load
  await shot(desktop, "02-mission-review");
  await shot(desktop, "02-mission-review", "dark");
  await mobile.goto(desktop.url());
  await mobile.getByRole("heading", { name: "Your decision" }).waitFor();
  await mobile.waitForTimeout(1500);
  await shot(mobile, "02-mission-review");

  await desktop.getByRole("button", { name: "Approve" }).click();
  await shot(desktop, "03-approve-confirmation");
  await confirmDialog(desktop, "Approve");
  await desktop.getByText("Ready to dispatch").waitFor({ timeout: 120_000 });
  note("approved from the console");
  await desktop.getByRole("button", { name: "Dispatch" }).click();
  await confirmDialog(desktop, "Dispatch");
  note("dispatched from the console");

  await desktop.goto(URL);
  const flight = desktop.getByRole("article", { name: "Active flight" });
  await flight.getByText("Flying").waitFor({ timeout: 90_000 });
  note("flight started");
  await desktop.waitForTimeout(15_000);
  await shot(desktop, "04-flight");
  await shot(desktop, "04-flight", "dark");
  await mobile.goto(URL);
  await mobile
    .getByRole("article", { name: "Active flight" })
    .getByText("Flying")
    .waitFor();
  await shot(mobile, "04-flight", "dark");
  await flight.waitFor({ state: "detached", timeout: 300_000 });
  note("flight ended");
  await desktop.getByText("Completed").first().waitFor({ timeout: 30_000 });
  await shot(desktop, "05-completed");

  // --- flight 2: manual mission, uncertain, abort --------------------------------------------
  await desktop.getByRole("link", { name: "New manual mission" }).click();
  await desktop
    .getByLabel("Objective")
    .fill("Second pass over demo-zone-a after the first survey");
  await shot(desktop, "06-manual-mission-form");
  await desktop.getByRole("button", { name: "Create for review" }).click();
  await desktop.getByRole("heading", { name: "Your decision" }).waitFor();
  note("manual mission created from the console");
  await desktop.getByRole("button", { name: "Approve" }).click();
  await confirmDialog(desktop, "Approve");
  // Like an operator: dispatch once the UAV is ready again (PX4 re-arms its checks after landing).
  await desktop.getByText("Ready to dispatch").waitFor({ timeout: 120_000 });
  await desktop.getByRole("button", { name: "Dispatch" }).click();
  await confirmDialog(desktop, "Dispatch");
  await desktop.goto(URL);
  await flight.getByText("Flying").waitFor({ timeout: 90_000 });
  await desktop.waitForTimeout(12_000);
  control("cut");
  await flight.getByText("Uncertain").first().waitFor({ timeout: 30_000 });
  note("console shows the execution as uncertain");
  await shot(desktop, "07-uncertain");
  await mobile.goto(URL);
  await mobile
    .getByRole("article", { name: "Active flight" })
    .getByText("Uncertain")
    .first()
    .waitFor();
  await shot(mobile, "07-uncertain");
  control("restore");
  await flight.getByText("Flying").waitFor({ timeout: 30_000 });
  note("restored: flying again");

  await flight.getByRole("button", { name: "Abort flight" }).click();
  await shot(desktop, "08-abort-confirmation");
  await confirmDialog(desktop, "Abort flight");
  await flight.getByText(/Abort requested/).waitFor({ timeout: 10_000 });
  await shot(desktop, "09-abort-requested");
  await flight.waitFor({ state: "detached", timeout: 240_000 });
  note("aborted flight ended");
  const mission = desktop
    .getByRole("link", { name: /Second pass over demo-zone-a/ })
    .first();
  await mission.click();
  await desktop.getByText("Aborted").first().waitFor({ timeout: 30_000 });
  await shot(desktop, "10-aborted-mission");

  const download = desktop.waitForEvent("download");
  await desktop.getByRole("button", { name: "Download export" }).click();
  await (await download).saveAs(join(OUT, "run-export.json"));
  note("run export downloaded from the console");
} catch (error) {
  note(`FAILED: ${error.stack ?? error}`);
  await desktop.screenshot({
    path: join(OUT, "failure-desktop.png"),
    fullPage: true,
  });
  process.exitCode = 1;
} finally {
  writeFileSync(join(OUT, "real-run.log"), log.join("\n") + "\n");
  control("stop");
  await browser.close();
}
