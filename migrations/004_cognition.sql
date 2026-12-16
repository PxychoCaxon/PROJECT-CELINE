ALTER TABLE world ADD COLUMN version bigint NOT NULL DEFAULT 1,
    ADD COLUMN needs jsonb NOT NULL DEFAULT '{"energy":0.7,"attention":0.8,"curiosity":0.65,"social":0.5,"load":0.2,"rest":0.3}';
ALTER TABLE inbound ADD COLUMN attachments jsonb NOT NULL DEFAULT '[]',
    ADD COLUMN deferrals int NOT NULL DEFAULT 0,
    ADD COLUMN observations jsonb NOT NULL DEFAULT '[]',
    ADD COLUMN burst text REFERENCES inbound ON DELETE SET NULL;
ALTER TABLE commitment ADD COLUMN evidence text, ADD COLUMN confidence real NOT NULL DEFAULT 1,
    ADD COLUMN priority int NOT NULL DEFAULT 70, ADD COLUMN reminder_policy text NOT NULL DEFAULT 'agreed window';

-- Existing history rows are completed observations. Runnable events use the same journal.
ALTER TABLE event ADD COLUMN actor text NOT NULL DEFAULT 'world',
    ADD COLUMN correlation text, ADD COLUMN cause bigint REFERENCES event ON DELETE SET NULL,
    ADD COLUMN version bigint, ADD COLUMN schema_version int NOT NULL DEFAULT 1,
    ADD COLUMN dedup text UNIQUE, ADD COLUMN status text NOT NULL DEFAULT 'done'
        CHECK(status IN ('pending','done','failed','leased','expired')),
    ADD COLUMN due timestamptz, ADD COLUMN attempts int NOT NULL DEFAULT 0,
    ADD COLUMN checkpoint jsonb NOT NULL DEFAULT '{}';
CREATE INDEX event_due ON event(due,id) WHERE status IN ('pending','leased');
CREATE INDEX event_actor ON event(actor,at);
CREATE TABLE conversation_thread (
    author text NOT NULL, channel text NOT NULL, state text NOT NULL, last_user timestamptz NOT NULL,
    previous_user timestamptz, last_reply timestamptz, until_at timestamptz,
    expectation text, unresolved text, source text REFERENCES inbound ON DELETE CASCADE,
    previous_state text, previous_expectation text, summary text, summary_at timestamptz, turns int NOT NULL DEFAULT 1,
    PRIMARY KEY(author,channel)
);
ALTER TABLE memory ALTER COLUMN source DROP NOT NULL, ALTER COLUMN author DROP NOT NULL,
    ALTER COLUMN channel DROP NOT NULL, ADD COLUMN category text NOT NULL DEFAULT 'participant',
    ADD COLUMN origin bigint REFERENCES event ON DELETE CASCADE, ADD COLUMN inferred boolean NOT NULL DEFAULT false,
    ADD COLUMN importance real NOT NULL DEFAULT 0.75 CHECK(importance BETWEEN 0 AND 1),
    ADD COLUMN confirmed timestamptz, ADD COLUMN review_at timestamptz, ADD COLUMN embedding real[],
    ADD COLUMN concepts text[] NOT NULL DEFAULT '{}', ADD COLUMN identity text UNIQUE,
    ADD CHECK(source IS NOT NULL OR origin IS NOT NULL), ADD CHECK((author IS NULL)=(channel IS NULL));
CREATE INDEX memory_scope ON memory(author,channel,category,at);
CREATE INDEX memory_concepts ON memory USING gin(concepts);
CREATE TABLE memory_evidence (
    memory_id bigint REFERENCES memory ON DELETE CASCADE, origin bigint REFERENCES event ON DELETE CASCADE,
    at timestamptz NOT NULL, kind text NOT NULL, PRIMARY KEY(memory_id,origin)
);
CREATE TABLE memory_link (
    earlier bigint REFERENCES memory ON DELETE CASCADE, later bigint REFERENCES memory ON DELETE CASCADE,
    relation text NOT NULL, evidence bigint REFERENCES event ON DELETE CASCADE,
    confidence real NOT NULL CHECK(confidence BETWEEN 0 AND 1), at timestamptz NOT NULL,
    PRIMARY KEY(earlier,later,relation)
);
CREATE TABLE interest (
    topic text PRIMARY KEY, weight real NOT NULL CHECK(weight BETWEEN 0 AND 1), last_used timestamptz,
    parent text REFERENCES interest, initial real NOT NULL
);
INSERT INTO interest(topic,weight,initial) VALUES
    ('evolution and natural selection',.9,.9),('game theory and strategic interaction',.9,.9),
    ('cognitive biases and behavioral psychology',.85,.85),('nature and animal behavior',.8,.8),
    ('ancient history and civilizations',.8,.8),('human social behavior',.75,.75),
    ('ecology and complex systems',.75,.75),('anthropology',.7,.7),('philosophy of mind',.65,.65),
    ('archaeology',.65,.65);
CREATE TABLE research_question (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, question text NOT NULL,
    origin bigint UNIQUE NOT NULL REFERENCES memory ON DELETE CASCADE, topic text NOT NULL,
    depth int NOT NULL DEFAULT 0, status text NOT NULL DEFAULT 'open', updated timestamptz NOT NULL
);
CREATE TABLE media_item (
    key text PRIMARY KEY, provider text NOT NULL, url text NOT NULL, title text NOT NULL, topic text NOT NULL,
    metadata jsonb NOT NULL, discovered timestamptz NOT NULL, examined timestamptz,
    fingerprint text NOT NULL, saved_for timestamptz, UNIQUE(provider,fingerprint)
);
CREATE INDEX media_pending ON media_item(provider,discovered) WHERE examined IS NULL;
CREATE TABLE feed_health (
    source text PRIMARY KEY, success timestamptz, last_item text, errors int NOT NULL DEFAULT 0,
    checked timestamptz NOT NULL, status text NOT NULL
);
CREATE TABLE daily_usage (
    day date NOT NULL, task text NOT NULL, calls int NOT NULL DEFAULT 0, failures int NOT NULL DEFAULT 0,
    input_tokens bigint NOT NULL DEFAULT 0, output_tokens bigint NOT NULL DEFAULT 0,
    milliseconds bigint NOT NULL DEFAULT 0, PRIMARY KEY(day,task)
);
CREATE TABLE decision_trace (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, at timestamptz NOT NULL, origin bigint REFERENCES event ON DELETE CASCADE,
    version bigint, selected text NOT NULL, reason text NOT NULL, model text, refs bigint[] NOT NULL DEFAULT '{}',
    candidates text[] NOT NULL DEFAULT '{}',validation text NOT NULL DEFAULT 'accepted',activity bigint REFERENCES activity,
    outcome text,relevance real,runtime_ms int
);
CREATE TABLE runtime_counter(day date NOT NULL,metric text NOT NULL,total bigint NOT NULL DEFAULT 0,
    PRIMARY KEY(day,metric));
ALTER TABLE outbox ADD COLUMN origin bigint REFERENCES event ON DELETE CASCADE, ADD COLUMN topic text,
    ADD COLUMN evaluated timestamptz, ADD COLUMN decision text;
CREATE TABLE reflection_segment (
    run bigint REFERENCES event ON DELETE CASCADE, author text NOT NULL, channel text NOT NULL,
    level int NOT NULL, part int NOT NULL, summary jsonb NOT NULL, PRIMARY KEY(run,author,channel,level,part)
);
CREATE TABLE provider_cache (
    key text PRIMARY KEY, value jsonb NOT NULL, expires timestamptz NOT NULL
);
-- Edges inherit the evidence and revision lifetime of their source memories.
CREATE VIEW topic_edges AS SELECT a.topic AS earlier_topic,b.topic AS later_topic,
    a.author,a.channel,l.relation,l.evidence,l.confidence,l.at AS validated
    FROM memory_link l JOIN memory a ON a.id=l.earlier JOIN memory b ON b.id=l.later;
CREATE INDEX event_correlation ON event(correlation,id);
CREATE INDEX media_topic ON media_item(topic,examined);
CREATE TABLE media_encounter (
    session bigint REFERENCES event ON DELETE CASCADE, item text REFERENCES media_item ON DELETE CASCADE,
    at timestamptz NOT NULL, selected boolean NOT NULL, PRIMARY KEY(session,item)
);
INSERT INTO event(at,kind,ref,detail,actor,correlation,dedup)
    SELECT DISTINCT i.at,'discord.message.received',i.id,'{}'::jsonb,i.author,i.id,'legacy:in:'||i.id
    FROM inbound i JOIN memory m ON m.source=i.id;
UPDATE memory m SET origin=e.id,confirmed=m.at FROM event e WHERE e.dedup='legacy:in:'||m.source;
