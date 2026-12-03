# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
Two audiences on two surfaces.
- **Defender (primary):** a security analyst or hackathon judge watching live attacker activity during a short demo (about 3 minutes). Needs to grasp, at a glance and from a few metres away, who is in the trap, how deep they have got, what they just did, and what the system did about it.
- **Attacker (the lure):** an intruder who finds an internet-facing "FinCore" ops console. They must believe it is a real, slightly neglected production console of a finance company.

## Product Purpose
BearTrap (hackathon PS-CYB-03, "The Living Hacker Trap") is a self-contained honeypot that fights back. A fake finance-company portal and a simulated Ubuntu server (`prod-fin-srv-01`) keep the attacker engaged: an AI-built persistent world, a tarpit that slows them as they go deeper, a bait chain (backup file, sudo rule, DB credentials, fake psql), and canaries. The defender dashboard shows every command live and turns it into depth, milestones and (later) MITRE mapping and one-click Nginx "vaccination". Success: the demo makes judges say "that is a real product" and understand the mechanism in seconds.

## Positioning
Cowrie and similar tools log and observe. BearTrap also traps: depth-based time-wasting, a world that remembers the attacker, ghost admin activity, canary chains, and approve-to-enforce Nginx rules.

## Operating Context
Runs locally with Docker Compose (Windows + WSL2). Attacker portal on :8080, defender dashboard on :8081 (token login, localhost only). The dashboard is shown on a projector or shared screen in a demo. Phases 1-3 are built (surfaces, logging, Dungeon Master shell, tarpit, milestones, world, Ghost Admin, LLM). Phases 4-6 (profiler, MITRE, canaries, vaccination, dossier, replay) are planned and the UI must have room for them.

## Capabilities and Constraints
- Live data available to the dashboard: sessions (ip, surface, actor, depth, events), events (type, input, response, source STATIC/CACHE/LLM, command class, tarpit delay, latency, gap), milestones (kind, points, depth), returning visitor, health (engine, db, ghost admin, LLM provider).
- Milestones and points: BACKUP_FOUND 10, CRED_FOUND 8, SENSITIVE_READ 3, PERSISTENCE 15, CRED_USED 12, HOST_REACHED 12, PRIV_ESC 12.
- Portal page text must never contain defender words (beartrap, honeypot, decoy, canary, vaccin) and must make no third-party requests. Fonts are self-hosted via npm.
- Stack is fixed: React 18, Vite, Tailwind 3, lucide-react, xterm.js; built inside the nginx Docker image.
- Existing browser test locators must keep working: `#username`, `#password`, `#access-token`, button "Open Web SSH Terminal", heading "Live Event Telemetry", "LIVE", "CONNECTED", "Sign out", error texts "Invalid credentials" and "Invalid access token", title containing "FinCore".

## Brand Commitments
Product name BearTrap. Attacker-facing brand is the fictional "FinCore Financial Technologies". The user's feedback on the first redesign: it looked cluttered, too dark and hard to read, plain and flat, not like a cyber product, AI-generated, and like a toy project. They chose a cinematic SOC for the dashboard and a modern enterprise look for the portal.

## Evidence on Hand
Screenshots of the current UI in `scripts/browser/screenshots/`. Real live data from the running stack. No customer logos, testimonials or metrics exist; none may be invented.

## Product Principles
- The depth of the attacker is the story; make it the loudest thing on the dashboard.
- Readable from a distance: demo conditions beat dense-tool conventions.
- The lure must be believable before it is beautiful.
- Real data only; empty states point to the next action.
- Everything the defender sees is calm until something happens, then unmistakable.

## Accessibility & Inclusion
Readable contrast (target WCAG AA on all text), colour never the only signal, visible keyboard focus, reduced motion respected, usable at 375 px for the portal.
