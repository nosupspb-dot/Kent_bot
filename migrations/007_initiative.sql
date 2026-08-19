CREATE TABLE initiatives (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    scheduled_job_id INTEGER UNIQUE REFERENCES scheduled_jobs(id),
    reason_type TEXT NOT NULL CHECK(reason_type IN ('life_event','open_loop','user_plan','shared_topic','check_in')),
    reason_reference_id INTEGER,
    planned_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'planned' CHECK(status IN ('planned','cancelled','generated','sent','ignored','failed')),
    outbox_message_id INTEGER UNIQUE REFERENCES outbox_messages(id),
    sent_at TEXT,
    replied_at TEXT,
    ignored_at TEXT,
    idempotency_key TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_initiatives_user_planned ON initiatives(user_id, planned_at);
CREATE INDEX idx_initiatives_user_status ON initiatives(user_id, status);
CREATE INDEX idx_initiatives_sent ON initiatives(sent_at);

CREATE TABLE initiative_user_state (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    ignored_streak INTEGER NOT NULL DEFAULT 0,
    suppress_until TEXT,
    last_user_message_at TEXT,
    updated_at TEXT NOT NULL
);
