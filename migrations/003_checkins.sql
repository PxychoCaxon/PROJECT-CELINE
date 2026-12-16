ALTER TABLE outbox ADD COLUMN draft text;
CREATE TABLE checkin (
    intent text PRIMARY KEY REFERENCES outbox ON DELETE CASCADE,
    author text NOT NULL,
    topic text NOT NULL,
    memory_id bigint NOT NULL REFERENCES memory ON DELETE CASCADE,
    evaluated timestamptz NOT NULL,
    observations jsonb NOT NULL,
    UNIQUE(author,topic)
);
