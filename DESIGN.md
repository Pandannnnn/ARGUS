---
name: ARGUS operator console
description: Provisional, functional visual record of the M1 operator console (M1-UI01). A proper design pass is issue #70.
colors:
  text: "#192c25"
  canvas: "#f5f7f4"
  surface: "#ffffff"
  supporting: "#425b4e"
  divider: "#b7c8bc"
  focus: "#165b40"
  primary: "#165b40"
  ok: "#1d6b45"
  info: "#24557a"
  warn: "#8a5a00"
  bad: "#a3262a"
  muted: "#5b6b63"
  dark-text: "#e3ece6"
  dark-canvas: "#101814"
  dark-surface: "#17221c"
  dark-primary: "#7fd1a5"
typography:
  body:
    fontFamily: "system-ui, sans-serif"
    lineHeight: 1.6
spacing:
  panel-block: "1.25rem"
  page-gutter: "clamp(1rem, 4vw, 3rem)"
  control-min-height: "2.75rem"
components:
  status:
    rule: "symbol + text, never colour alone"
---

# Design System: ARGUS operator console (provisional)

## Overview

This records the operator console built in M1-UI01 (`apps/dashboard/src`, `styles.css`). It is a **functional** extension of the earlier scaffold. Its job is clear supervision on desktop and phone, in light and dark. It is not an approved visual direction, and the owner has scheduled a proper design pass with Impeccable as issue #70.

**Key characteristics:**
- one readable column, up to 72rem wide, using system typography;
- quiet green and neutral tokens;
- light and dark themes that follow the operating system (`prefers-color-scheme`);
- status that is **always a symbol plus text**: ● ok, ◆ info, ▲ warning, ✕ problem, ○ inactive;
- every live panel states its own freshness ("Updated N s ago"), and when it can't refresh it says so with the time of the last data;
- backend reachability is never shown as UAV readiness.

## Colors

All colours are CSS custom properties on `:root`, redefined for dark mode.

| Token | Light | Dark | Use |
|---|---|---|---|
| `text` / `canvas` / `surface` | #192c25 / #f5f7f4 / #fff | #e3ece6 / #101814 / #17221c | Body text, page background, cards and controls |
| `supporting` / `divider` | #425b4e / #b7c8bc | #a6b8ad / #2e4136 | Metadata, provenance, borders |
| `primary` / `focus` | #165b40 | #7fd1a5 | Primary buttons (Approve, Dispatch, Sign in), focus ring |
| `ok` / `info` / `warn` / `bad` / `muted` | #1d6b45 / #24557a / #8a5a00 / #a3262a / #5b6b63 | #7fd1a5 / #8ec3ee / #f0c060 / #ff8f8f / #9aaba1 | Status tones, always next to a symbol and a word |

Abort uses the `bad` colour as a filled button. Alerts (uncertain, stale data, refusals) use a tinted background with a left rule.

## Typography

The platform sans-serif at 1.6 line height. Page titles use `clamp(1.6rem, 3.5vw, 2.4rem)`, panel titles 1.15rem, and metadata 0.85rem. Status words are semi-bold. Hashes and IDs use the monospace `code` style and wrap anywhere.

## Layout

- **Header:** wordmark, notification and sound controls, the signed-in name, Sign out.
- **Run bar:** the active or selected run, the run picker, Start/End run, Download export. Browsing a past run changes the lists only: live flight cards (with Abort), notifications and the review badge always follow the active run.
- **Home:**
  1. the status strip (tiles for run, OpenClaw and each UAV);
  2. active-flight cards;
  3. "Needs your review", with approved missions listed under it;
  4. OpenClaw analyses;
  5. Reports;
  6. all missions.
- **Mission page:** title and status, the flight card while one is open, "Your decision", readiness, rationale, source reports, route and limits (sketch plus facts), history.
- **Responsive:** grids collapse into one column below 640px, and the header and run controls wrap.

## Elevation & Depth

Flat, with no shadows or gradients. Cards (status tiles, the flight card, dialogs) use a surface colour and a 1px border. The flight card's 2px border turns `bad` when uncertain or failed.

## Shapes

Radii are 0.35–0.6rem. Buttons and inputs are at least 2.75rem tall (touch targets). The focus ring is 3px with a 3px offset on every interactive element.

## Components

- **Status** (`shared/ui/status.tsx`): a symbol (`aria-hidden`) plus a word, with fixed tables for mission, execution, availability and analysis states.
- **Panel** (`shared/ui/panel.tsx`): a titled section with "Updated N s ago", an optional action, and a stale/error banner that keeps the last data visible.
- **Confirm** (`shared/ui/confirm.tsx`): a native modal `<dialog>`.
  - Focus starts on Cancel, and Escape cancels.
  - It closes on a refusal, so the backend's reason shows in the page.
  - Used for approve, dispatch, defer/reject, abort, resolve and ending a run.
- **Flight card:** state, uncertainty reason, abort request, telemetry facts (freshness, position, speed, battery, mode), an Abort action selector (Return home / Land here), and Resolve when uncertain or queued.
- **Route sketch:** an SVG of the zone outline (dashed), the compiled path and the launch point, north up. It is labelled "not a map".
- **Mission fields:** objective, zone, UAV, the four limits with the zone caps shown, and the "if the ground link is lost" choice. Shared by Modify and the manual mission form.

## Do's and Don'ts

### Do:

- **Do** pair every status colour with a symbol and a word.
- **Do** show freshness on live data, and keep the last data visible (with its time) when refreshing fails.
- **Do** show the backend's own refusal text, such as stale revision, not-ready problems or uncertain reasons.
- **Do** confirm consequential actions, and show the exact revision and hash being approved. The decision names the revision on screen when the action started; a newer revision arriving meanwhile is flagged and left to the backend's `stale_revision`.

### Don't:

- **Don't** fabricate or interpolate telemetry, or imply readiness from backend connectivity.
- **Don't** add frontend-only authorization: the backend decides every permission.
- **Don't** treat this record as an approved brand or final composition. That is #70.
