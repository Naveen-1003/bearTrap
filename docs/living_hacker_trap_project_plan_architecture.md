# Living Hacker Trap (Smart Decoy System) — Project Blueprint & Architecture

## 1. Project Overview
An active cyber-deception platform (smart honeypot) that lures attackers into realistic, 100% isolated decoy environments, keeps them engaged while wasting their time, profiles their behavior in real time, and automatically generates firewall/WAF rules to protect real production systems.

### Base Requirements
* **Lure & Contain:** Expose realistic decoy targets (a Fake Admin Login Portal and a Fake Server Terminal/Database) sealed inside isolated Docker containers.
* **Engage & Track:** Respond convincingly like a real server, log every keystroke/command, and track downloaded bait files (Canary Tokens).
* **Alert & Block:** Stream live telemetry to a Defender Dashboard with session replay and a one-click block/vaccination action.

---

## 2. System Architecture

All 5 innovation modules operate as lightweight middleware layers inside a single unified **FastAPI Decoy Engine**, reading and writing to the same live event stream and PostgreSQL database.

```text
                        [ Attacker ]
                             │
                             ▼
                ┌─────────────────────────┐
                │   Nginx Reverse Proxy   │◄─────── (Auto-Vaccination: Dynamic WAF/Block Rules)
                └────────────┬────────────┘
                             │
             ┌───────────────┴───────────────┐
             ▼                               ▼
   [ Fake Admin Portal ]          [ Fake Web/SSH Terminal ]
   (React / HTML Decoy)             (WebSocket / Socket)
             │                               │
             └───────────────┬───────────────┘
                             ▼
     ┌───────────────────────────────────────────────┐
     │        FastAPI Decoy Engine (Middleware)      │
     ├───────────────────────────────────────────────┤
     │ 1. Tarpit Engine (Depth Score + Jitter)       │
     │ 2. Profiler (Bot vs Human + MITRE Mapping)    │
     │ 3. AI Dungeon Master (Cache + LLM Adapter)    │
     │ 4. Auto-Vaccination (Payload -> Nginx Rule)   │
     └───────┬───────────────────────────────┬───────┘
             │                               │
             ▼                               ▼
  ┌─────────────────────┐         ┌─────────────────────┐
  │  Isolated Docker    │         │     PostgreSQL      │
  │  (Ghost Admin Cron) │         │ (Logs, State, Rules)│
  └─────────────────────┘         └──────────┬──────────┘
                                             │
                                  (Live WebSocket Stream)
                                             ▼
                                  ┌─────────────────────┐
                                  │ Defender Dashboard  │
                                  │ (React + Tailwind)  │
                                  └─────────────────────┘
```

---

## 3. Tech Stack

| Layer | Technology | Purpose |
| :--- | :--- | :--- |
| **Isolation / Sandbox** | **Docker** | Sealed decoy container running the fake filesystem and Ghost Admin daemon. |
| **Backend Engine** | **Python + FastAPI** | Command interception, middleware pipeline, REST API, and WebSockets. |
| **Database** | **PostgreSQL** | Persistent storage for sessions, command logs, AI world state, canary hits, and WAF rules. |
| **AI Dungeon Master** | **Ollama (`llama3.2`)** OR **Gemini Flash API** | Swappable LLM adapter controlled via `.env` (`LLM_PROVIDER=local` or `gemini`) depending on available hardware. |
| **Reverse Proxy / WAF** | **Nginx** | Routes traffic to decoys and enforces dynamically generated block/WAF rules. |
| **Frontend / Dashboard** | **React + Tailwind CSS** | Live Defender Dashboard, Attacker Dossier, Session Replay, and Fake Admin Portal. |

---

## 4. Core Decoy Surfaces

Focus strictly on two high-impact surfaces to ensure polish and reliability:
1. **Fake Admin Login Portal (`/admin`):**
   * Accepts intentionally weak credentials (e.g., `admin / admin123`) or SQL injection payloads (`' OR 1=1 --`) to lure attackers inside.
   * Once inside, displays fake internal dashboards, database links, and downloadable bait files (Canary Tokens).
2. **Fake Interactive Terminal (Web Terminal / SSH Gateway):**
   * Simulates a Linux production server (`prod-fin-srv-01`).
   * Routes every command through the FastAPI middleware before returning a response.

---

## 5. Detailed Technical Specs: The 5 Innovation Modules

### Module 1: AI Dungeon Master (Infinite Procedural Decoy)
* **Hybrid Fast-Path Architecture:**
  * **Tier 1 (Instant Cache / Real Container):** Standard commands (`ls`, `pwd`, `whoami`, `id`, `clear`) execute in `<50ms` using cached/container state to prevent latency from exposing the honeypot.
  * **Tier 2 (LLM Hallucination):** Unknown file reads (`cat /var/backups/q4_salaries.csv`), custom SQL queries, or off-script probes route to the LLM.
* **Swappable LLM Adapter (`llm_adapter.py`):**
  * Abstract base interface `generate_response(prompt, session_state)`.
  * Reads `LLM_PROVIDER` from `.env`:
    * `ollama`: Calls local `http://localhost:11434/api/generate` using `llama3.2`.
    * `gemini`: Calls Google Gemini Flash API.
* **State Consistency:** Every hallucinated file, directory, or database row is saved to PostgreSQL (`ai_world_state`) as JSON so that running `ls` or `cat` a second time returns the exact same fake data.
* **Adaptive Mode:** Checks the Profiler's classification. If `BOT`, returns fast, simple bait. If `HUMAN`, introduces realistic friction (e.g., occasional `Permission denied` or `Session expired` prompts).

### Module 2: Sunk Cost Tarpit (Digital Quicksand)
* **Depth Scoring:** Each attacker session has a `depth_score` (starts at `0`, increments on login bypass, directory traversal, file reads, or payload attempts).
* **Breadcrumb Trail:**
  1. Weak login or `.env` file exposes a hint to `/opt/backups/`.
  2. `/opt/backups/` contains an encrypted archive + a fake admin note (`readme_temp.txt`) hinting at the password.
  3. Unlocking/accessing the target leads to a downloadable bait file embedded with a **Canary Token**.
* **Dynamic Latency Injection:** Middleware applies `asyncio.sleep(jitter)` scaling with `depth_score` (e.g., `0.2s` early on, scaling up to `2.5s–4.0s` deep in the trap) to waste attacker time without causing a timeout.
* **Canary Token Tracker:** Bait files (PDF/DOCX/HTML/Links) contain a unique tracking URL (`GET /api/canary/{token_id}`). Opening the file immediately triggers a high-severity alert on the dashboard with the opener's IP and User-Agent.

### Module 3: Truman Show Effect (Ghost Admins)
* **Background Activity Daemon (`ghost_admin.py`):** Runs inside the isolated Docker container.
* **Simulated Noise:**
  * Periodically appends realistic entries to `/var/log/auth.log` and `/var/log/syslog` (e.g., `[INFO] admin_rajesh rotated prod-db keys — temp backup in /tmp`).
  * Injects fake active sessions and background processes into `who`, `w`, and `ps aux` command outputs so the server never looks empty or idle.

### Module 4: Auto-Vaccination Loop (Self-Healing Security)
* **Payload Inspection:** Scans incoming HTTP requests (headers, query params, body) and terminal inputs for exploit signatures (SQLi, XSS, path traversal, reverse shells like `bash -i`, `nc -e`, `curl | sh`).
* **Rule Generation:** Extracts the malicious pattern and generates:
  1. An **Nginx `location` / `if` WAF rule** blocking that exact attack signature globally.
  2. An **IP block rule** (`deny <ip>;`).
* **One-Click Vaccination:** Clicking **"Vaccinate"** on the Defender Dashboard calls `POST /api/vaccinate/{rule_id}`, which writes the rule to `/etc/nginx/conf.d/auto_vaccine.conf` and runs `nginx -s reload` to enforce it live.

### Module 5: Live Hacker Profiling & MITRE ATT&CK Mapping
* **Human vs. Bot Classifier:**
  * Tracks `inter_command_ms` (time between commands), command burst rate, and common human typos (`sl`, `cd..`, `whoaim`).
  * **Heuristic:** Consistent `<200ms` intervals or high-speed sequential probes = `AUTOMATED_BOT`. Irregular intervals (`>800ms`) + typos/exploration = `HUMAN_OPERATOR`.
* **MITRE ATT&CK Auto-Mapping:**
  * Fast JSON lookup dictionary mapping commands to official tactics (e.g., `whoami` $\rightarrow$ `T1033: System Owner Discovery`, `cat /etc/passwd` $\rightarrow$ `T1087: Account Discovery`, `curl`/`wget` $\rightarrow$ `T1105: Ingress Tool Transfer`).
  * Falls back to the LLM adapter for unrecognized complex commands.

---

## 6. PostgreSQL Database Schema

```sql
-- 1. Attacker Sessions
CREATE TABLE sessions (
    session_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ip_address VARCHAR(45) NOT NULL,
    user_agent TEXT,
    entry_surface VARCHAR(20) NOT NULL, -- 'ADMIN_PORTAL' or 'TERMINAL'
    actor_type VARCHAR(20) DEFAULT 'UNKNOWN', -- 'AUTOMATED_BOT', 'HUMAN_OPERATOR'
    depth_score INT DEFAULT 0,
    is_blocked BOOLEAN DEFAULT FALSE,
    started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_active_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 2. Command & Action Event Log (Powers Live Feed & Replay)
CREATE TABLE events (
    event_id SERIAL PRIMARY KEY,
    session_id UUID REFERENCES sessions(session_id) ON DELETE CASCADE,
    event_type VARCHAR(30) NOT NULL, -- 'LOGIN_ATTEMPT', 'SHELL_CMD', 'HTTP_PROBE', 'FILE_DOWNLOAD'
    input_payload TEXT NOT NULL,
    decoy_response TEXT,
    mitre_tactic_id VARCHAR(20),
    mitre_tactic_name VARCHAR(100),
    inter_event_ms INT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 3. AI Dungeon Master World State (Keeps Hallucinations Consistent)
CREATE TABLE ai_world_state (
    session_id UUID PRIMARY KEY REFERENCES sessions(session_id) ON DELETE CASCADE,
    virtual_fs JSONB DEFAULT '{}'::jsonb,
    virtual_db JSONB DEFAULT '{}'::jsonb,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 4. Canary Tokens (Tracked Bait Files)
CREATE TABLE canary_tokens (
    token_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID REFERENCES sessions(session_id),
    filename VARCHAR(100) NOT NULL,
    triggered BOOLEAN DEFAULT FALSE,
    triggered_ip VARCHAR(45),
    triggered_at TIMESTAMP
);

-- 5. Auto-Vaccination Rules
CREATE TABLE vaccination_rules (
    rule_id SERIAL PRIMARY KEY,
    session_id UUID REFERENCES sessions(session_id),
    attack_vector VARCHAR(50) NOT NULL, -- 'SQLI', 'REVERSE_SHELL', 'PATH_TRAVERSAL'
    extracted_signature TEXT NOT NULL,
    nginx_rule_snippet TEXT NOT NULL,
    is_applied BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

---

## 7. API & WebSocket Endpoints

* `POST /api/decoy/login` — Handles Fake Admin Portal login attempts, logs SQLi/creds, returns decoy session.
* `WS /ws/terminal/{session_id}` — Interactive fake shell connected to the middleware pipeline.
* `GET /api/canary/{token_id}` — Silent tracking pixel/endpoint triggered when a bait file is opened.
* `WS /ws/dashboard` — Pushes real-time events, profiler updates, and canary alerts to the Defender Dashboard.
* `GET /api/sessions` & `GET /api/sessions/{session_id}/replay` — Fetches session list and ordered event timeline for replay.
* `POST /api/vaccinate/{rule_id}` — Applies the generated Nginx rule and blocks the attacker live.

---

## 8. Recommended Folder Structure

```text
living-hacker-trap/
├── docker-compose.yml          # Orchestrates Postgres, FastAPI, Nginx, and Decoy Container
├── .env                        # LLM_PROVIDER (ollama|gemini), GEMINI_API_KEY, DB_URL
├── nginx/
│   ├── nginx.conf              # Main reverse proxy config
│   └── conf.d/
│       └── auto_vaccine.conf   # Dynamically updated by Auto-Vaccination module
├── decoy-container/
│   ├── Dockerfile              # Isolated lightweight Ubuntu/Alpine container
│   └── ghost_admin.py          # Background script generating fake logs & processes
├── backend/
│   ├── main.py                 # FastAPI entry point & WebSocket manager
│   ├── database.py             # PostgreSQL connection & models
│   ├── middleware/
│   │   ├── llm_adapter.py      # Swappable Ollama (Llama 3.2) / Gemini Flash client
│   │   ├── dungeon_master.py   # Hybrid cache + AI state manager
│   │   ├── tarpit.py           # Depth scoring & dynamic latency jitter
│   │   ├── profiler.py         # Bot vs Human heuristics + MITRE ATT&CK lookup
│   │   └── vaccinator.py       # Payload extractor & Nginx rule generator
│   └── data/
│       └── mitre_map.json      # Fast command-to-MITRE lookup table
└── frontend/
    └── src/
        ├── pages/
        │   ├── FakeAdminLogin.jsx  # Decoy surface #1
        │   ├── FakeTerminal.jsx    # Decoy surface #2
        │   └── Dashboard.jsx       # Live Defender Dashboard
        └── components/
            ├── AttackerDossier.jsx # Bot vs Human + MITRE tags
            ├── SessionReplay.jsx   # Timeline command scrubber
            └── VaccinePanel.jsx    # One-click Nginx rule deployment
```

---

## 9. Phase-Locked Build Order

1. **Phase 1 (Foundation):** Spin up `docker-compose.yml` with PostgreSQL, Nginx, and the empty FastAPI backend. Apply the SQL schema.
2. **Phase 2 (Decoy Surfaces + Logging):** Build the Fake Admin Login and Fake Terminal UI; wire them to FastAPI so every input is saved to PostgreSQL and broadcast over `WS /ws/dashboard`.
3. **Phase 3 (Deception Middleware):** Implement the hybrid cache + `llm_adapter.py` (test both `llama3.2` and `gemini`), add `tarpit.py` jitter, and start `ghost_admin.py` inside the decoy container.
4. **Phase 4 (Intelligence & Defense):** Add `profiler.py` (Bot/Human + MITRE JSON), wire up Canary Token links, and build `vaccinator.py` to write rules to `auto_vaccine.conf` and reload Nginx.
5. **Phase 5 (Dashboard & Demo Polish):** Finish the Defender Dashboard (live feed, Attacker Dossier, replay viewer, One-Click Vaccinate button) and rehearse the end-to-end attack $\rightarrow$ trap $\rightarrow$ vaccinate demo.

---

## Browser AI Brainstorming Chat

### User
I chose this problem statement for a hackathon. So they told what to do but in order to outshine others, i need to add some innovation or uniqueness to the solution. So can you first tell me what they asked to build in short and then elaborate what are the uniqueness we can add to it, think diversely as if there is no limits to your thinking. Spread to other domains too for innovation purposes. It's time to shineeeeeeee!!!!
*(Attached images: PS-CYB-03 — Cybersecurity: Build a Living Hacker Trap (Smart Decoy System). Problem: Traditional security tools act like locks on a front door... security teams need a smart active trap that lures curious attackers into convincing fake systems, wastes their time safely, records every move they make, and automatically blocks them before they ever reach real data. Example scenario: Attacker probes company network, spots exposed admin login page and database link, both are decoys, sealed 100% inside a fake room, live dashboard alerts defender, replays commands, tracks bait file, generates one-click block rule for real firewall. Suggested stack: Isolated Containers, Deception / Honeypots, Canary Tokens.)*

### Assistant
**What They Asked You to Build (In Short)**
You need to build an active cyber-deception platform (a smart honeypot) that flips the script on attackers instead of waiting passively for a breach:
* **Lure & Contain:** Deploy realistic decoy assets (like a fake admin login or database link) inside isolated containers so attackers stay 100% sealed in a fake environment.
* **Engage & Track:** Respond convincingly like a real server to waste the attacker's time while recording every command they type and tracking any bait files (canary tokens) they download.
* **Alert & Block:** Feed everything into a live defender dashboard that replays the attack and generates a one-click firewall block rule.

**How to Outshine Everyone Else**
1. **Game Design: The "AI Dungeon Master" (Infinite Procedural Decoys)** — Dynamic hallucination via fast LLM for off-script commands + adaptive difficulty for bots vs. humans.
2. **Behavioral Psychology: The "Sunk Cost" Tarpit** — Breadcrumb rabbit holes + stealth latency injection (tarpitting) to drain attacker time and compute.
3. **Theater & Simulation: The "Truman Show" Effect** — Ghost Admins running background scripts, fake logs, and active processes so the server doesn't feel suspiciously quiet.
4. **Immunology & Biology: The "Auto-Vaccination" Loop** — Extract attack signatures (SQLi, XSS, reverse shells) and auto-generate custom WAF/Nginx/YARA rules to vaccinate real production servers.
5. **Forensics & Biometrics: "Human vs. Bot" Attacker Profiling** — Keystroke/command timing dynamics to classify Bot vs. Human + real-time MITRE ATT&CK auto-mapping.
6. **Cinema & UX: "Threat Cinema" Time-Travel Replay** — Interactive video-player-style timeline scrubber with AI-annotated chapters.

### User
Can we include all 1 to 5 to our solution? Check if it is feasible and tell me

### Assistant
Yes, it is 100% feasible—as long as you build one unified Decoy Engine (Python/FastAPI in front of an isolated Docker container) and treat features 1–5 as lightweight middleware modules tapping into the same event stream.
* **Feasibility Breakdown:**
  * 1. AI Dungeon Master (Low–Med): Hybrid cache for common commands + LLM with session JSON state for off-script probes.
  * 2. Sunk Cost Tarpit (Low): Depth score + `asyncio.sleep()` jitter + 3-step breadcrumb trail to canary token.
  * 3. Truman Show (Low): Background cron/Python script writing fake admin logs and active processes.
  * 4. Auto-Vaccination Loop (Medium): Regex + LLM rule generator outputting Nginx/ModSecurity WAF rules wired to a local reverse proxy.
  * 5. Attacker Profiling & MITRE (Low–Med): Command timing heuristics + fast JSON MITRE lookup table with LLM fallback.
* **Two Traps to Avoid:** Stick to two decoy surfaces (Fake Admin Portal + Fake Terminal) and use a hybrid cache so LLM latency doesn't break the illusion.

### User
Summarize the plan so that with that i can make the ppt for the hackathon. The summary should include the base as well as the 5 unique features we saw now which i wanted. Use as minimum jargons as possible in the plan but it should be well detailed. Mention the most suitable tech stack too for me. Analyze carefully what we have discussed and devise the summary for me because i will be sharing this to my teammates

### Assistant
Provided a low-jargon, presentation-ready summary covering:
1. Core Problem & Base Solution
2. All 5 Unique Innovations explained in plain English
3. End-to-End Flow for the Architecture Slide
4. Most Suitable Tech Stack (Docker, Python/FastAPI, Gemini Flash / Groq, React + Tailwind, SQLite/PostgreSQL, Nginx, Canary Tokens)
5. Suggested 3-Member Team Role Split.

### User
Aside the member assignment give me the whole project details and architecture as a md file. The plan in the md file should be very detailed but don't add unnecessary information to it cuz I will be using this md file to guide my team to build the project. For db, I will use postgres itself and for AI dungeon master, I will use either llama 3.2 or gemini flash API depends on the computer resources I have at that moment. Now create the plan md file for me. Have a section called Chat in the end where this whole chat should be exported as text and stored in it for future reference