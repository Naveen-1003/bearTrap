-- BearTrap schema (docs/FINAL_PLAN.md section 6). Applied once when the Postgres volume is first created.
-- Table and column names are deliberately short and simple.
-- To change the schema during development: `docker compose down -v` (wipes data) and bring the stack up again.

-- 1. world_state: the fake world that belongs to one ATTACKER (not to one session).
--    Holds the fake files / records the AI invented and anything the attacker changed (backdoor user, cron job,
--    authorized_keys...). A returning visitor, or a second parallel connection, gets the same world back.
CREATE TABLE world_state (
    attacker_key  VARCHAR(64) PRIMARY KEY,        -- hash of a stable identity (decoy cookie / demo ip / user-agent)
    files         JSONB NOT NULL DEFAULT '{}'::jsonb,
    records       JSONB NOT NULL DEFAULT '{}'::jsonb,
    visits        INT NOT NULL DEFAULT 1 CHECK (visits >= 1),
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 2. sessions: one row per attacker connection/visit
CREATE TABLE sessions (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    attacker_key   VARCHAR(64) REFERENCES world_state (attacker_key) ON DELETE SET NULL,  -- which world this session plays in
    ip             VARCHAR(45) NOT NULL,
    user_agent     TEXT,
    surface        VARCHAR(20) NOT NULL
        CHECK (surface IN ('ADMIN_PORTAL', 'TERMINAL')),
    actor          VARCHAR(20) NOT NULL DEFAULT 'UNKNOWN'
        CHECK (actor IN ('UNKNOWN', 'AUTOMATED_BOT', 'HUMAN_OPERATOR')),
    depth          INT NOT NULL DEFAULT 0 CHECK (depth >= 0),   -- running total of milestones.points
    blocked        BOOLEAN NOT NULL DEFAULT FALSE,
    verdict        VARCHAR(20)
        CHECK (verdict IS NULL OR verdict IN ('BENIGN', 'SUSPICIOUS', 'MALICIOUS')),
    started_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_active_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at       TIMESTAMPTZ,                                  -- set when the session is closed on purpose
    end_reason     VARCHAR(20)
        CHECK (end_reason IS NULL OR end_reason IN ('IDLE', 'HIGH_VALUE', 'DEFENDER', 'BLOCKED', 'MAX_TIME'))
);
CREATE INDEX idx_sessions_ip      ON sessions (ip);
CREATE INDEX idx_sessions_started ON sessions (started_at DESC);
CREATE INDEX idx_sessions_attacker ON sessions (attacker_key);

-- 3. events: everything the attacker (or the defender) does; powers the live feed and the replay
CREATE TABLE events (
    id            SERIAL PRIMARY KEY,
    session_id    UUID NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,
    type          VARCHAR(30) NOT NULL,
        -- LOGIN_ATTEMPT | SHELL_CMD | HTTP_PROBE | FILE_DOWNLOAD | CANARY_HIT | CRED_USE | PERSISTENCE | DEFENDER_ACTION
    input         TEXT NOT NULL,          -- what the attacker sent
    response      TEXT,                   -- what the decoy answered
    source        VARCHAR(10)
        CHECK (source IS NULL OR source IN ('CACHE', 'LLM', 'STATIC')),
    command_class VARCHAR(6)
        CHECK (command_class IS NULL OR command_class IN ('LIGHT', 'MEDIUM', 'HEAVY')),  -- tarpit class of the command
    latency_ms    INT,                    -- total time the decoy took to answer
    delay_ms      INT,                    -- of which: delay deliberately injected by the tarpit
    mitre_id      VARCHAR(20),            -- e.g. T1033
    mitre_name    VARCHAR(100),           -- e.g. System Owner/User Discovery
    gap_ms        INT,                    -- time since the previous event (bot vs human timing)
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_events_session ON events (session_id, created_at);

-- 4. milestones: real progress made inside the fake world. sessions.depth is the sum of points.
--    (session_id, kind, detail) is unique so the same achievement is never counted twice.
CREATE TABLE milestones (
    id          SERIAL PRIMARY KEY,
    session_id  UUID NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,
    kind        VARCHAR(30) NOT NULL,
        -- LOGIN_BYPASS | CRED_FOUND | SENSITIVE_READ | BACKUP_FOUND | HOST_REACHED | PERSISTENCE | BAIT_OPENED | CRED_USED
    detail      VARCHAR(200) NOT NULL DEFAULT '',   -- e.g. the path, host or account involved
    points      INT NOT NULL CHECK (points >= 0),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (session_id, kind, detail)
);
CREATE INDEX idx_milestones_session ON milestones (session_id);

-- 5. canaries: tracked bait. One row per planted bait, so an alert says exactly WHICH bait was found.
CREATE TABLE canaries (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id  UUID REFERENCES sessions (id) ON DELETE SET NULL,
    kind        VARCHAR(10) NOT NULL DEFAULT 'FILE'
        CHECK (kind IN ('FILE', 'CREDENTIAL', 'URL')),
    placement   VARCHAR(100),             -- where it was planted, e.g. /opt/backups/.env.bak, .bash_history
    filename    VARCHAR(100) NOT NULL,    -- bait file name, or a label for a credential/URL
    secret      VARCHAR(200),             -- CREDENTIAL: the fake password/key that must alert when used
    triggered   BOOLEAN NOT NULL DEFAULT FALSE,
    hit_count   INT NOT NULL DEFAULT 0 CHECK (hit_count >= 0),
    hit_ip      VARCHAR(45),
    hit_ua      TEXT,
    hit_at      TIMESTAMPTZ,              -- first hit
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_canaries_session ON canaries (session_id);
CREATE UNIQUE INDEX idx_canaries_secret ON canaries (secret) WHERE secret IS NOT NULL;

-- 6. rules: auto-vaccination rules (signature is an escaped fragment, never raw attacker text)
CREATE TABLE rules (
    id            SERIAL PRIMARY KEY,
    session_id    UUID REFERENCES sessions (id) ON DELETE SET NULL,
    attack        VARCHAR(50) NOT NULL,   -- SQLI | XSS | PATH_TRAVERSAL | REVERSE_SHELL | RCE
    signature     TEXT NOT NULL,
    nginx_rule    TEXT NOT NULL,
    iptables_rule TEXT,
    status        VARCHAR(12) NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING', 'APPLIED', 'FAILED', 'ROLLED_BACK')),
    applied_at    TIMESTAMPTZ,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_rules_status ON rules (status);
