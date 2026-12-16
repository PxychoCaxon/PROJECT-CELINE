ALTER TABLE world ADD COLUMN replay_floor timestamptz NOT NULL DEFAULT now();
ALTER TABLE outbox ADD COLUMN grounded_activity bigint REFERENCES activity;
ALTER TABLE commitment ADD CONSTRAINT no_overlapping_reservations
    EXCLUDE USING gist (tstzrange(starts,ends,'[)') WITH &&) WHERE (status IN ('confirmed','active'));
CREATE INDEX shared_history ON inbound(author,channel,at DESC);
CREATE INDEX sent_history ON outbox(author,channel,sent_at DESC) WHERE state='sent';
CREATE INDEX private_calendar ON commitment(author,channel,created DESC);
