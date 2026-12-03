---
version: 1
slug: "frontend-src-pages-fakeinternalportal-jsx"
primary_target: "frontend/src/pages/FakeInternalPortal.jsx"
related_targets: ["frontend/src/pages/FakeAdminLogin.jsx","frontend/src/pages/FakeTerminal.jsx"]
---

# FinCore Ops Console (attacker-facing portal)

Scope: Operate surface, the lure. Task for the (hostile) visitor: sign in, find hosts, backups and database access. It must be believable before it is beautiful, must contain no defender words, and must make no third-party requests.

## Direction contract

THESIS: A modern fintech infrastructure console that looks like a maintained, current product (shell with sidebar, environment badge, search, breadcrumbs), with real structure instead of a template page. It refuses the plain centred form plus four stat cards look.

OWN-WORLD: Drenched pine-green sidebar and login panel (#0e4d3f family), warm neutral workspace (#f5f6f3), white panels with one hairline border and no shadow, a single lime highlight (#c8e86b) for the active nav item and primary actions on pine, deep pine for primary buttons on light. Public Sans for UI, JetBrains Mono only for hostnames, paths and the connection string.

STORY: The visitor believes this is FinCore's real production console: a PRODUCTION badge, a sidebar of areas, a host summary, services with state, backups to download, a database access note. Restricted areas answer "requires platform-admin role" like a real RBAC product.

FIRST VIEWPORT: Login: pine left panel with an authored platform-status board (services and uptime), right panel the sign-in form. Console: pine sidebar (Overview, Services, Backups, Databases, Access control, Audit log), top bar with environment badge, search and account, then a host header (name, online state, address, uptime, load), the services table, the database access note and the backups table.

FORM: Modern enterprise console with a drenched sidebar (the user chose "modern enterprise").

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
