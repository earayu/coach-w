-- COCH-25: one row per athlete, one row per run. Safe to run again: every statement is
-- IF NOT EXISTS, and `coachw.db.migrate` records applied versions in schema_migrations.

CREATE TABLE IF NOT EXISTS users (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    -- the phone's athlete id (Settings > 运动者 ID): how today's app is recognised
    athlete_id     TEXT NOT NULL UNIQUE,
    -- PRIVATE. Name of the invite that first wrote this athlete (COACHW_INVITES): only that
    -- invite may read or change the athlete's data. Never logged, never returned.
    invite_name    TEXT,
    -- Sign in with Apple subject, Phase 2
    apple_sub      TEXT UNIQUE,
    -- short name of the public page /u/<handle>
    handle         TEXT UNIQUE CONSTRAINT users_handle_format
                       CHECK (handle ~ '^[a-z0-9][a-z0-9_-]{1,29}$'),
    display_name   TEXT NOT NULL DEFAULT ''
                       CONSTRAINT users_display_name_length CHECK (char_length(display_name) <= 40),
    -- private until the athlete opens the page
    is_public      BOOLEAN NOT NULL DEFAULT FALSE,
    -- metres cut from both ends of every route shown anywhere
    privacy_trim_m INTEGER NOT NULL DEFAULT 200
                       CONSTRAINT users_privacy_trim_range CHECK (privacy_trim_m BETWEEN 0 AND 1000),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS workouts (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id          UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    -- HealthKit workout uuid (HAE `id`)
    external_id      TEXT NOT NULL,
    start_time       TIMESTAMPTZ NOT NULL,
    end_time         TIMESTAMPTZ NOT NULL,
    -- the run's own UTC offset, e.g. +08:00, and its local calendar day
    tz_offset        TEXT NOT NULL,
    local_date       DATE NOT NULL,
    distance_m       DOUBLE PRECISION NOT NULL,
    duration_s       DOUBLE PRECISION NOT NULL,
    avg_speed_mps    DOUBLE PRECISION NOT NULL,
    avg_heart_rate   DOUBLE PRECISION,
    elevation_gain_m DOUBLE PRECISION,
    is_indoor        BOOLEAN NOT NULL DEFAULT FALSE,
    -- trimmed by the owner's privacy_trim_m when written: the only route any display reads
    summary_polyline TEXT,
    -- PRIVATE. The untrimmed route, to redo summary_polyline when privacy_trim_m changes and for
    -- the token-protected running_page export. Never returned by a display or public endpoint.
    raw_route_json   JSONB,
    -- PRIVATE. The uploaded HAE workout without its route, so the running_page export and the
    -- merge rule stay exactly as they were with one JSON file per run (COCH-23).
    source_json      JSONB NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT workouts_user_external UNIQUE (user_id, external_id)
);

CREATE INDEX IF NOT EXISTS workouts_user_local_date ON workouts (user_id, local_date);
CREATE INDEX IF NOT EXISTS workouts_start_time ON workouts (start_time);
