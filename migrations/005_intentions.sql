CREATE TABLE intention (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    identity text UNIQUE NOT NULL,
    origin bigint NOT NULL REFERENCES event ON DELETE CASCADE,
    kind text NOT NULL CHECK(kind IN ('SHARE_DISCOVERY','SHARE_EXPERIENCE','ASK_QUESTION','INITIATE_CONVERSATION','RESUME_TOPIC','INVESTIGATE_QUESTION','PURSUE_GOAL')),
    author text, channel text, CHECK ((author IS NULL) = (channel IS NULL)),
    motivation text NOT NULL CHECK(length(trim(motivation))>0),
    evidence_refs bigint[] NOT NULL CHECK(cardinality(evidence_refs)>0),
    payload jsonb NOT NULL, priority real NOT NULL CHECK(priority BETWEEN 0 AND 1),
    created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL,
    earliest_at timestamptz NOT NULL, expires_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'PENDING' CHECK(status IN
    ('PENDING','DEFERRED','EXECUTING','FULFILLED','ABANDONED','EXPIRED','CANCELLED','UNCERTAIN')),
    attempts integer NOT NULL DEFAULT 0, last_reason text NOT NULL DEFAULT 'formed'
);
CREATE INDEX intention_ready ON intention(earliest_at,priority DESC) WHERE status IN ('PENDING','DEFERRED');
ALTER TABLE outbox ADD COLUMN evaluated_at timestamptz, ADD COLUMN intention_id bigint REFERENCES intention ON DELETE CASCADE;
CREATE UNIQUE INDEX intention_delivery ON outbox(intention_id) WHERE state IN ('pending','sending','uncertain');
ALTER TABLE decision_trace ADD COLUMN preferred text, ADD COLUMN components jsonb,
    ADD COLUMN utility real, ADD COLUMN threshold real, ADD COLUMN task text, ADD COLUMN author text, ADD COLUMN channel text;

CREATE FUNCTION track_intention_delivery() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.intention_id IS NULL THEN RETURN NEW; END IF;
    UPDATE intention SET
      status = CASE NEW.state WHEN 'pending' THEN CASE WHEN NEW.error IS NULL THEN 'PENDING' ELSE 'DEFERRED' END
        WHEN 'sending' THEN 'EXECUTING' WHEN 'sent' THEN 'FULFILLED' WHEN 'uncertain' THEN 'UNCERTAIN'
        WHEN 'expired' THEN CASE WHEN NEW.error IS NULL OR NEW.error='expired' THEN 'EXPIRED' ELSE 'CANCELLED' END
        ELSE CASE WHEN NEW.error='wording_abandoned' THEN 'ABANDONED' ELSE 'CANCELLED' END END,
      updated_at=greatest(updated_at,coalesce(NEW.sent_at,NEW.evaluated_at,NEW.first_send,created_at)),
      earliest_at=NEW.due, attempts=greatest(intention.attempts + (NEW.state='sending' AND OLD.state<>'sending')::integer,NEW.attempts),
      last_reason=coalesce(NEW.error,NEW.state)
    WHERE id=NEW.intention_id;
    RETURN NEW;
END $$;
CREATE TRIGGER delivery_lifecycle AFTER UPDATE OF state,due ON outbox
    FOR EACH ROW EXECUTE FUNCTION track_intention_delivery();

CREATE TABLE experience (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, identity text UNIQUE NOT NULL,
    origin bigint UNIQUE NOT NULL REFERENCES event ON DELETE CASCADE,
    activity_id bigint REFERENCES activity, kind text NOT NULL, occurred_at timestamptz NOT NULL,
    author text, channel text, CHECK((author IS NULL)=(channel IS NULL)),
    facts jsonb NOT NULL, outcome jsonb NOT NULL, significance real CHECK(significance BETWEEN 0 AND 1),
    interpretation text, reaction text, evidence_refs bigint[] NOT NULL, processed_at timestamptz
);
CREATE INDEX experience_recent ON experience(kind, occurred_at DESC);

CREATE TABLE goal (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, identity text UNIQUE NOT NULL,
    origin bigint NOT NULL REFERENCES event ON DELETE CASCADE,
    kind text NOT NULL CHECK(kind IN ('RESEARCH','UNDERSTAND','EXPLORE','IMPROVE','SOCIAL')),
    description text NOT NULL, motivation text NOT NULL, evidence_refs bigint[] NOT NULL,
    question_id bigint REFERENCES research_question ON DELETE CASCADE,
    parent_id bigint REFERENCES goal ON DELETE SET NULL, author text, channel text,
    CHECK((author IS NULL)=(channel IS NULL)), priority real CHECK(priority BETWEEN 0 AND 1),
    progress integer NOT NULL DEFAULT 0, created_at timestamptz NOT NULL, last_progress_at timestamptz,
    review_at timestamptz NOT NULL, criteria jsonb NOT NULL, status text NOT NULL DEFAULT 'ACTIVE'
        CHECK(status IN ('ACTIVE','SUSPENDED','COMPLETED','ABANDONED'))
);
ALTER TABLE intention ADD COLUMN goal_id bigint REFERENCES goal ON DELETE CASCADE;
CREATE INDEX goal_review ON goal(review_at,priority DESC) WHERE status='ACTIVE';

CREATE TABLE intention_transition (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, intention_id bigint NOT NULL REFERENCES intention ON DELETE CASCADE,
    at timestamptz NOT NULL, status text NOT NULL, reason text NOT NULL
);
CREATE FUNCTION record_intention_transition() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='INSERT' OR (OLD.status,OLD.last_reason) IS DISTINCT FROM (NEW.status,NEW.last_reason) THEN
        INSERT INTO intention_transition(intention_id,at,status,reason) VALUES(NEW.id,NEW.updated_at,NEW.status,NEW.last_reason);
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER intention_history AFTER INSERT OR UPDATE OF status,last_reason ON intention
    FOR EACH ROW EXECUTE FUNCTION record_intention_transition();

ALTER TABLE research_question ALTER COLUMN origin DROP NOT NULL,
    ADD COLUMN event_origin bigint UNIQUE REFERENCES event ON DELETE CASCADE,
    ADD CONSTRAINT research_question_evidence CHECK(origin IS NOT NULL OR event_origin IS NOT NULL);
ALTER TABLE decision_trace ADD COLUMN intention_id bigint REFERENCES intention ON DELETE CASCADE,
    ADD COLUMN goal_id bigint REFERENCES goal ON DELETE CASCADE, ADD COLUMN eligibility text,
    ADD COLUMN blocks text[],ADD COLUMN retry_at timestamptz;

-- Import canonical observations and preserve unresolved dispatches from the earlier worker.
INSERT INTO experience(identity,origin,kind,occurred_at,facts,outcome,evidence_refs,processed_at)
SELECT 'legacy-media:'||e.id,e.id,m.provider,e.at,
       jsonb_build_object('item',m.key,'url',m.url,'title',m.title,'coverage',j.checkpoint->>'coverage'),
       jsonb_build_object('observation',j.checkpoint->'note'),ARRAY[e.id],e.at
FROM event e JOIN event j ON j.id=e.cause JOIN media_item m ON m.key=e.ref
WHERE e.kind IN ('rss.examined','youtube.examined') AND j.checkpoint ? 'coverage'
  AND jsonb_typeof(j.checkpoint->'note')='object';

INSERT INTO intention(identity,origin,kind,author,channel,motivation,evidence_refs,payload,priority,
                      created_at,updated_at,earliest_at,expires_at,status,last_reason)
SELECT 'legacy:'||o.id,o.origin,'SHARE_DISCOVERY',o.author,o.channel,
       coalesce(nullif(x.outcome->'observation'->>'interpretation',''),'Previously selected for discussion.'),
       ARRAY[o.origin],jsonb_build_object('item',o.ref,'coverage',x.facts->>'coverage','note',x.outcome->'observation'),
       0.6,x.occurred_at,x.occurred_at,o.due,greatest(o.expires,x.occurred_at+interval '72 hours'),
       CASE o.state WHEN 'pending' THEN 'PENDING' ELSE 'UNCERTAIN' END,'legacy_dispatch'
FROM outbox o JOIN experience x ON x.origin=o.origin
WHERE o.reason='discovery' AND o.state IN ('pending','sending','uncertain');

UPDATE outbox o SET intention_id=i.id,expires=i.expires_at,
    state=CASE WHEN o.state='sending' THEN 'uncertain' ELSE o.state END
FROM intention i WHERE i.identity='legacy:'||o.id;
