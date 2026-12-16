INSERT INTO world_actor VALUES ('scientific_reviewer','research_scientist',1),
                               ('operations_reviewer','research_operations',1);

CREATE TABLE research_protocol (
    domain text PRIMARY KEY,
    validity_weight real NOT NULL,
    comparability_weight real NOT NULL,
    capacity_cost integer NOT NULL CHECK (capacity_cost > 0)
);
INSERT INTO research_protocol VALUES ('attention',1,0.6,2), ('reasoning',0.8,0.7,2),
                                     ('uncertainty',1,0.5,2);

CREATE TABLE institutional_budget (
    day date PRIMARY KEY,
    capacity integer NOT NULL DEFAULT 2 CHECK (capacity BETWEEN 0 AND 2)
);

CREATE TABLE institutional_review (
    assessment bigint NOT NULL REFERENCES assessment_episode ON DELETE CASCADE,
    actor text NOT NULL REFERENCES world_actor,
    origin bigint NOT NULL UNIQUE REFERENCES event,
    candidates jsonb NOT NULL,
    selected text NOT NULL,
    PRIMARY KEY (assessment, actor)
);

CREATE TABLE institutional_offer (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    assessment bigint NOT NULL UNIQUE REFERENCES assessment_episode ON DELETE CASCADE,
    origin bigint NOT NULL REFERENCES event,
    domain text NOT NULL REFERENCES research_protocol,
    available_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL CHECK (expires_at > available_at),
    consumed_by bigint UNIQUE REFERENCES activity,
    consumed_origin bigint REFERENCES event,
    CHECK ((consumed_by IS NULL) = (consumed_origin IS NULL))
);
CREATE INDEX institutional_offer_ready ON institutional_offer(available_at,id) WHERE consumed_by IS NULL;
