ALTER TABLE world_observation ADD UNIQUE (id, observer);
CREATE TABLE world_belief_revision (
    observer text NOT NULL REFERENCES world_actor,
    proposition text NOT NULL,
    observation bigint NOT NULL,
    revised_at timestamptz NOT NULL,
    prior real NOT NULL CHECK (prior BETWEEN 0 AND 1),
    estimate real NOT NULL CHECK (estimate BETWEEN 0 AND 1),
    signal real NOT NULL CHECK (signal BETWEEN 0 AND 1),
    PRIMARY KEY (observer, proposition, observation),
    FOREIGN KEY (observation, observer) REFERENCES world_observation(id, observer) ON DELETE CASCADE
);
CREATE INDEX world_belief_history
    ON world_belief_revision(observer, proposition, revised_at DESC, observation DESC);
ALTER TABLE institutional_offer ADD COLUMN expired_origin bigint REFERENCES event;
ALTER TABLE institutional_offer ADD CHECK (expired_origin IS NULL OR consumed_by IS NULL);
