ALTER TABLE ai_generations ADD COLUMN canon_version TEXT;
ALTER TABLE ai_generations ADD COLUMN persona_prompt_version TEXT;
ALTER TABLE ai_generations ADD COLUMN dialogue_policy_version TEXT;
ALTER TABLE ai_generations ADD COLUMN response_schema_version TEXT;
ALTER TABLE ai_generations ADD COLUMN latency_ms INTEGER;
ALTER TABLE ai_generations ADD COLUMN repair_attempted INTEGER NOT NULL DEFAULT 0 CHECK(repair_attempted IN (0, 1));
ALTER TABLE ai_generations ADD COLUMN fallback_used INTEGER NOT NULL DEFAULT 0 CHECK(fallback_used IN (0, 1));
ALTER TABLE ai_generations ADD COLUMN validation_error_type TEXT;
ALTER TABLE ai_generations ADD COLUMN estimated_cost_usd TEXT;

ALTER TABLE outbox_messages ADD COLUMN next_attempt_at TEXT;
CREATE INDEX idx_outbox_pending_next_attempt
    ON outbox_messages(next_attempt_at, created_at)
    WHERE status = 'pending';
