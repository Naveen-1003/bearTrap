---
name: BearTrap
description: Two worlds. The FinCore ops console (the lure) and BearTrap Watch (the defender board).
colors:
  pine-800: "#0e4d3f"
  pine-900: "#0b3d32"
  pine-950: "#072e25"
  lime: "#c8e86b"
  work: "#f4f5f2"
  line: "#dfe3dc"
  ink: "#17231f"
  ink-2: "#4a5a53"
  ink-3: "#5f6e67"
  state-ok: "#1a7f4b"
  state-bad: "#b42318"
  deck-900: "#111925"
  deck-800: "#172131"
  deck-700: "#1f2b3e"
  deck-600: "#2c3b52"
  cloud: "#eef3f9"
  cloud-2: "#b4c1d1"
  cloud-3: "#8b9bb0"
  strip: "#e8edf3"
  strip-ink: "#101826"
  sig-amber: "#ffb938"
  sig-bot: "#ff6a4d"
  sig-human: "#5cb2ff"
  sig-ok: "#4fd69c"
  sig-ai: "#b9a2ff"
typography:
  portal-ui:
    fontFamily: "Public Sans Variable, system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.5
  portal-mono:
    fontFamily: "JetBrains Mono, ui-monospace, monospace"
    fontSize: "13px"
  board-ui:
    fontFamily: "Barlow, system-ui, sans-serif"
    fontSize: "16px"
    fontWeight: 400
    lineHeight: 1.45
  board-heading:
    fontFamily: "Barlow Semi Condensed, Barlow, sans-serif"
    fontSize: "22px"
    fontWeight: 600
rounded:
  control: "6px"
  panel: "8px"
  strip: "5px"
spacing:
  sm: "8px"
  md: "16px"
  lg: "24px"
components:
  portal-button-primary:
    backgroundColor: "{colors.pine-800}"
    textColor: "#ffffff"
    rounded: "{rounded.control}"
    padding: "12px 16px"
  portal-nav-active:
    backgroundColor: "{colors.lime}"
    textColor: "{colors.pine-950}"
  board-strip:
    backgroundColor: "{colors.strip}"
    textColor: "{colors.strip-ink}"
    rounded: "{rounded.strip}"
  board-button-primary:
    backgroundColor: "{colors.sig-amber}"
    textColor: "{colors.strip-ink}"
    rounded: "4px"
---

# Design System: BearTrap

## Overview

Two deliberately different worlds share one codebase.

**FinCore Ops Console (the lure, port 8080).** A modern fintech infrastructure console: a drenched pine sidebar, a warm neutral workspace, white panels with a single hairline border and no shadow, and one lime highlight. It has to be believable before it is beautiful, so it has the structure of a real product: environment badge, breadcrumb, search, role-based "requires platform-admin" answers, resource meters, services and backups tables.

**BearTrap Watch (defender board, port 8081).** A slate-blue board (not black) built for a projector. Every attacker is a cool-white flight strip in a rack; a strip slides out of line ("cocked") and wears an amber ring when its attacker did something nobody has acknowledged. The loudest thing on screen is how deep the attacker has descended the seven-stage bait chain.

## Colors

- **Pine (#0e4d3f)** is the portal's committed brand field (sidebar, login panel, primary buttons). **Lime (#c8e86b)** is the only highlight on pine: active nav, logo top, uptime bars.
- **Work (#f4f5f2)** is the portal's workspace; panels are white on it.
- **Deck (#111925 to #2c3b52)** is the board's ground and raised surfaces. **Strip (#e8edf3)** with **strip-ink (#101826)** is paper-light and carries the sessions.
- **Signal amber (#ffb938)** is reserved for "needs attention": cocked strips, milestone calls, the acknowledge action, depth fill. Bot is vermilion, human is blue, AI answers are violet, healthy is green. Colour is always paired with a word or number.

## Typography

**Update 2026-12-04 (dashboard only):** the board now uses **Bitcount Single** (variable pixel font, self-hosted) for everything, with **Modern Cyber Tech** reserved for headings once its file is added (until then headings fall through to Bitcount). The board has a **light and a dark theme** (System / Light / Dark switch in the header, default follows the OS, choice kept in localStorage key `bt-theme`). Colours are CSS variables in `frontend/src/dashboard/theme.css`; solid signal chips use `fill-*` colours that stay bright in both themes, signal text uses `sig-*` which is darker in light for AA contrast. The portal is unchanged. The Barlow/JetBrains description below is the previous dashboard.

Portal: Public Sans (one family) with JetBrains Mono only for hostnames, paths and the connection string. Board: Barlow for UI text, Barlow Semi Condensed for strip callsigns, headings and numerals, JetBrains Mono only for commands and raw output. Floor of 15px on the board (it is read from a distance); tabular numerals everywhere. All fonts are self-hosted npm packages, so the attacker-facing page makes no third-party request.

## Layout

Portal: fixed 256px sidebar (hidden under 1024px), top bar, content max 72rem, two equal-height rows of panels, backups table last. Board: 26rem rack on the left, focus panel (attacker, descent track) over the live event stream on the right; stacks under 1024px.

## Elevation & Depth

Flat. Panels use one hairline border and no shadow. The only shadow is the sign-in strip on the dark board.

## Shapes

6px controls, 8px panels, 5px strips. No pill buttons; pills are for status chips only.

## Components

- **Flight strip:** callsign cell (BOT, HUM, UNK) | IP and facts | depth number over a 10-cell gauge. Cocked = shifted right 12px with an amber ring and a "New activity" tag; selecting acknowledges it.
- **Descent track:** seven stages (backups, credentials, sensitive file, used credentials, other host, persistence, root); reached stages fill amber with the points scored.
- **Event row:** time, kind marker plus word, IP and command, response, tarpit and latency facts. Milestone rows are full-width amber bands.
- **Resource meter, services table, backups table:** portal-only, tabular figures, hairline dividers.

## Do's and Don'ts

- Do keep amber for attention only. Don't use it as decoration.
- Do keep defender words (beartrap, honeypot, decoy, canary, vaccin) out of every portal string.
- Do pair colour with text. Don't add a coloured side stripe to cards.
- Don't add a third-party font or script to the portal.
- Keep the browser-test locators (`#username`, `#access-token`, "Open Web SSH Terminal", "Live Event Telemetry", "CONNECTED", "Sign out").

## Dashboard redesign: "three rooms" (2026-12-04)

The defender board is one app with one design system and a light and a dark theme. The same six views work in both themes, grouped by what the defender is doing:

| Group | View (tab) | Job | Dominant element |
|---|---|---|---|
| Watch | **Live Feed** | the live wall | trap-layout strip (headline "attacker time wasted" + schematic) over the event stream |
| Investigate | **Investigation** | understand one attacker | attack-path graph (SVG) of the route through the fake world |
| Investigate | **Dossier & Actions**, **Session Replay** | profile, defender actions, timeline scrubber | unchanged content |
| Report | **Case File** | evidence report | paper document with verdict stamp, redaction bars, print/JSON export |
| Defend | **Vaccination & Metrics** | rules and impact numbers | unchanged content |

- **Shell:** header, session rack (left), canary banner (one slim line), one-line focus bar (hidden on Investigation and Case File, which carry the same facts), grouped tab strip (kept on one line at 1440 px). Deep links: `#view=<feed|investigation|dossier|replay|case|vaccines>&s=<session id>`; the hash follows the current view.
- **Theme:** System / Light / Dark switch (`bt-theme`). Tokens in `src/dashboard/theme.css`; light amber text is `136 80 0` so amber text and tinted chips pass AA. Case-file paper tokens `paper*`, `stamp`; printing always uses the light paper values.
- **Font:** Bitcount Single everywhere; headings fall back to it until the Modern Cyber Tech file is added.
- **Honesty rules in the UI:** the trap layout is a schematic (no map, no geography); the case file narrative is generated from recorded data only, secrets are redacted (fixed-width bars, also in the JSON export), and the bot/human label is called a heuristic.
- **Preview without Docker:** `tools/ui_mock/` has a fake API server, a dependency-free Chrome driver and `verify_ui.mjs` (107 checks: every view x both themes x three widths, test locators, theme switch, hash routing, print media, contrast audit, hostile data and failure handling).
