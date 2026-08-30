CREATE TABLE voice_transcriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    telegram_update_id INTEGER NOT NULL UNIQUE REFERENCES telegram_updates(update_id),
    telegram_message_id INTEGER NOT NULL,
    telegram_file_id TEXT NOT NULL,
    telegram_file_unique_id TEXT NOT NULL,
    duration_seconds INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending', 'processing', 'transcribed', 'consumed', 'failed')),
    model TEXT NOT NULL,
    transcript TEXT,
    attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts >= 0),
    max_attempts INTEGER NOT NULL DEFAULT 3 CHECK(max_attempts > 0),
    locked_at TEXT,
    last_error_type TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    transcribed_at TEXT,
    consumed_at TEXT
);

CREATE INDEX idx_voice_transcriptions_status
    ON voice_transcriptions(status, created_at);
