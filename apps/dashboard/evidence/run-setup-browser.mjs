// M2-UI01 (#98) browser check: the Run setup flow, keyboard only, at a desktop and a phone size,
// against a controlled backend (Playwright answers every /api/v1 request in the browser from
// src/test/fakeRunSetup.ts). It is not evidence of the real backend; the real session in
// docs/evidence/m2-ui01.md is.
//
// Not a CI test and not a dependency of the dashboard. It starts its own Vite dev server on
// PORT (default 5199) and stops it at the end. Prerequisites: `npm --prefix apps/dashboard ci`
// and Playwright 1.64 installed somewhere (PLAYWRIGHT_DIR) with its Chromium.
//
//   PLAYWRIGHT_DIR=/path/with/node_modules OUT=data/ui01/browser \
//     node apps/dashboard/evidence/run-setup-browser.mjs
//
// Per viewport, with the keyboard only (Tab, Shift+Tab, Enter, Space, arrow keys, typing):
// nav → Run setup → New profile → the disabled SLAM choices are skipped by the arrow keys →
// save → prepare (focus moves to the commands) → copy a command → checklist not ready, Start
// disabled → the components "report" → ready within one 5 s refresh → a refused start shows
// the exact reason and stays → start → the mission screen with the frozen settings.
// Checked throughout: every focused element shows a visible focus ring, nothing scrolls
// sideways, and the phone layout is one column.

/* eslint-disable no-await-in-loop -- key presses and polling are sequential by design */
import { spawn } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import {
  READY,
  makeSetupState,
  runSetupRoute,
} from "../src/test/fakeRunSetup.ts";

const require = createRequire(
  join(resolve(process.env.PLAYWRIGHT_DIR ?? "."), "/"),
);
const { chromium } = require("playwright");

const DASHBOARD = resolve(import.meta.dirname, "..");
const ROOT = resolve(DASHBOARD, "../..");
const PORT = Number(process.env.PORT ?? 5199);
const BASE = `http://127.0.0.1:${PORT}`;
const stamp = new Date().toISOString().replace(/[:.]/g, "-");
const OUT = resolve(ROOT, process.env.OUT ?? `data/ui01/browser-${stamp}`);
mkdirSync(OUT, { recursive: true });

const log = [];
const failures = [];
const note = (text) => {
  const line = `${new Date().toISOString()} ${text}`;
  log.push(line);
  process.stdout.write(`${line}\n`);
};
const check = (ok, what) => {
  note(`${ok ? "PASS" : "FAIL"} ${what}`);
  if (!ok) failures.push(what);
};

// --- the controlled backend ----------------------------------------------------------------

const T = "2026-12-10T10:00:00Z";
function newBackend() {
  return { run: null, setup: makeSetupState() };
}
const json = (status, body) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
const refuse = (status, reason, detail, extra = {}) =>
  json(status, { schema_version: 1, reason, detail, ...extra });

function answer(backend, method, path, body) {
  const routed = runSetupRoute(backend, method, path, body, json, refuse);
  if (routed) return routed;
  switch (`${method} ${path}`) {
    case "GET /runs":
      return json(200, backend.run ? [backend.run] : []);
    case "GET /fleet":
      return json(200, {
        run_id: null,
        generated_at: T,
        stale_after_s: 5,
        uavs: [],
      });
    case "GET /agent/status":
      return json(200, {
        configured: false,
        busy: false,
        model: null,
        openclaw_agent: "argus",
        pending_report_ids: [],
      });
    case "GET /missions":
    case "GET /agent/analyses":
    case "GET /reports":
    case "GET /reports/rejections":
    case "GET /zones":
      return json(200, []);
    case "POST /auth/logout":
      return json(200, { signed_out: true });
  }
  return refuse(
    404,
    "not_found",
    `controlled backend has no ${method} ${path}`,
  );
}

async function serve(route, backend) {
  const request = route.request();
  const url = new URL(request.url());
  const path = url.pathname.replace(/^\/api\/v1/, "");
  const raw = request.postData();
  const response = answer(
    backend,
    request.method(),
    path,
    raw ? JSON.parse(raw) : undefined,
  );
  await route.fulfill({
    status: response.status,
    contentType: "application/json",
    body: await response.text(),
  });
}

// --- the dev server ------------------------------------------------------------------------

async function startVite() {
  const vite = spawn(
    join(DASHBOARD, "node_modules/.bin/vite"),
    ["--host", "127.0.0.1", "--port", String(PORT), "--strictPort"],
    { cwd: DASHBOARD, stdio: ["ignore", "pipe", "pipe"] },
  );
  vite.stderr.on("data", (chunk) => note(`vite: ${String(chunk).trim()}`));
  for (let i = 0; i < 60; i += 1) {
    try {
      if ((await fetch(BASE)).ok) return vite;
    } catch {
      // not up yet
    }
    await new Promise((done) => setTimeout(done, 500));
  }
  vite.kill("SIGTERM");
  throw new Error(`Vite did not start on ${BASE}`);
}

// --- keyboard helpers ----------------------------------------------------------------------

/** What has focus, and whether its focus ring is visible. */
const focused = (page) =>
  page.evaluate(() => {
    const el = document.activeElement;
    if (!el || el === document.body) return null;
    const style = getComputedStyle(el);
    const labelled = el.id
      ? document.querySelector(`label[for="${CSS.escape(el.id)}"]`)
      : null;
    return {
      tag: el.tagName.toLowerCase(),
      text: (el.getAttribute("aria-label") ?? el.textContent ?? "")
        .trim()
        .slice(0, 80),
      label: labelled?.textContent?.trim() ?? null,
      section: el.closest("section")?.getAttribute("aria-labelledby") ?? null,
      ring:
        style.outlineStyle !== "none" && parseFloat(style.outlineWidth) >= 2,
      disabled: el.disabled === true,
    };
  });

/** Tab (forward) until `wanted` matches the focused element; every stop must show focus. */
async function tabTo(page, wanted, what, limit = 120) {
  for (let i = 0; i < limit; i += 1) {
    await page.keyboard.press("Tab");
    const now = await focused(page);
    if (!now) continue;
    if (!now.ring) {
      check(false, `${what}: visible focus on ${now.tag} "${now.text}"`);
    }
    if (wanted(now)) return now;
  }
  throw new Error(`could not reach ${what} with Tab`);
}

const isButton = (name, section) => (el) =>
  el.tag === "button" &&
  el.text === name &&
  (section === undefined || el.section === section);
const isField = (label) => (el) => el.label === label;

async function noSidewaysScroll(page, where) {
  const width = page.viewportSize().width;
  const { scroll, wide } = await page.evaluate((limit) => {
    const found = [...document.querySelectorAll("body *")]
      .filter((el) => el.getBoundingClientRect().right > limit + 1)
      .slice(0, 5)
      .map((el) => `${el.tagName.toLowerCase()}.${el.className}#${el.id}`);
    return { scroll: document.documentElement.scrollWidth, wide: found };
  }, width);
  check(
    scroll <= width,
    `${where}: no sideways scrolling (${scroll} ≤ ${width})${wide.length ? ` wider: ${wide.join(", ")}` : ""}`,
  );
}

async function shot(page, view, name) {
  await page.screenshot({
    path: join(OUT, `${view}-${name}.png`),
    fullPage: true,
  });
}

// --- one viewport --------------------------------------------------------------------------

async function flow(browser, view, options) {
  const backend = newBackend();
  const context = await browser.newContext(options);
  await context.grantPermissions(["clipboard-read", "clipboard-write"], {
    origin: BASE,
  });
  await context.addInitScript(() => {
    if (!localStorage.getItem("argus.session"))
      localStorage.setItem(
        "argus.session",
        JSON.stringify({ token: "argus_s_controlled", name: "operator" }),
      );
  });
  await context.route("**/api/v1/**", (route) => serve(route, backend));
  const page = await context.newPage();
  page.on("console", (message) => {
    if (message.type() === "error")
      note(`${view} console error: ${message.text()}`);
  });
  await page.goto(`${BASE}/#/`);
  await page
    .getByRole("heading", { level: 1, name: "Mission supervision" })
    .waitFor();

  // Nav → Run setup.
  await tabTo(
    page,
    (el) => el.tag === "a" && el.text === "Run setup",
    `${view} nav`,
  );
  await page.keyboard.press("Enter");
  await page.getByRole("heading", { level: 1, name: "Run setup" }).waitFor();
  check(
    page.url().endsWith("#/setup"),
    `${view}: Enter on the nav link opens Run setup`,
  );

  // New profile.
  await tabTo(page, isButton("New profile"), `${view} New profile`);
  await page.keyboard.press("Enter");
  await tabTo(page, isField("Profile name"), `${view} profile name`);
  await page.keyboard.type(`UI01 ${view}`);
  // From No SLAM (the default since #190) the arrow keys reach ORB-SLAM3; the disabled SLAM
  // pipelines (VINS-Fusion, Kimera) cannot be reached.
  await tabTo(page, isField("SLAM configuration"), `${view} SLAM select`);
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  const slam = await page.getByLabel("SLAM configuration").inputValue();
  check(
    slam === "orbslam3-stereo-inertial-v1",
    `${view}: arrow keys skip the unavailable SLAM choices (value ${slam})`,
  );
  await page
    .getByText("The backend resolves every choice in this profile.")
    .waitFor();
  if (view === "phone") {
    const columns = await page.evaluate(
      () =>
        getComputedStyle(
          document.querySelector(".field-row"),
        ).gridTemplateColumns.split(" ").length,
    );
    check(columns === 1, `phone: the profile form is one column (${columns})`);
  }
  await noSidewaysScroll(page, `${view} profile editor`);
  await shot(page, view, "01-new-profile");
  await tabTo(page, isButton("Save profile"), `${view} Save profile`);
  await page.keyboard.press("Enter");
  await page.getByText(`Created profile "UI01 ${view}".`).waitFor();

  // Prepare: focus moves to the launch commands.
  await tabTo(page, isButton("Prepare launch"), `${view} Prepare launch`);
  await page.keyboard.press("Enter");
  await page.getByRole("heading", { name: "Resolved run settings" }).waitFor();
  const afterPrepare = await focused(page);
  check(
    afterPrepare?.text === "3. Launch by hand",
    `${view}: after preparing, focus is on "3. Launch by hand" (${afterPrepare?.text})`,
  );
  await tabTo(
    page,
    (el) =>
      el.tag === "button" && el.text.startsWith("Copy command (uav-1: PX4"),
    `${view} copy command`,
  );
  await page.keyboard.press("Enter");
  const copied = await page
    .evaluate(() => navigator.clipboard.readText())
    .catch(() => "");
  check(
    copied.includes("sitl_executor.sh external"),
    `${view}: the PX4/executor command was copied`,
  );

  // Readiness: not ready, Start disabled.
  await page.getByText("Not ready: 2 problems").waitFor();
  const start = page
    .getByRole("region", { name: "5. Start run" })
    .getByRole("button", { name: "Start run" });
  check(await start.isDisabled(), `${view}: Start is disabled while not ready`);
  await noSidewaysScroll(page, `${view} checklist`);
  await shot(page, view, "02-not-ready");

  // The components report; the checklist turns green within one 5 s refresh.
  backend.setup.verification = structuredClone(READY);
  const before = Date.now();
  await page.getByText("Ready to start").waitFor({ timeout: 8000 });
  note(`${view}: ready after ${((Date.now() - before) / 1000).toFixed(1)} s`);
  check(
    await start.isEnabled(),
    `${view}: Start is enabled once the backend reports ready`,
  );

  // A last-moment refusal: exact reason, focus on it, still on the checklist.
  const detail =
    "the running components do not match the prepared configuration: uav-1.slam: stale: no output";
  backend.setup.startRefusal = { status: 409, reason: "not_ready", detail };
  await tabTo(page, isButton("Start run", "setup-start"), `${view} Start run`);
  await page.keyboard.press("Enter");
  await page
    .getByText(`The backend refused the start (not_ready): ${detail}`)
    .waitFor();
  const onRefusal = await focused(page);
  check(
    onRefusal?.text.startsWith("The backend refused the start"),
    `${view}: focus moves to the refusal`,
  );
  check(
    page.url().endsWith("#/setup"),
    `${view}: a refusal stays on Run setup`,
  );
  await shot(page, view, "03-refused");

  // Start: lands on the mission screen with the frozen settings.
  backend.setup.startRefusal = null;
  await tabTo(
    page,
    isButton("Start run", "setup-start"),
    `${view} Start run again`,
  );
  await page.keyboard.press("Enter");
  await page
    .getByRole("heading", { level: 1, name: "Mission supervision" })
    .waitFor();
  await page
    .getByRole("region", { name: "Run configuration (fixed at start)" })
    .waitFor();
  await page.getByText("Runtime matches").waitFor();
  check(
    page.url().endsWith("#/"),
    `${view}: a started run lands on the mission screen`,
  );
  await noSidewaysScroll(page, `${view} mission screen`);
  await shot(page, view, "04-mission-screen");
  await context.close();
}

const vite = await startVite();
const browser = await chromium.launch();
try {
  await flow(browser, "desktop", { viewport: { width: 1440, height: 1000 } });
  await flow(browser, "phone", {
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
    deviceScaleFactor: 2,
  });
} catch (error) {
  check(false, `flow error: ${error.stack ?? error}`);
} finally {
  await browser.close();
  vite.kill("SIGTERM");
}
writeFileSync(
  join(OUT, "report.json"),
  JSON.stringify({ base: BASE, failures, log }, null, 2),
);
note(
  `${failures.length === 0 ? "ALL PASSED" : `${failures.length} FAILED`}; ${OUT}`,
);
process.exit(failures.length === 0 ? 0 : 1);
