ALTER TABLE users ADD COLUMN telegram_chat_id INTEGER;

CREATE INDEX idx_users_telegram_chat_id ON users(telegram_chat_id);

CREATE TABLE ai_generations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scheduled_job_id INTEGER NOT NULL UNIQUE REFERENCES scheduled_jobs(id),
    model TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('processing', 'completed', 'failed')),
    openai_response_id TEXT,
    input_tokens INTEGER,
    output_tokens INTEGER,
    error_type TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX idx_ai_generations_status ON ai_generations(status);
