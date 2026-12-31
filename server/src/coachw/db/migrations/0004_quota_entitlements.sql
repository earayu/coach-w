-- COCH-45 (P2.3a): the daily voice-minute ledger survives restarts, and the Pro subscription
-- bought through StoreKit 2 is recorded per account. Safe to run again.

-- Seconds of voice coaching settled per quota and day (the day in COACHW_QUOTA_TZ). The key is
-- `account:<users.id>` for an account without an invite, or `invite:<sha256 of the code>` for an
-- invite (the code itself is a secret and never stored). Written only when LiveKit settles a
-- session; reservations still in flight stay in the API's memory.
CREATE TABLE IF NOT EXISTS voice_usage_daily (
    quota_key    TEXT NOT NULL,
    day          DATE NOT NULL,
    used_seconds DOUBLE PRECISION NOT NULL DEFAULT 0
                     CONSTRAINT voice_usage_daily_used CHECK (used_seconds >= 0),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (quota_key, day)
);

CREATE INDEX IF NOT EXISTS voice_usage_daily_day ON voice_usage_daily (day);

-- What an account bought. `plan = 'pro'` counts only while `expires_at` is in the future. One
-- App Store subscription (`original_transaction_id`) unlocks one account at a time; deleting the
-- account (DELETE /v1/me) removes the row and frees the subscription.
CREATE TABLE IF NOT EXISTS user_entitlements (
    user_id                 UUID PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    plan                    TEXT NOT NULL DEFAULT 'free'
                                CONSTRAINT user_entitlements_plan CHECK (plan IN ('free', 'pro')),
    product_id              TEXT,
    original_transaction_id TEXT,
    expires_at              TIMESTAMPTZ,
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS user_entitlements_original_transaction
    ON user_entitlements (original_transaction_id) WHERE original_transaction_id IS NOT NULL;
