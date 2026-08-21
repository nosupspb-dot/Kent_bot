ALTER TABLE outbox_messages ADD COLUMN delivery_type TEXT NOT NULL DEFAULT 'text'
    CHECK(delivery_type IN ('text', 'voice'));
ALTER TABLE outbox_messages ADD COLUMN asset_path TEXT;

CREATE TABLE voice_generations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    source_type TEXT NOT NULL CHECK(source_type IN ('conversation', 'initiative')),
    source_id INTEGER NOT NULL,
    transcript TEXT NOT NULL,
    model TEXT NOT NULL,
    voice TEXT NOT NULL,
    format TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending', 'processing', 'synthesized', 'sent', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    locked_at TEXT,
    local_audio_path TEXT,
    outbox_message_id INTEGER UNIQUE REFERENCES outbox_messages(id),
    error_type TEXT,
    input_text_length INTEGER NOT NULL,
    latency_ms INTEGER,
    usage_input_tokens INTEGER,
    usage_output_tokens INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(source_type, source_id)
);
CREATE INDEX idx_voice_generations_status ON voice_generations(status, created_at);

CREATE TABLE voice_user_state (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    disclosure_sent INTEGER NOT NULL DEFAULT 0 CHECK(disclosure_sent IN (0, 1)),
    updated_at TEXT NOT NULL
);
