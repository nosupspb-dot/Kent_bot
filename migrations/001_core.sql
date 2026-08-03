CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_user_id INTEGER NOT NULL UNIQUE,
    username TEXT,
    first_name TEXT NOT NULL,
    last_name TEXT,
    language_code TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX idx_users_telegram_user_id ON users(telegram_user_id);

CREATE TABLE telegram_updates (
    update_id INTEGER PRIMARY KEY,
    telegram_user_id INTEGER,
    received_at TEXT NOT NULL,
    processed_at TEXT,
    status TEXT NOT NULL CHECK(status IN ('received', 'processed', 'failed')),
    error_type TEXT
);

CREATE INDEX idx_telegram_updates_user_id
    ON telegram_updates(telegram_user_id);
CREATE INDEX idx_telegram_updates_status ON telegram_updates(status);

CREATE TABLE messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    telegram_update_id INTEGER NOT NULL REFERENCES telegram_updates(update_id),
    direction TEXT NOT NULL CHECK(direction IN ('inbound', 'outbound')),
    message_type TEXT NOT NULL,
    text TEXT,
    telegram_message_id INTEGER,
    created_at TEXT NOT NULL
);

CREATE INDEX idx_messages_user_id ON messages(user_id);
CREATE INDEX idx_messages_telegram_update_id ON messages(telegram_update_id);
