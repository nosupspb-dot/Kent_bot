ALTER TABLE ai_generations ADD COLUMN memory_policy_version TEXT;
ALTER TABLE ai_generations ADD COLUMN memory_enabled INTEGER NOT NULL DEFAULT 1 CHECK(memory_enabled IN (0, 1));
ALTER TABLE ai_generations ADD COLUMN selected_memory_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE ai_generations ADD COLUMN model_reported_used_memory_count INTEGER NOT NULL DEFAULT 0;

CREATE TABLE user_memory_settings (
    user_id INTEGER PRIMARY KEY REFERENCES users(id),
    memory_enabled INTEGER NOT NULL DEFAULT 1 CHECK(memory_enabled IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE user_facts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    kind TEXT NOT NULL,
    value TEXT NOT NULL,
    normalized_value TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'superseded', 'deleted')),
    confidence REAL NOT NULL CHECK(confidence >= 0 AND confidence <= 1),
    importance REAL NOT NULL CHECK(importance >= 0 AND importance <= 1),
    privacy_level TEXT NOT NULL CHECK(privacy_level IN ('ordinary', 'sensitive', 'forbidden')),
    source_message_id INTEGER REFERENCES messages(id),
    first_observed_at TEXT NOT NULL,
    last_confirmed_at TEXT NOT NULL,
    confirmation_count INTEGER NOT NULL DEFAULT 1 CHECK(confirmation_count >= 0),
    superseded_by_fact_id INTEGER REFERENCES user_facts(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_user_facts_user_id ON user_facts(user_id);
CREATE INDEX idx_user_facts_user_status ON user_facts(user_id, status);
CREATE INDEX idx_user_facts_user_kind ON user_facts(user_id, kind);
CREATE INDEX idx_user_facts_normalized_value ON user_facts(normalized_value);
CREATE UNIQUE INDEX idx_user_facts_active_unique ON user_facts(user_id, kind, normalized_value) WHERE status = 'active';

CREATE TABLE user_fact_evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_fact_id INTEGER NOT NULL REFERENCES user_facts(id),
    message_id INTEGER NOT NULL REFERENCES messages(id),
    source_quote TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_user_fact_evidence_fact ON user_fact_evidence(user_fact_id);

CREATE TABLE dialogue_summaries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    conversation_buffer_id INTEGER NOT NULL REFERENCES conversation_buffers(id),
    ai_generation_id INTEGER NOT NULL REFERENCES ai_generations(id),
    start_message_id INTEGER NOT NULL REFERENCES messages(id),
    end_message_id INTEGER NOT NULL REFERENCES messages(id),
    summary_text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'deleted')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(user_id, conversation_buffer_id),
    UNIQUE(user_id, ai_generation_id)
);

CREATE TABLE relationship_states (
    user_id INTEGER PRIMARY KEY REFERENCES users(id),
    stage TEXT NOT NULL DEFAULT 'new' CHECK(stage IN ('new', 'familiar', 'friendly', 'trusted')),
    score REAL NOT NULL DEFAULT 0,
    active_days INTEGER NOT NULL DEFAULT 0,
    successful_conversations INTEGER NOT NULL DEFAULT 0,
    meaningful_memory_count INTEGER NOT NULL DEFAULT 0,
    last_active_date TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE relationship_activity_days (
    user_id INTEGER NOT NULL REFERENCES users(id),
    activity_date TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(user_id, activity_date)
);

CREATE TABLE relationship_topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    topic TEXT NOT NULL,
    normalized_topic TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'archived', 'deleted')),
    mention_count INTEGER NOT NULL DEFAULT 1,
    weight REAL NOT NULL DEFAULT 0.5,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX idx_relationship_topics_active_unique ON relationship_topics(user_id, normalized_topic) WHERE status = 'active';

CREATE TABLE open_loops (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    value TEXT NOT NULL,
    normalized_value TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open', 'resolved', 'deleted')),
    importance REAL NOT NULL CHECK(importance >= 0 AND importance <= 1),
    source_message_id INTEGER REFERENCES messages(id),
    due_at TEXT,
    first_seen_at TEXT NOT NULL,
    last_mentioned_at TEXT NOT NULL,
    resolved_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_open_loops_user_status ON open_loops(user_id, status);
CREATE UNIQUE INDEX idx_open_loops_open_unique ON open_loops(user_id, normalized_value) WHERE status = 'open';

CREATE TABLE memory_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    ai_generation_id INTEGER NOT NULL UNIQUE REFERENCES ai_generations(id),
    outbox_message_id INTEGER NOT NULL UNIQUE REFERENCES outbox_messages(id),
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'committed', 'discarded')),
    summary_text TEXT,
    summary_start_message_id INTEGER REFERENCES messages(id),
    summary_end_message_id INTEGER REFERENCES messages(id),
    created_at TEXT NOT NULL,
    committed_at TEXT,
    discarded_at TEXT
);
CREATE INDEX idx_memory_batches_status ON memory_batches(status);

CREATE TABLE memory_batch_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL REFERENCES memory_batches(id),
    candidate_type TEXT NOT NULL CHECK(candidate_type IN ('fact', 'shared_topic', 'open_loop', 'resolve_open_loop')),
    fact_kind TEXT,
    value TEXT NOT NULL,
    normalized_value TEXT NOT NULL,
    source_message_id INTEGER REFERENCES messages(id),
    source_quote TEXT,
    confidence REAL NOT NULL,
    importance REAL NOT NULL,
    target_id INTEGER,
    due_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_memory_batch_items_batch ON memory_batch_items(batch_id);

CREATE TABLE generation_memory_context (
    ai_generation_id INTEGER NOT NULL REFERENCES ai_generations(id),
    user_fact_id INTEGER REFERENCES user_facts(id),
    open_loop_id INTEGER REFERENCES open_loops(id),
    relationship_topic_id INTEGER REFERENCES relationship_topics(id),
    selection_reason TEXT NOT NULL,
    rank INTEGER NOT NULL,
    model_reported_used INTEGER NOT NULL DEFAULT 0 CHECK(model_reported_used IN (0, 1)),
    created_at TEXT NOT NULL,
    CHECK((user_fact_id IS NOT NULL) + (open_loop_id IS NOT NULL) + (relationship_topic_id IS NOT NULL) = 1)
);
CREATE INDEX idx_generation_memory_context_generation ON generation_memory_context(ai_generation_id);
CREATE UNIQUE INDEX idx_generation_memory_context_fact_unique
    ON generation_memory_context(ai_generation_id, user_fact_id)
    WHERE user_fact_id IS NOT NULL;
CREATE UNIQUE INDEX idx_generation_memory_context_loop_unique
    ON generation_memory_context(ai_generation_id, open_loop_id)
    WHERE open_loop_id IS NOT NULL;
CREATE UNIQUE INDEX idx_generation_memory_context_topic_unique
    ON generation_memory_context(ai_generation_id, relationship_topic_id)
    WHERE relationship_topic_id IS NOT NULL;
