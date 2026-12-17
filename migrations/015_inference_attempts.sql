CREATE TABLE inference_attempt (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dispatched_at timestamptz NOT NULL,
    lease_until timestamptz NOT NULL,
    money_day date NOT NULL,
    task text NOT NULL,
    provider text NOT NULL,
    model text NOT NULL,
    foreground boolean NOT NULL,
    state text NOT NULL CHECK (state IN ('reserved','settled','uncertain')),
    input_bound integer NOT NULL CHECK (input_bound >= 0),
    output_bound integer NOT NULL CHECK (output_bound >= 0),
    input_tokens integer,
    output_tokens integer,
    cached_tokens integer,
    cache_write_tokens integer,
    reasoning_tokens integer,
    reserved_usd numeric(20,9) NOT NULL CHECK (reserved_usd >= 0),
    estimate_usd numeric(20,9) CHECK (estimate_usd >= 0),
    failures integer NOT NULL DEFAULT 0,
    milliseconds integer
);
CREATE INDEX inference_attempt_period ON inference_attempt (money_day) WHERE provider <> 'local';
CREATE INDEX inference_attempt_active ON inference_attempt (lease_until) WHERE state = 'reserved';

ALTER TABLE memory ADD COLUMN embedding_space text;
