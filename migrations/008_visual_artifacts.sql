CREATE TABLE visual_artifact (
    id text PRIMARY KEY,
    origin bigint NOT NULL REFERENCES event ON DELETE CASCADE,
    experience_id bigint REFERENCES experience ON DELETE SET NULL,
    goal_id bigint REFERENCES goal ON DELETE SET NULL,
    question_id bigint REFERENCES research_question ON DELETE SET NULL,
    author text,
    channel text,
    guild text,
    visibility text NOT NULL CHECK (visibility IN ('private', 'participant')),
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 120),
    category text NOT NULL,
    summary text NOT NULL,
    purpose text NOT NULL,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('draft', 'pending', 'ready', 'failed')),
    current_revision text,
    CHECK ((author IS NULL) = (channel IS NULL)),
    CHECK (visibility <> 'participant' OR author IS NOT NULL),
    CHECK (author IS NOT NULL OR guild IS NULL)
);
CREATE INDEX visual_artifact_scope ON visual_artifact(author,channel,updated_at DESC);
CREATE INDEX visual_artifact_question ON visual_artifact(question_id,updated_at DESC);

CREATE TABLE visual_revision (
    id text PRIMARY KEY,
    artifact_id text NOT NULL REFERENCES visual_artifact ON DELETE CASCADE,
    previous_id text REFERENCES visual_revision ON DELETE SET NULL,
    number integer NOT NULL CHECK (number > 0),
    origin bigint NOT NULL REFERENCES event ON DELETE CASCADE,
    created_at timestamptz NOT NULL,
    reason text NOT NULL,
    summary text NOT NULL,
    purpose text NOT NULL,
    specification jsonb NOT NULL CHECK (octet_length(specification::text) <= 524288),
    uncertainty jsonb NOT NULL,
    scene jsonb CHECK (octet_length(scene::text) <= 1048576),
    preview bytea CHECK (octet_length(preview) <= 4194304),
    content_hash text,
    rendering jsonb,
    ready_at timestamptz,
    UNIQUE (artifact_id, number),
    UNIQUE (artifact_id, id),
    CHECK ((ready_at IS NULL) = (preview IS NULL)),
    CHECK ((ready_at IS NULL) = (scene IS NULL)),
    CHECK ((ready_at IS NULL) = (content_hash IS NULL))
);
ALTER TABLE visual_artifact ADD CONSTRAINT visual_current_revision
    FOREIGN KEY (id, current_revision) REFERENCES visual_revision(artifact_id, id)
    DEFERRABLE INITIALLY DEFERRED;

CREATE TABLE visual_evidence (
    revision_id text NOT NULL REFERENCES visual_revision ON DELETE CASCADE,
    origin bigint NOT NULL REFERENCES event ON DELETE CASCADE,
    role text NOT NULL,
    PRIMARY KEY (revision_id, origin)
);
CREATE INDEX visual_evidence_origin ON visual_evidence(origin);

CREATE TABLE visual_render_job (
    id text PRIMARY KEY,
    artifact_id text NOT NULL,
    revision_id text NOT NULL UNIQUE,
    FOREIGN KEY (artifact_id, revision_id) REFERENCES visual_revision(artifact_id, id) ON DELETE CASCADE,
    state text NOT NULL CHECK (state IN ('draft', 'pending', 'rendering', 'retry', 'completed', 'failed', 'cancelled')),
    remaining_seconds integer NOT NULL CHECK (remaining_seconds >= 0),
    checkpoint jsonb NOT NULL DEFAULT '{}',
    next_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0,
    lease_until timestamptz,
    lease_token text,
    error text,
    finished_at timestamptz,
    CHECK ((state='rendering') = (lease_token IS NOT NULL AND lease_until IS NOT NULL))
);
CREATE UNIQUE INDEX visual_one_inflight ON visual_render_job(artifact_id)
    WHERE state IN ('draft','pending','rendering','retry');
CREATE INDEX visual_render_ready ON visual_render_job(next_at) WHERE state IN ('pending','retry','rendering');
CREATE INDEX visual_draft_ready ON visual_render_job(next_at) WHERE state='draft';

ALTER TABLE outbox ADD COLUMN visual_revision_id text REFERENCES visual_revision ON DELETE SET NULL,
    ADD COLUMN visual_editable boolean NOT NULL DEFAULT false,
    ADD COLUMN attachment_receipts text[] NOT NULL DEFAULT '{}';
CREATE INDEX visual_outbox_pin ON outbox(visual_revision_id) WHERE state IN ('pending','sending','uncertain');

ALTER TABLE intention DROP CONSTRAINT intention_kind_check;
ALTER TABLE intention ADD CONSTRAINT intention_kind_check CHECK(kind IN (
    'SHARE_DISCOVERY','SHARE_EXPERIENCE','ASK_QUESTION','INITIATE_CONVERSATION','RESUME_TOPIC',
    'INVESTIGATE_QUESTION','PURSUE_GOAL','DEFER_RESPONSE','SHARE_ARTIFACT'));
