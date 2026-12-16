CREATE TABLE strategy_attempt (
    activity_id bigint PRIMARY KEY REFERENCES assessment_episode ON DELETE CASCADE,
    origin bigint NOT NULL UNIQUE REFERENCES event,
    domain text NOT NULL REFERENCES research_protocol,
    strategy text NOT NULL,
    decision_context text NOT NULL,
    performance real NOT NULL CHECK (performance BETWEEN 0 AND 1),
    occurred_at timestamptz NOT NULL,
    independent boolean NOT NULL
);
CREATE INDEX strategy_attempt_lookup
    ON strategy_attempt(domain, decision_context, occurred_at DESC, activity_id DESC);

CREATE TABLE development_revision (
    activity_id bigint PRIMARY KEY REFERENCES strategy_attempt ON DELETE CASCADE,
    origin bigint NOT NULL UNIQUE REFERENCES event,
    domain text NOT NULL REFERENCES research_protocol,
    observed_at timestamptz NOT NULL,
    previous real NOT NULL CHECK (previous BETWEEN 0 AND 1),
    estimate real NOT NULL CHECK (estimate BETWEEN 0 AND 1),
    independent_trials integer NOT NULL CHECK (independent_trials >= 3)
);
CREATE INDEX development_latest ON development_revision(domain, observed_at DESC, activity_id DESC);
