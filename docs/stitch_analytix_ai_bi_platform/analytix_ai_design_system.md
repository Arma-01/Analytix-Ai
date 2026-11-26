---
name: "Analytix AI Design System"
description: "A high-contrast dark-mode design system for Analytix AI, pairing deep black and charcoal surfaces with electric blue accents for autonomous data analysis and business intelligence."
---

## Overview

Analytix AI is an autonomous data analysis and business intelligence platform built for analysts, data teams, and business operators who need fast, verifiable answers from their datasets. The interface balances the immediacy of a conversational AI assistant with the structural rigor of an enterprise BI workbench.

The visual direction is **Corporate / Modern Minimalism** in a disciplined dark polarity: pure black (`#000000`) and dark charcoal (`#111111`) grounds keep focus on charts, tables, and AI-generated plans, while electric blue (`#3B82F6`) and light blue (`#60A5FA`) signal primary actions, active navigation, and analytical highlights. Excessive gradients, decorative animations, and visual clutter are strictly avoided.

## Colors

The color system is anchored on a pure black canvas (`#000000`) and dark charcoal primary surfaces (`#111111`), elevated with subtle tonal steps and crisp hairline borders rather than drop shadows. Electric blue (`#3B82F6`) drives primary actions and active states, paired with light blue (`#60A5FA`) for secondary highlights and data series.

- **Primary (`#3B82F6`):** Electric blue for primary buttons, active navigation indicators, progress bars, and key chart series.
- **Secondary (`#60A5FA`):** Light blue for interactive links, secondary chart accents, and suggested question chips.
- **Surfaces (`#000000` / `#111111`):** Black app shell background with dark charcoal cards and panels, stepping up to `#1C1B1B` and `#262626` for nested containers and hover states.
- **Text (`#FFFFFF` / `#D1D5DB`):** Crisp white for headings and primary metrics, light grey for body copy, table cells, and secondary labels.
- **Semantic Status:** Emerald (`#10B981`) for Passed validation, amber (`#F59E0B`) for Needs Review, and red (`#EF4444`) for Failed validation or destructive actions.

```yaml
colors:
  surface-void: "#000000"
  surface: "#111111"
  on-surface: "#FFFFFF"
  on-surface-variant: "#D1D5DB"
  on-surface-muted: "#9CA3AF"
  surface-container: "#1C1B1B"
  surface-container-high: "#262626"
  outline: "#474646"
  outline-variant: "#313030"
  primary: "#3B82F6"
  on-primary: "#000000"
  primary-container: "#002E6A"
  on-primary-container: "#D8E2FF"
  secondary: "#60A5FA"
  on-secondary: "#001C39"
  secondary-container: "#00315D"
  on-secondary-container: "#D4E3FF"
  success: "#10B981"
  on-success: "#002113"
  success-container: "#003824"
  on-success-container: "#6FFBBE"
  warning: "#F59E0B"
  on-warning: "#2A1700"
  warning-container: "#472A00"
  on-warning-container: "#FFDDB8"
  error: "#EF4444"
  on-error: "#410004"
  error-container: "#68000A"
  on-error-container: "#FFDAD7"
```

## Typography

Analytix AI pairs **Mulish** for geometric, authoritative headlines and KPI figures with **Instrument Sans** for crisp, high-legibility UI labels and conversational AI responses, and **Spline Sans Mono** for SQL/plan steps, data types, and tabular numbers (`tabular-nums`).

```yaml
typography:
  display-lg:
    fontFamily: "Mulish"
    fontSize: 36px
    fontWeight: 700
    lineHeight: 44px
    letterSpacing: -0.5px
  display-lg-mobile:
    fontFamily: "Mulish"
    fontSize: 28px
    fontWeight: 700
    lineHeight: 36px
    letterSpacing: -0.25px
  headline-lg:
    fontFamily: "Mulish"
    fontSize: 24px
    fontWeight: 700
    lineHeight: 32px
    letterSpacing: -0.25px
  headline-md:
    fontFamily: "Mulish"
    fontSize: 20px
    fontWeight: 600
    lineHeight: 28px
    letterSpacing: -0.1px
  title-lg:
    fontFamily: "Instrument Sans"
    fontSize: 16px
    fontWeight: 600
    lineHeight: 24px
    letterSpacing: 0px
  title-md:
    fontFamily: "Instrument Sans"
    fontSize: 14px
    fontWeight: 600
    lineHeight: 20px
    letterSpacing: 0px
  body-lg:
    fontFamily: "Instrument Sans"
    fontSize: 16px
    fontWeight: 400
    lineHeight: 24px
    letterSpacing: 0px
  body-md:
    fontFamily: "Instrument Sans"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 22px
    letterSpacing: 0px
  label-lg:
    fontFamily: "Instrument Sans"
    fontSize: 14px
    fontWeight: 500
    lineHeight: 20px
    letterSpacing: 0px
  label-sm:
    fontFamily: "Instrument Sans"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0.2px
  mono-md:
    fontFamily: "Spline Sans Mono"
    fontSize: 13px
    fontWeight: 400
    lineHeight: 20px
    letterSpacing: 0px
  mono-sm:
    fontFamily: "Spline Sans Mono"
    fontSize: 12px
    fontWeight: 400
    lineHeight: 16px
    letterSpacing: 0px
```

## Layout & Spacing

The application uses a persistent left sidebar (`240px` on desktop, collapsible drawer on tablet/mobile) paired with a fluid main workspace constrained to a comfortable reading and chart width (`max-w-7xl`). A strict `4px` / `8px` spacing scale ensures aligned cards, tables, and form controls across all viewports.

```yaml
spacing:
  xs: 4px
  sm: 8px
  md: 16px
  lg: 24px
  xl: 32px
  2xl: 48px
```

## Elevation & Depth

Hierarchy on dark surfaces relies on **tonal layering and low-contrast hairline borders** (`outline-variant` `#313030`) rather than heavy drop shadows. The outer shell sits on `#000000`, primary cards and sidebars sit on `#111111`, and interactive rows or nested panels step up to `#1C1B1B` and `#262626`.

## Shapes

Cards, panels, and input containers use clean, modern corner radii (`12px` for cards, `8px` for buttons and inputs, `9999px` for status pills and avatars) to maintain a precise, technical feel without harsh 90-degree corners.

```yaml
rounded:
  sm: 4px
  DEFAULT: 8px
  md: 12px
  lg: 16px
  full: 9999px
```

## Motion & Micro-interaction

Motion is minimal, fast, and strictly functional—used for hover states, tab switches, and analysis progress indicators. No decorative loops or layout-shifting animations are permitted.

```yaml
motion:
  state-change:
    duration: 120ms
    delay: 0ms
    timingFunction: ease-out
  surface-enter:
    duration: 200ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
```

## Voice & Content Strategy

Analytix AI speaks in a **precise, analytical, and direct** voice. It avoids marketing hype and conversational filler.

- **Capitalisation:** Sentence case for headings, labels, and buttons; Title Case for brand and page titles.
- **Action labels:** Verb-first, specific outcomes (`Upload Dataset`, `Run Analysis`, `Export PDF Report`, `View Results`).
- **Numbers & Dates:** Tabular numerals (`tabular-nums`) for all metrics, row counts, percentages, and currency; ISO-friendly short dates (`Nov 26, 2026`).
- **Validation Status:** Always pair semantic color with explicit text and icon (`Passed`, `Failed`, `Needs review`).

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Badge** → `@components/badge.html` — `badge-numeric`, `badge-dot`
- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Input Field** → `@components/input-field.html` — `input-field-text`, `input-field-icon`
- **Table** → `@components/table.html` — `table-standard`, `table-interactive`, `table-selectable`
