CREATE TABLE voice_rarity_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    source_type TEXT NOT NULL CHECK(source_type IN ('conversation', 'initiative')),
    source_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(source_type, source_id)
);
CREATE INDEX idx_voice_rarity_user_time
    ON voice_rarity_events(user_id, source_type, created_at);
