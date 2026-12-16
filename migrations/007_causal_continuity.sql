ALTER TABLE activity ADD COLUMN assessment jsonb;
ALTER TABLE outbox ADD COLUMN continuation_url text;
ALTER TABLE interest ADD COLUMN origin bigint REFERENCES event ON DELETE SET NULL;

CREATE TABLE media_stage (
    opportunity bigint NOT NULL REFERENCES event ON DELETE CASCADE,
    stage text NOT NULL,
    at timestamptz NOT NULL,
    outcome text NOT NULL,
    detail jsonb NOT NULL DEFAULT '{}',
    PRIMARY KEY(opportunity,stage)
);

CREATE TABLE media_provider_health (
    provider text PRIMARY KEY,
    status text NOT NULL CHECK(status IN
        ('DISABLED','NOT_CONFIGURED','AVAILABLE','DEGRADED','RATE_LIMITED','UNAVAILABLE')),
    checked timestamptz NOT NULL,
    retry_at timestamptz NOT NULL,
    failures integer NOT NULL,
    capabilities jsonb NOT NULL
);

CREATE TABLE discovery_motivation (
    experience_id bigint PRIMARY KEY REFERENCES experience ON DELETE CASCADE,
    subject text NOT NULL,
    purpose text NOT NULL,
    personal_reason text NOT NULL,
    strength real NOT NULL CHECK(strength BETWEEN 0 AND 1),
    salience real NOT NULL CHECK(salience BETWEEN 0 AND 1),
    associated_memories bigint[] NOT NULL DEFAULT '{}',
    evidence_refs bigint[] NOT NULL,
    created_at timestamptz NOT NULL,
    last_reinforced_at timestamptz NOT NULL
);
CREATE INDEX discovery_motivation_recent ON discovery_motivation(last_reinforced_at DESC);
ALTER TABLE intention ADD COLUMN discovery_motivation bigint
    REFERENCES discovery_motivation(experience_id) ON DELETE CASCADE;
ALTER TABLE intention DROP CONSTRAINT intention_kind_check;
ALTER TABLE intention ADD CONSTRAINT intention_kind_check CHECK(kind IN (
    'SHARE_DISCOVERY','SHARE_EXPERIENCE','ASK_QUESTION','INITIATE_CONVERSATION','RESUME_TOPIC',
    'INVESTIGATE_QUESTION','PURSUE_GOAL','DEFER_RESPONSE'));

ALTER TABLE research_question ADD COLUMN interpretation text,
    ADD COLUMN next_action text NOT NULL DEFAULT 'INVESTIGATE',
    ADD COLUMN salience real NOT NULL DEFAULT 0.5 CHECK(salience BETWEEN 0 AND 1);
CREATE TABLE research_evidence (
    question_id bigint NOT NULL REFERENCES research_question ON DELETE CASCADE,
    origin bigint NOT NULL REFERENCES event ON DELETE CASCADE,
    role text NOT NULL CHECK(role IN ('origin','investigated','supports','challenges')),
    interpretation text,
    passage text,
    PRIMARY KEY(question_id,origin)
);
CREATE INDEX research_question_open ON research_question(updated DESC) WHERE status='open';
