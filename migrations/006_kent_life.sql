CREATE TABLE kent_daily_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    local_date TEXT NOT NULL UNIQUE,
    timezone TEXT NOT NULL,
    day_type TEXT NOT NULL CHECK(day_type IN ('weekday','weekend','special')),
    template_version TEXT NOT NULL,
    deterministic_seed TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('planned','active','completed')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE kent_schedule_blocks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    daily_plan_id INTEGER NOT NULL REFERENCES kent_daily_plans(id) ON DELETE CASCADE,
    block_key TEXT NOT NULL,
    activity TEXT NOT NULL CHECK(activity IN ('sleeping','morning_routine','commuting','working','lunch','free','family','friends','cycling','tennis','chores','watching_event','relaxing')),
    location TEXT NOT NULL CHECK(location IN ('home','garage','road','café','family_home','friend_home','tennis_court','cycling_route','restaurant')),
    availability TEXT NOT NULL CHECK(availability IN ('unavailable','limited','normal','available')),
    start_at TEXT NOT NULL,
    end_at TEXT NOT NULL,
    energy_level INTEGER NOT NULL CHECK(energy_level >= 0 AND energy_level <= 100),
    mood TEXT NOT NULL CHECK(mood IN ('calm','focused','tired','good','irritated','relaxed')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK(end_at > start_at),
    UNIQUE(daily_plan_id, block_key)
);
CREATE INDEX idx_kent_schedule_blocks_plan ON kent_schedule_blocks(daily_plan_id);
CREATE INDEX idx_kent_schedule_blocks_start ON kent_schedule_blocks(start_at);
CREATE INDEX idx_kent_schedule_blocks_end ON kent_schedule_blocks(end_at);
CREATE TRIGGER trg_kent_schedule_no_overlap BEFORE INSERT ON kent_schedule_blocks
BEGIN
  SELECT RAISE(ABORT, 'kent schedule block overlap') WHERE EXISTS (
    SELECT 1 FROM kent_schedule_blocks b WHERE b.daily_plan_id = NEW.daily_plan_id
      AND NEW.start_at < b.end_at AND NEW.end_at > b.start_at
  );
END;

CREATE TABLE kent_states (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    observed_at TEXT NOT NULL,
    local_date TEXT NOT NULL,
    schedule_block_id INTEGER REFERENCES kent_schedule_blocks(id),
    activity TEXT NOT NULL,
    location TEXT NOT NULL,
    availability TEXT NOT NULL,
    energy_level INTEGER NOT NULL CHECK(energy_level >= 0 AND energy_level <= 100),
    mood TEXT NOT NULL,
    state_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE kent_storylines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    storyline_type TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('planned','active','completed','abandoned')),
    current_step INTEGER NOT NULL DEFAULT 0,
    deterministic_seed TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL,
    next_event_due_at TEXT,
    completed_at TEXT,
    canonical_summary TEXT,
    progress_summary TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX idx_kent_storylines_active_type ON kent_storylines(storyline_type) WHERE status='active';

CREATE TABLE kent_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    storyline_id INTEGER REFERENCES kent_storylines(id),
    event_type TEXT NOT NULL,
    event_key TEXT NOT NULL UNIQUE,
    occurred_at TEXT NOT NULL,
    disclose_after TEXT NOT NULL,
    expires_at TEXT,
    event_text TEXT NOT NULL,
    importance INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE generation_life_context (
    ai_generation_id INTEGER NOT NULL REFERENCES ai_generations(id),
    kent_event_id INTEGER NOT NULL REFERENCES kent_events(id),
    selection_reason TEXT NOT NULL,
    rank INTEGER NOT NULL,
    model_reported_used INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE(ai_generation_id, kent_event_id)
);

CREATE TABLE event_disclosures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kent_event_id INTEGER NOT NULL REFERENCES kent_events(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    ai_generation_id INTEGER REFERENCES ai_generations(id),
    outbox_message_id INTEGER REFERENCES outbox_messages(id),
    status TEXT NOT NULL CHECK(status IN ('available','reserved','disclosed')),
    selected_at TEXT,
    disclosed_at TEXT,
    updated_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(kent_event_id, user_id)
);
CREATE INDEX idx_event_disclosures_status ON event_disclosures(status);

CREATE TABLE response_delay_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scheduled_job_id INTEGER NOT NULL UNIQUE REFERENCES scheduled_jobs(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    runtime_mode TEXT NOT NULL,
    requested_at TEXT NOT NULL,
    state_activity TEXT NOT NULL,
    state_location TEXT NOT NULL,
    state_availability TEXT NOT NULL,
    base_delay_seconds INTEGER NOT NULL,
    jitter_seconds INTEGER NOT NULL,
    due_at TEXT NOT NULL,
    bypass_reason TEXT CHECK(bypass_reason IN ('command','urgent_safety','no_delay_mode','none')),
    rules_version TEXT NOT NULL,
    created_at TEXT NOT NULL
);

ALTER TABLE ai_generations ADD COLUMN life_policy_version TEXT;
ALTER TABLE ai_generations ADD COLUMN schedule_rules_version TEXT;
ALTER TABLE ai_generations ADD COLUMN delay_rules_version TEXT;
ALTER TABLE ai_generations ADD COLUMN storyline_rules_version TEXT;
ALTER TABLE ai_generations ADD COLUMN kent_activity TEXT;
ALTER TABLE ai_generations ADD COLUMN kent_location TEXT;
ALTER TABLE ai_generations ADD COLUMN kent_availability TEXT;
ALTER TABLE ai_generations ADD COLUMN selected_life_event_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE ai_generations ADD COLUMN model_reported_used_life_event_count INTEGER NOT NULL DEFAULT 0;
