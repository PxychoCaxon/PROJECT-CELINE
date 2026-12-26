CREATE TABLE epistemic_proposition (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    author text,
    channel text,
    claim_kind text NOT NULL,
    claim_key text NOT NULL,
    claim text NOT NULL,
    initial_confidence real NOT NULL CHECK (initial_confidence BETWEEN 0 AND 1),
    confidence real NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    status text NOT NULL DEFAULT 'unresolved',
    created_at timestamptz NOT NULL,
    revised_at timestamptz,
    CHECK ((author IS NULL) = (channel IS NULL)),
    UNIQUE NULLS NOT DISTINCT (author, channel, claim_kind, claim_key)
);
ALTER TABLE memory ADD COLUMN proposition_id bigint REFERENCES epistemic_proposition;
CREATE INDEX memory_proposition ON memory(proposition_id) WHERE proposition_id IS NOT NULL;

CREATE TABLE epistemic_evidence (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    proposition_id bigint NOT NULL REFERENCES epistemic_proposition ON DELETE CASCADE,
    evidence_memory bigint NOT NULL REFERENCES memory ON DELETE CASCADE,
    origin bigint NOT NULL REFERENCES event ON DELETE CASCADE,
    relation text NOT NULL CHECK (relation IN ('SUPPORTS', 'CONTRADICTS')),
    kind text NOT NULL CHECK (kind IN ('reported', 'testimony', 'observation', 'derived', 'unknown')),
    independence_key text,
    source_item text REFERENCES media_item ON DELETE SET NULL,
    passage text CHECK (length(passage) BETWEEN 1 AND 500),
    assessment text NOT NULL,
    weight smallint NOT NULL CHECK (weight BETWEEN 0 AND 3),
    at timestamptz NOT NULL,
    UNIQUE (proposition_id, evidence_memory, relation)
);
CREATE INDEX epistemic_evidence_contributing ON epistemic_evidence(proposition_id, independence_key, relation)
    WHERE weight > 0;

CREATE TABLE epistemic_revision (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    proposition_id bigint NOT NULL REFERENCES epistemic_proposition ON DELETE CASCADE,
    evidence_id bigint NOT NULL REFERENCES epistemic_evidence ON DELETE CASCADE,
    previous_confidence real NOT NULL,
    confidence real NOT NULL,
    previous_status text NOT NULL,
    status text NOT NULL,
    at timestamptz NOT NULL,
    UNIQUE(evidence_id)
);
CREATE INDEX epistemic_revision_history ON epistemic_revision(proposition_id, id DESC);

CREATE TABLE memory_provenance (
    memory_id bigint NOT NULL REFERENCES memory ON DELETE CASCADE,
    origin bigint NOT NULL REFERENCES event ON DELETE CASCADE,
    source_item text REFERENCES media_item ON DELETE SET NULL,
    record_key text NOT NULL,
    passage text CHECK (length(passage) BETWEEN 1 AND 500),
    parent_memory bigint REFERENCES memory ON DELETE CASCADE,
    CHECK (parent_memory IS NULL OR parent_memory < memory_id),
    PRIMARY KEY (memory_id, origin, record_key)
);

CREATE TABLE investigation_attempt (
    origin bigint PRIMARY KEY REFERENCES event ON DELETE CASCADE,
    question_id bigint NOT NULL REFERENCES research_question ON DELETE CASCADE,
    source_item text NOT NULL REFERENCES media_item ON DELETE CASCADE,
    passage_key text,
    outcome text NOT NULL CHECK (outcome IN ('candidate_answer','conflicting_evidence','repeated_passage','no_grounded_passage')),
    at timestamptz NOT NULL
);
CREATE INDEX investigation_recent ON investigation_attempt(question_id, at DESC, origin DESC);
CREATE INDEX investigation_source ON investigation_attempt(question_id, source_item);
CREATE UNIQUE INDEX investigation_passage ON investigation_attempt(question_id, passage_key) WHERE passage_key IS NOT NULL;

ALTER TABLE intention DROP CONSTRAINT intention_kind_check;
ALTER TABLE intention ADD CONSTRAINT intention_kind_check CHECK(kind IN (
    'SHARE_DISCOVERY','SHARE_EXPERIENCE','ASK_QUESTION','INITIATE_CONVERSATION','RESUME_TOPIC',
    'INVESTIGATE_QUESTION','PURSUE_GOAL','DEFER_RESPONSE','SHARE_ARTIFACT','CORRECT_BELIEF'));

CREATE TABLE belief_exposure (
    message_id text NOT NULL REFERENCES outbox ON DELETE CASCADE,
    proposition_id bigint NOT NULL REFERENCES epistemic_proposition ON DELETE CASCADE,
    claim text NOT NULL,
    communicated_at timestamptz NOT NULL,
    PRIMARY KEY(message_id, proposition_id)
);
CREATE INDEX belief_exposure_recent ON belief_exposure(proposition_id, communicated_at DESC);

CREATE TABLE memory_abstraction (
    memory_id bigint NOT NULL REFERENCES memory ON DELETE CASCADE,
    origin bigint NOT NULL REFERENCES event ON DELETE CASCADE,
    mechanism text NOT NULL,
    mapping text NOT NULL,
    condition text NOT NULL,
    boundary text NOT NULL,
    implication text NOT NULL,
    at timestamptz NOT NULL,
    PRIMARY KEY(memory_id,origin,mechanism)
);
CREATE INDEX memory_abstraction_mechanism ON memory_abstraction(mechanism,at DESC);
