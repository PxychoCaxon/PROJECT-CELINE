CREATE TABLE cognitive_state (
    author text NOT NULL,
    channel text NOT NULL,
    version bigint NOT NULL DEFAULT 0,
    updated_at timestamptz NOT NULL,
    state jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(state) = 'object'),
    PRIMARY KEY (author, channel),
    CHECK ((author = '') = (channel = ''))
);

CREATE TABLE cognitive_event (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    identity text NOT NULL UNIQUE,
    kind text NOT NULL,
    origin bigint REFERENCES event ON DELETE CASCADE,
    author text NOT NULL DEFAULT '',
    channel text NOT NULL DEFAULT '',
    occurred_at timestamptz NOT NULL,
    due timestamptz NOT NULL,
    processed_at timestamptz,
    attempts integer NOT NULL DEFAULT 0,
    observation jsonb NOT NULL DEFAULT '{}',
    CHECK ((author = '') = (channel = ''))
);
CREATE INDEX cognitive_pending ON cognitive_event(due, id)
    WHERE processed_at IS NULL AND kind <> 'participant_message';
CREATE INDEX cognitive_processed ON cognitive_event(processed_at) WHERE processed_at IS NOT NULL;

CREATE TABLE cognitive_transition (
    event_id bigint PRIMARY KEY REFERENCES cognitive_event ON DELETE CASCADE,
    version bigint NOT NULL,
    private_version bigint NOT NULL,
    action text NOT NULL,
    appraisal jsonb NOT NULL,
    changes jsonb NOT NULL,
    memory_ids bigint[] NOT NULL DEFAULT '{}'
);

ALTER TABLE outbox ADD COLUMN cognition_id bigint REFERENCES cognitive_transition(event_id)
    ON DELETE SET NULL;
ALTER TABLE world ADD COLUMN paused_activity bigint REFERENCES activity,
    ADD COLUMN paused_until timestamptz;

CREATE TABLE assessment_followup (
    origin bigint PRIMARY KEY REFERENCES event ON DELETE CASCADE,
    domain text NOT NULL CHECK (domain IN ('reasoning','attention','uncertainty')),
    question text NOT NULL,
    requested_at timestamptz NOT NULL,
    goal_id bigint REFERENCES goal ON DELETE SET NULL,
    completed_by bigint REFERENCES event ON DELETE SET NULL
);
CREATE INDEX assessment_followup_pending ON assessment_followup(requested_at)
    WHERE completed_by IS NULL;

CREATE FUNCTION queue_private_cognition() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE observation jsonb;
BEGIN
    IF TG_TABLE_NAME = 'experience' THEN
        IF NEW.author IS NOT NULL THEN RETURN NEW; END IF;
        IF TG_OP = 'UPDATE' THEN
            IF NEW.processed_at IS NULL OR OLD.processed_at IS NOT NULL THEN RETURN NEW; END IF;
            INSERT INTO cognitive_event(identity,kind,origin,occurred_at,due,observation)
            VALUES ('appraisal:' || NEW.id,'experience_appraised',NEW.origin,NEW.occurred_at,
                NEW.processed_at,jsonb_build_object('experience',NEW.id))
            ON CONFLICT DO NOTHING;
            RETURN NEW;
        END IF;
        IF NEW.kind NOT IN ('exercise','session','rss','youtube','article','investigation') THEN
            RETURN NEW;
        END IF;
        INSERT INTO cognitive_event(identity,kind,origin,occurred_at,due,observation)
        VALUES ('experience:' || NEW.id,'experience_observed',NEW.origin,NEW.occurred_at,
            NEW.occurred_at,jsonb_build_object('experience',NEW.id))
        ON CONFLICT DO NOTHING;
    ELSE
        IF NEW.kind = 'memory.consolidation.completed' THEN
            observation := jsonb_build_object('reflection',NEW.cause);
        ELSIF NEW.actor = 'self' AND NEW.kind IN ('rss.examined','youtube.examined') THEN
            observation := jsonb_build_object('topic',NEW.detail->>'topic','coverage',NEW.detail->>'coverage');
        ELSE
            RETURN NEW;
        END IF;
        INSERT INTO cognitive_event(identity,kind,origin,occurred_at,due,observation)
        VALUES ('event:' || NEW.id,NEW.kind,NEW.id,NEW.at,NEW.at,observation)
        ON CONFLICT DO NOTHING;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER cognition_experience AFTER INSERT OR UPDATE OF processed_at ON experience
    FOR EACH ROW EXECUTE FUNCTION queue_private_cognition();
CREATE TRIGGER cognition_journal AFTER INSERT ON event
    FOR EACH ROW EXECUTE FUNCTION queue_private_cognition();

CREATE FUNCTION queue_goal_cognition() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.status,NEW.progress) IS NOT DISTINCT FROM (OLD.status,OLD.progress) THEN RETURN NEW; END IF;
    INSERT INTO cognitive_event(identity,kind,origin,author,channel,occurred_at,due,observation)
    VALUES ('goal:' || NEW.id || ':' || NEW.progress || ':' || NEW.status,
        'goal_changed',NEW.origin,coalesce(NEW.author,''),coalesce(NEW.channel,''),
        coalesce(NEW.last_progress_at,NEW.created_at),coalesce(NEW.last_progress_at,NEW.created_at),
        jsonb_build_object('goal',NEW.id,'status',NEW.status,'progress',NEW.progress))
    ON CONFLICT DO NOTHING;
    RETURN NEW;
END $$;
CREATE TRIGGER cognition_goal AFTER UPDATE OF progress,status ON goal
    FOR EACH ROW EXECUTE FUNCTION queue_goal_cognition();

CREATE FUNCTION queue_intention_cognition() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status NOT IN ('FULFILLED','ABANDONED','EXPIRED','CANCELLED') OR OLD.status=NEW.status
    THEN RETURN NEW; END IF;
    INSERT INTO cognitive_event(identity,kind,origin,author,channel,occurred_at,due,observation)
    VALUES ('intention:' || NEW.id || ':' || NEW.status,'intention_resolved',NEW.origin,
        coalesce(NEW.author,''),coalesce(NEW.channel,''),NEW.updated_at,NEW.updated_at,
        jsonb_build_object('intention',NEW.id,'status',NEW.status))
    ON CONFLICT DO NOTHING;
    RETURN NEW;
END $$;
CREATE TRIGGER cognition_intention AFTER UPDATE OF status ON intention
    FOR EACH ROW EXECUTE FUNCTION queue_intention_cognition();

CREATE FUNCTION queue_belief_cognition() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.kind <> 'memory.belief.revised' THEN RETURN NEW; END IF;
    INSERT INTO cognitive_event(identity,kind,origin,author,channel,occurred_at,due,observation)
    SELECT 'belief:' || NEW.id,'belief_revised',NEW.id,coalesce(m.author,''),
        coalesce(m.channel,''),NEW.at,NEW.at,jsonb_build_object('memory',m.id)
    FROM memory m WHERE m.id=NEW.ref::bigint ON CONFLICT DO NOTHING;
    RETURN NEW;
END $$;
CREATE TRIGGER cognition_belief AFTER INSERT ON event
    FOR EACH ROW EXECUTE FUNCTION queue_belief_cognition();

CREATE FUNCTION queue_speech_consequence() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.cognition_id IS NULL OR NEW.state NOT IN ('sent','failed','expired','uncertain')
        OR OLD.state=NEW.state THEN RETURN NEW; END IF;
    INSERT INTO cognitive_event(identity,kind,origin,author,channel,occurred_at,due,observation)
    VALUES ('speech:' || NEW.cognition_id || ':' || NEW.state,'speech_finished',NEW.origin,
        NEW.author,NEW.channel,coalesce(NEW.sent_at,NEW.evaluated_at,NEW.due),
        coalesce(NEW.sent_at,NEW.evaluated_at,NEW.due),
        jsonb_build_object('decision',NEW.cognition_id,'status',NEW.state))
    ON CONFLICT DO NOTHING;
    RETURN NEW;
END $$;
CREATE TRIGGER cognition_speech AFTER UPDATE OF state ON outbox
    FOR EACH ROW EXECUTE FUNCTION queue_speech_consequence();

-- Seed current attention from a recent verified observation. Historical rows remain in the
-- experience and memory journals and are retrieved normally.
INSERT INTO cognitive_event(identity,kind,origin,occurred_at,due,observation)
SELECT 'bootstrap:' || x.id,'experience_observed',x.origin,x.occurred_at,w.cursor_at,
    jsonb_build_object('experience',x.id)
FROM world w CROSS JOIN LATERAL (
    SELECT * FROM experience WHERE author IS NULL AND occurred_at <= w.cursor_at
    AND occurred_at > w.cursor_at - interval '36 hours'
    ORDER BY significance DESC NULLS LAST,occurred_at DESC,id DESC LIMIT 1
) x;
