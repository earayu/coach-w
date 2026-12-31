-- COCH-39: accounts for everyone. Sign in with Apple creates a user without an invite; a seed
-- athlete claims their existing row by binding an Apple ID to it. Safe to run again.

-- 0001 already has `apple_sub TEXT UNIQUE`; kept here so a database made another way still has it.
ALTER TABLE users ADD COLUMN IF NOT EXISTS apple_sub TEXT UNIQUE;
-- PRIVATE. The address from the Apple identity token (often a private relay); never returned
-- by a display or public endpoint, never logged.
ALTER TABLE users ADD COLUMN IF NOT EXISTS email TEXT;
-- P2.3 billing; everyone is on 'free' (every feature) for now
ALTER TABLE users ADD COLUMN IF NOT EXISTS subscription_tier TEXT NOT NULL DEFAULT 'free';

-- Long-lived sign-in sessions. Only the SHA-256 of the token is stored: a database leak cannot be
-- replayed. Rotated on every refresh; a revoked token presented again revokes the whole family.
CREATE TABLE IF NOT EXISTS refresh_tokens (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    token_hash  TEXT NOT NULL UNIQUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL,
    revoked_at  TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS refresh_tokens_user ON refresh_tokens (user_id);
