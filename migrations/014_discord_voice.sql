CREATE TABLE voice_call (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    origin bigint NOT NULL REFERENCES event(id) ON DELETE CASCADE,
    invitation text UNIQUE REFERENCES outbox(id) ON DELETE CASCADE,
    author text NOT NULL,
    channel text NOT NULL,
    destination text NOT NULL,
    purpose jsonb NOT NULL,
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL CHECK (expires_at > created_at),
    state text NOT NULL CHECK (state IN ('invited','waiting','connecting','connected','reconnecting','ended','expired','failed')),
    updated_at timestamptz NOT NULL,
    detail text NOT NULL,
    opened boolean NOT NULL DEFAULT false
);

-- The deployment has one configured physical voice destination.
CREATE UNIQUE INDEX voice_single_call ON voice_call ((true))
WHERE state IN ('invited','waiting','connecting','connected','reconnecting');
