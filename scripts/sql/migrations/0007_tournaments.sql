CREATE TABLE tournaments (
    id text PRIMARY KEY,
    entry jsonb NOT NULL
);

CREATE UNIQUE INDEX match_history_active_tournament_fixture
    ON match_history (
        (record_payload -> 'tournament_fixture' ->> 'tournament_id'),
        (record_payload -> 'tournament_fixture' ->> 'fixture_id')
    )
    WHERE status = 'active' AND record_payload ? 'tournament_fixture';
