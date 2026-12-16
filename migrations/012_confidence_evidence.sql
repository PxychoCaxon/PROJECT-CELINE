CREATE TABLE confidence_evidence (
    memory_id bigint NOT NULL REFERENCES memory ON DELETE CASCADE,
    relation text NOT NULL CHECK (relation IN ('SUPPORTS','CONTRADICTS')),
    lineage text NOT NULL,
    origin bigint NOT NULL REFERENCES event ON DELETE CASCADE,
    delta real NOT NULL CHECK (delta BETWEEN -1 AND 1),
    PRIMARY KEY (memory_id, relation, lineage)
);
