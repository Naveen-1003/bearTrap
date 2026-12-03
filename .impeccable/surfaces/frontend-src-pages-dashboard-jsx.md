---
version: 1
slug: "frontend-src-pages-dashboard-jsx"
primary_target: "frontend/src/pages/Dashboard.jsx"
related_targets: ["frontend/src/components/LiveFeed.jsx","frontend/src/dashboard/DashboardApp.jsx"]
---

# BearTrap Watch (defender dashboard)

Scope: Operate surface, a projected live board for a security analyst or hackathon judge. Task: see who is in the trap, how deep they are, what they just did, and acknowledge new activity. Constraints from PRODUCT.md: real data only, readable from a distance, keep browser-test locators, room for Phase 4-6 panels.

## Direction contract

THESIS: A live board where every attacker is a paper flight strip in a rack, and a strip slides out of line ("cocked") when its attacker has done something nobody has acknowledged yet. The board refuses the default dark card grid with one neon accent and a big-number hero.

OWN-WORLD: Slate-blue ground (not black), raised slate panels, cool-white strips with dark ink and a coloured callsign cell by actor (vermilion bot, signal blue human, grey unclassified), signal amber reserved for cocked strips and milestone calls, green for healthy. Barlow and Barlow Semi Condensed for everything, JetBrains Mono only for commands and raw output. Dense, ruled, 15px floor.

STORY: In three seconds the viewer knows how many intruders there are, which one needs attention, and how far down the bait chain the chosen one has descended; one click acknowledges and the strip drops back into line.

FIRST VIEWPORT: Top bar with brand, LIVE state, health lights and totals. Left 380px rack of strips (IP, surface, actor, event count, age, depth number and a depth bar). Right: a focus header for the selected or most recent attacker holding a horizontal descent track of the seven bait-chain stages (lit with points once reached), then the live event stream as large readable rows. Primary action (acknowledge) sits on the strip and in the focus header.

FORM: Air-traffic flight-strip rack, candidate 5 on my ordered list (1 ATT&CK matrix, 2 dive profile, 3 election big board, 4 bathymetric chart, 5 flight-strip rack, 6 helicorder, 7 cave survey). Seed key a7482f3d.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
