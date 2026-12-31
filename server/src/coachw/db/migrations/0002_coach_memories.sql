-- COCH-28: what the coach should remember about an athlete across runs (a goal, an injury, how
-- they like to be talked to). Written by the coach's remember_preference tool, read into the
-- runner profile card when a session starts. Safe to run again.

CREATE TABLE IF NOT EXISTS coach_memories (
    id         BIGSERIAL PRIMARY KEY,
    user_id    UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    kind       TEXT NOT NULL
                   CONSTRAINT coach_memories_kind CHECK (kind IN ('goal', 'injury', 'preference', 'note')),
    content    TEXT NOT NULL
                   CONSTRAINT coach_memories_content_length CHECK (char_length(content) BETWEEN 1 AND 200),
    active     BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS coach_memories_user ON coach_memories (user_id, active);
