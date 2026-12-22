CREATE TABLE IF NOT EXISTS player_events (
    id TEXT PRIMARY KEY,
    player_name TEXT NOT NULL,
    event_type TEXT NOT NULL CHECK (event_type IN ('delete')),
    actor_subject TEXT NOT NULL,
    reason TEXT NOT NULL,
    request_id TEXT,
    deleted_match_count INTEGER NOT NULL DEFAULT 0,
    deleted_match_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_player_events_request_id
    ON player_events (request_id)
    WHERE request_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_player_events_player_created
    ON player_events (player_name, created_at, id);
