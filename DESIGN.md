---
name: ARGUS scaffold
description: Provisional visual record of the local repository shell.
colors:
  text: "#192c25"
  canvas: "#f5f7f4"
  supporting: "#425b4e"
  divider: "#b7c8bc"
  focus: "#165b40"
  selection-background: "#c5e4d2"
  selection-text: "#102d20"
typography:
  body:
    fontFamily: "system-ui, sans-serif"
    lineHeight: 1.6
spacing:
  paragraph: "0.5rem"
  heading-after: "0.75rem"
  section-block: "1.6rem"
  page-gutter: "clamp(1.25rem, 5vw, 5rem)"
components:
  content-section:
    textColor: "{colors.text}"
    padding: "1.6rem 0"
---

# Design System: ARGUS scaffold

## Overview

This records the implemented local application shell in `apps/dashboard/src/App.tsx` and `styles.css`. It remains provisional: Phase 3 approved a repository scaffold and runnable entry point, not a final dashboard composition, brand identity or visual direction contract. No creative North Star, display type identity or imagery system has been approved.

The current shell uses a readable single column, system typography and restrained green/neutral colors. Future operational screens should be designed around their actual workflows under their dedicated issues; this record does not preapprove those screens.

**Key Characteristics:**

- Plain text hierarchy and separated content sections.
- Responsive gutters and a stacked header on narrow screens.
- Explicit backend connectivity alongside honest mission and telemetry empty states.

## Colors

The current palette uses green-tinted neutrals for a quiet, readable shell.

### Primary

- **Focus green** (`focus`): the visible keyboard outline on the home link; it does not encode operational readiness.

### Neutral

- **Dark text** (`text`): headings, body copy and backend status.
- **Pale canvas** (`canvas`): the continuous page background.
- **Supporting text** (`supporting`): introduction, explanatory copy, header descriptor and footer.
- **Soft divider** (`divider`): header boundary and section separators.
- **Selection background and text** (`selection-background`, `selection-text`): selected text only.

## Typography

The implemented font stack is the platform system sans-serif. Body text inherits the root line height. Paragraphs have a maximum measure of 70 characters.

The scaffold heading uses a fluid size (`clamp(2rem, 4vw, 3rem)`), compact line height (1.15) and slight negative tracking (-0.025em). Section headings use 1.2rem. These describe the existing shell, not an approved display typography system for future surfaces. The home link also uses 1.2rem, with weight 750 and tracking 0.04em. Secondary metadata uses smaller text: header descriptor 0.9rem, connection status 0.95rem and footer 0.85rem.

## Layout

Main content and footer share a centered maximum width (72rem), including their horizontal padding. Their gutters use `page-gutter`; main vertical padding is fluid (`clamp(2rem, 6vw, 5rem)`). Sections remain in one column and use `section-block` above and below their content, separated by a single top border. Paragraph and heading spacing use the recorded spacing values.

The header distributes its home link and descriptor across one row with a 1rem gap and 1.2rem vertical padding. At a viewport width of 560px or below, it stacks them, aligns them to the start and reduces the gap to 0.25rem. The connection paragraph has additional separation (1.8rem above, 2.5rem below). The footer keeps 2rem bottom padding.

## Elevation & Depth

The shell is flat. It uses no shadows, gradients or raised cards. Thin dividers establish grouping on a continuous background.

## Shapes

Current sections have square geometry and single-pixel separators. No rounded controls or component radius scale has been implemented. The home link has a visible focus outline (3px, offset 5px); link underlines otherwise retain native behavior, offset by 0.2em.

## Components

### Header and home link

The header contains a text home link and a supporting descriptor. The link has an accessible home label and a visible keyboard focus state. This is a scaffold wordmark treatment, not finalized branding or a navigation system.

### Backend status

A polite live status paragraph reports checking, connected or unavailable based on the health endpoint response. Its unavailable state explains how to recover locally. All states use ordinary text; backend success does not establish flight readiness.

### Content sections

The two implemented sections pair a heading with an empty-state message and supporting explanation. Missions has no available review item; the fleet has no telemetry connection. There are no operational buttons, inputs, map or flight controls in this scaffold.

## Do's and Don'ts

### Do:

- **Do** preserve readable single-column flow and responsive gutters while this shell remains the repository entry point.
- **Do** keep backend connectivity distinct from UAV readiness.
- **Do** describe missing mission and telemetry connections honestly.
- **Do** preserve visible keyboard focus and semantic heading order.

### Don't:

- **Don't** present synthetic telemetry, invented missions or actionable flight controls as implemented capabilities.
- **Don't** interpret this scaffold record as approval of final branding, dashboard composition, raster assets or a complete visual direction.
