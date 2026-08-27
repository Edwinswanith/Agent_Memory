BEGIN;

CREATE TABLE IF NOT EXISTS agent_context_active_epochs (
    namespace VARCHAR(512) PRIMARY KEY,
    epoch_id VARCHAR(512) NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_context_ledger_events (
    namespace VARCHAR(512) NOT NULL,
    epoch_id VARCHAR(512) NOT NULL,
    position BIGINT NOT NULL CHECK (position > 0),
    event_id VARCHAR(512) NOT NULL,
    idempotency_key VARCHAR(512) NOT NULL,
    canonical_bytes BYTEA NOT NULL,
    previous_hash CHAR(64) NOT NULL,
    event_hash CHAR(64) NOT NULL,
    PRIMARY KEY (namespace, epoch_id, position),
    UNIQUE (namespace, epoch_id, event_id),
    UNIQUE (namespace, idempotency_key)
);

CREATE TABLE IF NOT EXISTS agent_context_ledger_heads (
    namespace VARCHAR(512) NOT NULL,
    epoch_id VARCHAR(512) NOT NULL,
    position BIGINT NOT NULL CHECK (position > 0),
    event_hash CHAR(64) NOT NULL,
    PRIMARY KEY (namespace, epoch_id)
);

CREATE TABLE IF NOT EXISTS agent_context_canary_kill_switch (
    scope VARCHAR(200) PRIMARY KEY,
    active BOOLEAN NOT NULL,
    reason VARCHAR(200),
    revision BIGINT NOT NULL CHECK (revision >= 0),
    CHECK (
        (active = FALSE AND reason IS NULL)
        OR (active = TRUE AND reason IS NOT NULL)
    )
);

COMMIT;
