CREATE TABLE world_actor (
    id text PRIMARY KEY,
    role text NOT NULL,
    policy_version integer NOT NULL CHECK (policy_version > 0)
);
INSERT INTO world_actor VALUES ('celine','participant',1);

CREATE TABLE world_observation (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    observer text NOT NULL REFERENCES world_actor,
    origin bigint NOT NULL REFERENCES event ON DELETE CASCADE,
    subject text NOT NULL,
    kind text NOT NULL,
    observed_at timestamptz NOT NULL,
    available_at timestamptz NOT NULL CHECK (available_at >= observed_at),
    content jsonb NOT NULL,
    reliability real NOT NULL CHECK (reliability BETWEEN 0 AND 1),
    UNIQUE (observer, origin, kind)
);
CREATE INDEX world_observation_view ON world_observation(observer, subject, available_at, id);

CREATE TABLE assessment_episode (
    activity_id bigint PRIMARY KEY REFERENCES activity ON DELETE CASCADE,
    domain text NOT NULL CHECK (domain IN ('reasoning','attention','uncertainty')),
    policy_version integer NOT NULL DEFAULT 1,
    hidden jsonb NOT NULL,
    effort integer NOT NULL CHECK (effort >= 0),
    decision_at timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN
       ('presented','strategy_selected','submitted','consolidated','interrupted','expired')),
    strategy text,
    submission jsonb,
    evaluation jsonb,
    last_event bigint NOT NULL REFERENCES event,
    CHECK ((submission IS NULL) = (evaluation IS NULL))
);

CREATE TABLE assessment_action (
    activity_id bigint NOT NULL REFERENCES assessment_episode ON DELETE CASCADE,
    sequence integer NOT NULL CHECK (sequence > 0),
    actor text NOT NULL REFERENCES world_actor,
    origin bigint NOT NULL UNIQUE REFERENCES event,
    action jsonb NOT NULL,
    effort_cost integer NOT NULL CHECK (effort_cost >= 0),
    PRIMARY KEY(activity_id, sequence)
);
