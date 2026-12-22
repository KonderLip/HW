CREATE TABLE moderation_results (
    id SERIAL PRIMARY KEY,
    item_id INTEGER REFERENCES advertisements(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'completed', 'failed')),
    is_violation BOOLEAN,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    processed_at TIMESTAMPTZ,
    CHECK (
        (status = 'pending' AND processed_at IS NULL
            AND is_violation IS NULL AND error_message IS NULL)
        OR (status = 'completed' AND processed_at IS NOT NULL
            AND is_violation IS NOT NULL AND error_message IS NULL)
        OR (status = 'failed' AND processed_at IS NOT NULL
            AND is_violation IS NULL AND error_message IS NOT NULL)
    )
);

CREATE INDEX moderation_results_item_idx ON moderation_results (item_id);
CREATE INDEX moderation_pending_idx ON moderation_results (created_at)
    WHERE status = 'pending';
CREATE INDEX moderation_failed_idx ON moderation_results (processed_at)
    WHERE status = 'failed';

CREATE TABLE outbox (
    id BIGSERIAL PRIMARY KEY,
    event_id UUID NOT NULL UNIQUE,
    topic TEXT NOT NULL,
    key TEXT NOT NULL,
    payload JSONB NOT NULL,
    trace_id TEXT NOT NULL DEFAULT gen_random_uuid()::text,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    published_at TIMESTAMPTZ
);

CREATE INDEX outbox_unpublished_idx ON outbox (id) WHERE published_at IS NULL;

CREATE TABLE processed_events (
    event_id UUID PRIMARY KEY,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
