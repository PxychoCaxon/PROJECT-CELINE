CREATE TABLE world (
    id smallint PRIMARY KEY CHECK (id=1),
    cursor_at timestamptz NOT NULL,
    chat_until timestamptz,
    current_activity bigint,
    identity_hash text NOT NULL,
    policy jsonb NOT NULL
);
CREATE TABLE activity (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind text NOT NULL, starts timestamptz NOT NULL, ends timestamptz NOT NULL,
    reason text NOT NULL, commitment text,
    status text NOT NULL CHECK(status IN ('active','completed','interrupted')),
    CHECK(ends >= starts)
);
CREATE UNIQUE INDEX one_live_activity ON activity(status) WHERE status='active';
CREATE INDEX activity_history ON activity(starts DESC);
ALTER TABLE world ADD FOREIGN KEY(current_activity) REFERENCES activity;
CREATE TABLE inbound (
    id text PRIMARY KEY, author text NOT NULL, channel text NOT NULL, guild text,
    body text NOT NULL, at timestamptz NOT NULL, due timestamptz NOT NULL,
    state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','done','expired','failed')),
    attempts int NOT NULL DEFAULT 0, result text
);
CREATE INDEX inbox_work ON inbound(at,id) WHERE state='pending';
CREATE TABLE commitment (
    id text PRIMARY KEY REFERENCES inbound ON DELETE CASCADE, author text NOT NULL,
    channel text NOT NULL, guild text, kind text NOT NULL CHECK(kind IN ('conversation','followup')),
    created timestamptz NOT NULL, starts timestamptz, ends timestamptz,
    zone text NOT NULL, expression text NOT NULL, cause text, attended boolean NOT NULL DEFAULT false,
    status text NOT NULL CHECK(status IN ('clarify','confirmed','active','fulfilled','cancelled','missed','rescheduled')),
    CHECK(ends > starts OR (starts IS NULL AND ends IS NULL))
);
CREATE INDEX calendar ON commitment(starts, ends) WHERE status IN ('confirmed','active');
CREATE TABLE incident (
    appointment text PRIMARY KEY REFERENCES commitment ON DELETE CASCADE,
    starts timestamptz NOT NULL, ends timestamptz NOT NULL CHECK(ends>starts), cause text NOT NULL
);
CREATE TABLE event (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, at timestamptz NOT NULL,
    kind text NOT NULL, ref text, detail jsonb NOT NULL
);
CREATE INDEX event_history ON event(at DESC);
CREATE TABLE memory (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, author text NOT NULL, channel text NOT NULL,
    topic text NOT NULL, fact text NOT NULL, source text NOT NULL REFERENCES inbound ON DELETE CASCADE,
    at timestamptz NOT NULL, confidence real NOT NULL CHECK(confidence BETWEEN 0 AND 1),
    superseded boolean NOT NULL DEFAULT false, UNIQUE(source,topic)
);
CREATE UNIQUE INDEX current_fact ON memory(author,channel,topic) WHERE NOT superseded;
CREATE INDEX memory_terms ON memory USING gin(to_tsvector('simple',fact)) WHERE NOT superseded;
CREATE TABLE preference (
    author text PRIMARY KEY, quiet_start int CHECK(quiet_start BETWEEN 0 AND 23),
    quiet_end int CHECK(quiet_end BETWEEN 0 AND 23), outreach boolean NOT NULL DEFAULT true
);
CREATE TABLE outbox (
    id text PRIMARY KEY, author text NOT NULL, channel text NOT NULL, guild text,
    reason text NOT NULL, ref text NOT NULL, due timestamptz NOT NULL, expires timestamptz NOT NULL,
    state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','sending','sent','expired','failed','uncertain')),
    body text, attempts int NOT NULL DEFAULT 0, receipt text UNIQUE, sent_at timestamptz,
    first_send timestamptz, error text
);
CREATE INDEX outbox_work ON outbox(due) WHERE state IN ('pending','sending');
