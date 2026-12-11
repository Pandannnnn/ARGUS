// M1-QA01 (#21) supplementary evidence: the acceptance sequence driven through the operator
// console with Playwright, with a desktop light-mode screenshot at each step. The owner's own
// hands-on run is the acceptance of record; this one is labelled "automated (Playwright)".
//
// Not a CI test and not a dependency of the dashboard. Prerequisites:
//   - `PX4_GZ_WORLD=argus_flood bash simulation/scripts/sitl_executor.sh console` running with
//     ARGUS_OPENCLAW_TOKEN/ARGUS_OPENCLAW_MODEL set (real PX4/Gazebo SITL, the ROS 2 executor,
//     the backend with the per-session report feed and the OpenClaw agent);
//   - the dashboard dev server pointed at it: ARGUS_API_URL=http://127.0.0.1:8019 npm run dev;
//   - Playwright 1.64.0 installed somewhere (PLAYWRIGHT_DIR) with its Chromium.
//
//   CONSOLE_URL=http://127.0.0.1:5173 RUN_DIR=data/runs/exe01-console-… OUT=… \
//   PLAYWRIGHT_DIR=/path/with/node_modules node apps/dashboard/evidence/qa-run.mjs
//
// Sequence: start run → report 1 → OpenClaw proposal → review → approve → dispatch → flight →
// completed → report 2 → proposal → reject. The run is left active so that
// simulation/scripts/qa_readback.py can probe dispatch refusals, redeliver a report and export.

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

const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: { width: 1440, height: 1000 },
  colorScheme: "light",
});
const page = await context.newPage();
page.on("console", (message) => {
  if (message.type() === "error") note(`console error: ${message.text()}`);
});

let step = 0;
async function shot(name) {
  await page.waitForTimeout(400);
  step += 1;
  const file = join(OUT, `${String(step).padStart(2, "0")}-${name}.png`);
  await page.screenshot({ path: file, fullPage: true });
  note(`screenshot ${file}`);
}

async function confirmDialog(button, noteText) {
  const dialog = page.getByRole("dialog");
  if (noteText) await dialog.getByLabel("Note (optional)").fill(noteText);
  await dialog.getByRole("button", { name: button }).click();
  await dialog.waitFor({ state: "hidden" });
}

async function openNewestProposal() {
  await page.goto(URL);
  await page
    .getByRole("heading", { name: "Needs your review (1)" })
    .waitFor({ timeout: 240_000 });
  note("OpenClaw proposal arrived in the review queue");
  await shot("home-proposal");
  const review = page.getByRole("region", { name: /Needs your review/ });
  await review.locator("ul.missions a").first().click();
  await page.getByRole("heading", { name: "Your decision" }).waitFor();
  await page.getByText(/Proposed by OpenClaw/).waitFor();
  await page.waitForTimeout(1500); // source reports load
}

try {
  await page.goto(URL);
  await shot("sign-in");
  await page.getByLabel("Username").fill(stack.username);
  await page.getByLabel("Password").fill(stack.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByText(`Signed in as ${stack.username}`).waitFor();

  await page.getByLabel("Run label").fill("m1-qa01 automated (Playwright)");
  await page.getByRole("button", { name: "Quick run (unconfigured)" }).click();
  await page.getByText("Run active").waitFor();
  note("run started from the console");
  await shot("run-started");

  // --- report 1 → proposal → approve → dispatch → flight → completed ---------------------
  emit(
    "Family of four stranded on a rooftop near the school; water still rising.",
  );
  await openNewestProposal();
  await shot("mission-1-review");
  await page.getByRole("button", { name: "Approve" }).click();
  await shot("mission-1-approve-confirmation");
  await confirmDialog("Approve");
  await page.getByText("Ready to dispatch").waitFor({ timeout: 120_000 });
  note("mission 1 approved");
  await shot("mission-1-approved-ready");
  await page.getByRole("button", { name: "Dispatch" }).click();
  await shot("mission-1-dispatch-confirmation");
  await confirmDialog("Dispatch");
  note("mission 1 dispatched");
  const missionUrl = page.url();

  await page.goto(URL);
  const flight = page.getByRole("article", { name: "Active flight" });
  await flight.getByText("Flying").waitFor({ timeout: 120_000 });
  note("flight started");
  await page.waitForTimeout(15_000);
  await shot("mission-1-flight");
  await flight.waitFor({ state: "detached", timeout: 400_000 });
  note("flight ended");
  await page.goto(missionUrl);
  await page.getByText("Completed").first().waitFor({ timeout: 30_000 });
  await shot("mission-1-completed");

  // --- report 2 → proposal → reject ------------------------------------------------------
  emit(
    "Barangay hall: two elderly residents not accounted for east of the school.",
  );
  await openNewestProposal();
  await shot("mission-2-review");
  await page.getByRole("button", { name: "Reject" }).click();
  await shot("mission-2-reject-confirmation");
  await confirmDialog("Reject", "M1-QA01: rejection must prevent dispatch");
  await page.getByText("Rejected").first().waitFor({ timeout: 30_000 });
  note("mission 2 rejected");
  await shot("mission-2-rejected");
} catch (error) {
  note(`FAILED: ${error.stack ?? error}`);
  await page.screenshot({ path: join(OUT, "failure.png"), fullPage: true });
  process.exitCode = 1;
} finally {
  writeFileSync(join(OUT, "qa-run.log"), log.join("\n") + "\n");
  await browser.close();
}
