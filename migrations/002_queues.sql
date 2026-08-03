CREATE TABLE scheduled_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    job_type TEXT NOT NULL,
    due_at TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending', 'processing', 'sent', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts >= 0),
    max_attempts INTEGER NOT NULL DEFAULT 3 CHECK(max_attempts > 0),
    locked_at TEXT,
    last_error_type TEXT,
    idempotency_key TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX idx_scheduled_jobs_status_due_at
    ON scheduled_jobs(status, due_at);
CREATE INDEX idx_scheduled_jobs_user_id ON scheduled_jobs(user_id);

CREATE TABLE conversation_buffers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    first_message_at TEXT NOT NULL,
    last_message_at TEXT NOT NULL,
    scheduled_job_id INTEGER NOT NULL REFERENCES scheduled_jobs(id),
    state TEXT NOT NULL DEFAULT 'pending'
        CHECK(state IN ('pending', 'processing', 'sent', 'failed')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE UNIQUE INDEX idx_conversation_buffers_pending_user
    ON conversation_buffers(user_id) WHERE state = 'pending';
CREATE INDEX idx_conversation_buffers_user_id
    ON conversation_buffers(user_id);

CREATE TABLE conversation_buffer_messages (
    buffer_id INTEGER NOT NULL REFERENCES conversation_buffers(id),
    message_id INTEGER NOT NULL REFERENCES messages(id),
    PRIMARY KEY (buffer_id, message_id),
    UNIQUE (message_id)
);

CREATE TABLE outbox_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    text TEXT NOT NULL,
    reply_to_message_id INTEGER,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending', 'processing', 'sent', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts >= 0),
    max_attempts INTEGER NOT NULL DEFAULT 3 CHECK(max_attempts > 0),
    locked_at TEXT,
    idempotency_key TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    sent_at TEXT,
    telegram_message_id INTEGER,
    last_error_type TEXT
);

CREATE INDEX idx_outbox_messages_status_created_at
    ON outbox_messages(status, created_at);
CREATE INDEX idx_outbox_messages_status_locked_at
    ON outbox_messages(status, locked_at);
CREATE INDEX idx_outbox_messages_user_id ON outbox_messages(user_id);
